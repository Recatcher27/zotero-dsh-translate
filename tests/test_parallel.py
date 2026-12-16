"""Deterministic scheduler tests, no external services or real documents."""
from concurrent.futures import ThreadPoolExecutor
import tempfile
import threading
import time
import unittest
from pathlib import Path

from backend.parallel import RequestGate
from backend.translation import Interrupted, Problem, RateLimited
from service import Jobs


def wait_for(predicate, timeout=5):
    end=time.monotonic()+timeout
    while not predicate():
        if time.monotonic()>=end:
            raise AssertionError('timed out waiting for scheduler')
        time.sleep(.01)


class Scheduler(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.source=root/'test.pdf'
        self.source.write_bytes(b'%PDF-1.7')
        self.starts=[]
        self.allow=set()
        self.free=8192
        self.jobs=Jobs(root/'jobs',None,self.fake,memory=lambda:self.free)
        self.addCleanup(self.finish)

    def finish(self):
        q=self.jobs
        with q.cv:
            q.stopped=True
            q.cv.notify_all()
            self.assertTrue(q.cv.wait_for(lambda:not q.busy,timeout=4))
        q.thread.join(2)

    def fake(self,job,folder,api,abort,update):
        key=job['id']
        self.starts.append(key)
        if key=='fail':
            raise Problem('模拟单篇错误')
        while key not in self.allow:
            if abort():
                time.sleep(.05)
                update(status='error',error='stale')
                return
            time.sleep(.005)
        update(status='done',stage='done',progress=100)

    def submit(self,*keys,**options):
        for key in keys:
            self.jobs.submit(dict(source=str(self.source),id=key,title='title',
                                  model='test',provider='mock',**options))

    def test_limits(self):
        q=self.jobs
        for v in (0,6,-1,2.5,True,None,'2'):
            with self.assertRaises(Problem): q.configure(v)
        self.assertEqual(q.limit,2)
        self.submit('a','b','c','d','e','f',concurrency=5)
        wait_for(lambda:len(self.starts)==5)
        self.assertEqual(set(self.starts),set('abcde'))
        q.configure(1)
        self.allow.update('abcd')
        wait_for(lambda:len(q.busy)==1)
        self.assertEqual(q.snapshot('f')['status'],'queued')
        self.assertEqual(q.snapshot('e')['serverConcurrency'],1)
        self.allow.add('e')
        wait_for(lambda:'f' in self.starts)
        self.assertEqual(q.snapshot('e')['status'],'done')

    def test_pause_resume_and_cancel_do_not_cross_jobs(self):
        q=self.jobs
        self.submit('a','b','c')
        wait_for(lambda:len(self.starts)==2)
        q.action('a','pause')
        wait_for(lambda:'c' in self.starts)
        self.assertEqual(q.snapshot('a')['status'],'paused')
        self.assertEqual(q.snapshot('b')['status'],'running')
        q.action('a','resume')
        q.action('b','cancel')
        wait_for(lambda:self.starts.count('a')==2)
        q.action('a','pause')
        q.action('a','resume')
        wait_for(lambda:self.starts.count('a')==3)
        self.assertEqual(q.snapshot('b')['status'],'cancelled')
        self.assertEqual(self.starts.count('c'),1)
        self.allow.update('ac')
        wait_for(lambda:not q.busy)
        self.assertEqual([q.snapshot(k)['status'] for k in 'abc'],['done','cancelled','done'])
        for k in 'abc': q.action(k,'cleanup')
        self.assertTrue(self.source.exists())

    def test_memory_deferral_and_failure_isolation(self):
        q=self.jobs
        self.free=520
        self.submit('a','fail','b')
        wait_for(lambda:'内存' in q.snapshot('a')['stage'])
        self.assertFalse(self.starts)
        self.free=1000
        q.configure(2)
        wait_for(lambda:'内存' in q.snapshot('fail')['stage'])
        self.assertEqual(self.starts,['a'])
        self.free=4096
        q.configure(2)
        wait_for(lambda:'b' in self.starts)
        self.assertEqual(q.action('fail','pause')['status'],'error')
        self.assertEqual(q.snapshot('a')['status'],'running')
        self.assertEqual(q.snapshot('b')['status'],'running')

    def test_interrupted_layout_and_reuse(self):
        q=self.jobs
        self.submit('a')
        wait_for(lambda:'a' in self.starts)
        q.action('a','cancel')
        wait_for(lambda:not q.busy)
        tmp=q.folder('a')/'.pdf2zh-4r9g_8ta'
        tmp.mkdir()
        (tmp/'original.pdf').write_bytes(b'%PDF-1.7')
        q.action('a','cleanup')
        self.assertFalse(tmp.exists())
        self.submit('a')
        wait_for(lambda:len(self.starts)==2)
        self.assertEqual(q.snapshot('a')['status'],'running')

    def test_launch_failure_does_not_stop_scheduler(self):
        q=self.jobs
        save=q.save
        def flaky(job,**kw):
            if job['id']=='a' and kw.get('status')=='running':
                raise PermissionError('test file in use')
            save(job,**kw)
        q.save=flaky
        self.submit('a','b',concurrency=1)
        wait_for(lambda:'b' in self.starts)
        self.assertEqual(q.snapshot('a')['status'],'error')
        self.assertNotIn('a',q.busy)
        self.assertEqual(q.snapshot('b')['status'],'running')


class Throttling(unittest.TestCase):
    def test_rate_limit_retries_and_serializes(self):
        gate=RequestGate(delays=(.1,.1),recovery=1)
        calls=[]
        stages=[]
        def perform():
            calls.append('begin')
            if len(calls)==1:
                raise RateLimited()
            time.sleep(.045)
            calls.append('end')
            return 'ok'
        def send():
            return gate.request(perform,lambda:False,lambda **kw:stages.append(kw['stage']))
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(send)
            wait_for(lambda:gate.until>0)
            b=pool.submit(send)
            self.assertEqual([a.result(),b.result()],['ok','ok'])
        self.assertEqual(calls,['begin','begin','end','begin','end'])
        self.assertTrue(any('限流' in s for s in stages))
        self.assertEqual(gate.active,0)

    def test_cancel_and_retry_budget(self):
        gate=RequestGate(delays=(.01,.01),recovery=.1)
        calls=[]
        def perform():
            calls.append(1)
            raise RateLimited()
        with self.assertRaisesRegex(Problem,'持续限流'):
            gate.request(perform,lambda:False,lambda **kw:None)
        self.assertEqual(len(calls),3)
        with self.assertRaises(Interrupted):
            gate.request(perform,lambda:True,lambda **kw:None)
        self.assertFalse(gate.waiting)
        self.assertEqual(gate.active,0)
