"""One isolated renderer per document. Only the supervisor contacts DSH."""
from collections import deque
import multiprocessing as mp
import os
import threading
import time

from .translation import Interrupted, Offline, Problem, RateLimited


class RequestGate:
    """Per-provider FIFO. A 429 slows all new requests to that provider."""
    def __init__(self, delays=(15, 30, 60), recovery=120):
        self.cv = threading.Condition()
        self.delays, self.recovery = delays, recovery
        self.until = self.slow_until = 0
        self.active = 0
        self.waiting = deque()

    def request(self, perform, abort, update):
        for attempt in range(len(self.delays) + 1):
            ticket = object()
            announced = False
            with self.cv:
                self.waiting.append(ticket)
                try:
                    while True:
                        if abort():
                            raise Interrupted()
                        now = time.monotonic()
                        slow = now < self.slow_until
                        if self.waiting[0] is ticket and now >= self.until and not (slow and self.active):
                            self.active += 1
                            break
                        if slow and not announced:
                            update(stage='DSH 限流，等待按单篇速度重试')
                            announced = True
                        self.cv.wait(.3)
                finally:
                    self.waiting.remove(ticket)
                    self.cv.notify_all()
            try:
                if announced or attempt:
                    update(stage='正在重试翻译正文' if attempt else '翻译正文')
                return perform()
            except RateLimited as exc:
                with self.cv:
                    delay = self.delays[min(attempt, len(self.delays)-1)]
                    self.until = max(self.until, time.monotonic() + delay)
                    self.slow_until = self.until + self.recovery
                if attempt == len(self.delays):
                    raise Problem('模型持续限流，已保留译文进度，请稍后重试') from exc
            finally:
                with self.cv:
                    self.active -= 1
                    self.cv.notify_all()


def public_error(exc):
    if isinstance(exc, (Problem, RuntimeError, ValueError)):
        return str(exc)[:220] or '翻译中断'
    return '任务异常：' + type(exc).__name__


def _render(translate, job, folder, conn, cancelled):
    # Native libraries read these before import. Do not modify the desktop's
    # environment or share PDF2zh's process-wide translator hooks across jobs.
    for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                 'OPENCV_FOR_THREADS_NUM'):
        os.environ[name] = '1'
    os.environ['RAYON_NUM_THREADS'] = '2'
    parent = mp.parent_process()
    sending = threading.Lock()

    def abort():
        return cancelled.is_set() or not parent.is_alive()

    def send(kind, payload):
        with sending:
            conn.send((kind, payload))

    def update(**kw):
        job.update(kw)  # usage is accumulated per document, including retries
        send('progress', kw)

    class Proxy:
        # Batch serializes the translation requests of this document. The
        # catalog lookup is complete before the batch thread starts.
        def models(self):
            return self.request('/models')

        def request(self, route, data=None, abort=abort):
            if abort():
                raise Interrupted()
            send('request', (route, data))
            while not conn.poll(.25):
                if abort():
                    raise Interrupted()
            status, result = conn.recv()
            if status == 'offline':
                raise Offline(result)
            if status != 'ok':
                raise Problem(result)
            return result

    try:
        translate(job, folder, Proxy(), abort, update)
        send('finished', None)
    except Offline as exc:
        send('offline', str(exc))
    except Exception as exc:
        send('error', public_error(exc))
    finally:
        conn.close()


def isolated(translate, job, folder, api, gate, abort, update):
    """Supervise one private duplex pipe. No server socket, token or queue in child."""
    ctx = mp.get_context('spawn')
    parent, child = ctx.Pipe()
    cancelled = ctx.Event()
    # BabelDOC starts subprocesses of its own for font and PDF operations.
    process = ctx.Process(target=_render, args=(translate, job, folder, child, cancelled),
                          daemon=False, name='PaperDSH-' + job['id'])
    completed = None
    try:
        process.start()
        child.close()
        while True:
            if abort():
                raise Interrupted()
            if not parent.poll(.2):
                if not process.is_alive():
                    raise Problem('排版进程意外结束，可降低并行篇数后重试')
                continue
            kind, payload = parent.recv()
            if kind == 'progress':
                if payload.get('status') == 'done':
                    completed = payload
                else:
                    update(**payload)
            elif kind == 'request':
                route, data = payload
                def stopped():
                    return abort() or not process.is_alive()
                def perform():
                    return api.request('/translate', data, abort=stopped)
                try:
                    if stopped():
                        raise Interrupted()
                    if route == '/models':
                        response = api.request(route, abort=stopped)
                    elif route == '/translate':
                        response = gate.request(perform, stopped, update)
                    else:
                        raise Problem('未知翻译请求')
                    parent.send(('ok', response))
                except Offline as exc:
                    parent.send(('offline', str(exc)))
                except Problem as exc:
                    parent.send(('error', str(exc)))
            elif kind == 'offline':
                raise Offline(payload)
            elif kind == 'finished' and completed:
                break
            else:
                raise Problem(payload or '排版进程没有生成译文')
    except (EOFError, BrokenPipeError) as exc:
        raise Problem('排版进程意外结束，可降低并行篇数后重试') from exc
    finally:
        cancelled.set()
        parent.close()
        child.close()
        if process.pid is not None:
            process.join(6)
            if process.is_alive():
                process.terminate()
                process.join()
        process.close()
    if not abort():
        update(**completed)
