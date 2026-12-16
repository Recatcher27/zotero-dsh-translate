"""PaperTranslateDSH. Bounded document workers, per-job recovery, loopback only."""
import os, sys, json, re, time, threading, shutil, hmac
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import psutil
from backend.translation import Batch, Harness, Problem, Offline, Interrupted, CJK
from backend.parallel import RequestGate, isolated, public_error
from backend import math_rules

# pythonw workers (including BabelDOC's own spawned children) have no console.
for stream in ('stdin','stdout','stderr'):
    if getattr(sys,stream) is None:
        setattr(sys,stream,open(os.devnull,'r' if stream=='stdin' else 'w',encoding='utf8'))

BASE=Path.home()/'.paper-translate-dsh'
ALLOWED=re.compile('[a-zA-Z0-9_-]{1,100}')
class Missing(Exception): pass

def preflight(path):
    import pymupdf
    with pymupdf.open(path) as doc:
        if doc.needs_pass: raise Problem('PDF 已加密，无法读取')
        if not len(doc): raise Problem('PDF 没有页面')
        words=' '.join(doc[i].get_text()[:7000] for i in range(min(6, len(doc))))
        if len(re.findall(r'[a-zA-Z]{2,}',words))<6:
            raise Problem('未检测到足够的英文文字层，扫描件请先做 OCR')
        if len(CJK.findall(words))>max(50,len(re.findall(r'[A-Za-z]',words))*.26):
            raise Problem('已检测到中文正文，未提交翻译')
        terms=re.findall(r"[A-Za-z]{2,}",words.lower())
        if len(terms)>85 and len(set(terms).intersection(
                'the this with from these those were results sample samples also at for that and of is to as are can data by in on was has have after before an abstract introduction experimental'.split()))<4:
            raise Problem('无法确认正文为英文，未向模型提交内容')
        tex=math_rules.has_tex_math({font[3] for page in doc for font in page.get_fonts(full=True)})
        count=len(doc)
    if tex:
        try: math_rules.normalize_rules(path,range(count))
        except Exception: pass  # Native engine can still process nonstandard TeX fonts.
    return count

def postflight(path,pages):
    import pymupdf
    with pymupdf.open(path) as doc:
        if len(doc)!=pages: raise Problem('译文页数与原文不一致，已暂停归档')
        if not any(CJK.search(page.get_text()) for page in doc):
            raise Problem('未检测到中文译文，已暂停归档')

def validate(data):
    out={}
    for k in ('id','source','provider','model','title','zhTitle','effort'):
        v=data.get(k) or ('' if k=='zhTitle' else 'highest' if k=='effort' else None)
        if not isinstance(v,str) or len(v)>4096 or ('\x00' in v) or (k!='zhTitle' and not v.strip()):
            raise Problem('缺少或无效的参数：'+k)
        out[k]=v.strip()
    if not ALLOWED.fullmatch(out['id']) or re.fullmatch(r'(?i:CON|AUX|PRN|NUL|COM\d|LPT\d)',out['id']): raise Problem('无效的任务号')
    p=Path(out['source'])
    if not p.is_absolute() or p.suffix.lower()!='.pdf' or str(p).startswith('\\\\') or not p.is_file():
        raise Problem('只接受本机已下载的 PDF')
    return out

def translate_job(item,folder,api,abort,update):
    def step(progress,stage,**kw):
        if abort(): raise Interrupted()
        update(progress=round(progress,1),stage=stage,**kw)
    def usage(stats,level):
        totals=dict(item.get('usage',{}))
        for k,value in stats.items():
            if isinstance(value,(float,int)) and k.endswith('Tokens'):
                totals[k]=totals.get(k,0)+value
        totals['calls']=totals.get('calls',0)+1
        update(usage=totals,actualEffort=level)
    step(1,'检查 DSH 模型')
    if not any(m['model']==item['model'] and m['provider']==item['provider'] for m in api.models()['models']):
        raise Problem('所选模型暂不可用，请检查 DSH 登录和模型设置')
    original=Path(item['source'])
    st=original.stat()
    if item['original']!=[st.st_size,st.st_mtime_ns]:
        raise Problem('原文已变更，未提交翻译')
    source=folder/'source.pdf'
    dest=folder/'render.pdf'
    step(2,'检查 PDF 文字层及公式')
    shutil.copyfile(original,source)
    pages=preflight(source)
    batch=Batch(item,folder,api,abort,usage)
    try:
        from engine import translate_pdf
        def progress(percent,stage):
            if batch.error: raise batch.error
            step(4+min(max(percent,0),100)*.89,str(stage)[:150])
        step(4,'加载 PDF2zh 与版面模型')
        try:
            translate_pdf(source,dest,batch,progress,batch.cancelled)
        except Exception:
            if batch.error: raise batch.error
            raise
        if batch.error: raise batch.error
        step(94,'检查中文译文与页数')
        postflight(dest,pages)
        title=item['zhTitle']
        if not CJK.search(title):
            step(96,'核对中文标题')
            title=batch(item['title'])
        if not CJK.search(title): raise Problem('未获得有效中文标题')
        if abort(): raise Interrupted()
        output=folder/'result.pdf'
        dest.replace(output)
        step(100,'等待 Zotero 归档',output=str(output),zhTitle=title,status='done')
    finally:
        batch.close()

def valid_limit(value):
    if type(value) is not int or not 1<=value<=5:
        raise Problem('同时翻译篇数须为 1 到 5 的整数')
    return value

def available_mb():
    return psutil.virtual_memory().available//(1024*1024)

class Jobs:
    def __init__(self,root,api,translate=None,*,memory=available_mb,stagger=None):
        self.root=root.resolve()
        self.root.mkdir(exist_ok=True,parents=True)
        self.api=api
        self.translate=translate
        self.limit=2
        self.memory=memory
        self.stagger=(2.0 if translate is None else 0) if stagger is None else stagger
        self.nextStart=0
        self.gates={}
        self.data={}
        self.cv=threading.Condition(threading.RLock())
        self.busy={}
        self.stopped=False
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def configure(self,value):
        with self.cv:
            self.limit=valid_limit(value)
            self.cv.notify_all()
            return {'concurrency':self.limit}

    def snapshot(self,key):
        with self.cv:
            return dict(self.get(key),serverConcurrency=self.limit)

    def folder(self,key):
        p=self.root/key
        if not ALLOWED.fullmatch(key) or p.resolve().parent!=self.root or p.is_symlink() or p.is_junction():
            raise Problem('不安全的任务路径')
        return p

    def clear_work(self,key):
        """Only after the document process has exited, including forced aborts."""
        folder=self.folder(key)
        for name in ('source.pdf','render.pdf'):
            (folder/name).unlink(missing_ok=True)
        for temp in folder.glob('.pdf2zh-*'):
            if (re.fullmatch(r'\.pdf2zh-[a-z0-9_]{8}',temp.name)
                    and temp.is_dir() and not temp.is_symlink() and not temp.is_junction()
                    and temp.resolve().parent==folder):
                shutil.rmtree(temp)

    def save(self,item,**kw):
        with self.cv:
            record=dict(item,**kw,updated=time.time())
            folder=self.folder(item['id'])
            temp=folder/'job.tmp'
            temp.write_text(json.dumps(record,ensure_ascii=False),encoding='utf8')
            for attempt in range(3):
                try:
                    temp.replace(folder/'job.json')
                    break
                except PermissionError:
                    if attempt==2: raise
                    time.sleep(.04)
            item.update(record)

    def get(self,key):
        with self.cv:
            if key not in self.data:
                p=self.folder(key)/'job.json'
                if not p.exists(): raise Missing()
                item=json.loads(p.read_text(encoding='utf8'))
                if item['id']!=key: raise Problem('任务记录不匹配')
                if item['status']=='running':
                    self.save(item,status='queued',stage='正在恢复上次进度')
                self.data[key]=item
                self.cv.notify_all()
            return self.data[key]

    def submit(self,data):
        key=data.get('id','')
        with self.cv:
            limit=valid_limit(data.get('concurrency',self.limit))
            try:
                old=self.get(key)
                if any(old[k]!=data.get(k) for k in ('provider','source','model')): raise Problem('此任务号已使用')
                self.configure(limit)
                return old.copy()
            except Missing: pass
            item=validate(data)
            info=Path(item['source']).stat()
            folder=self.folder(key)
            if folder.exists() and any(folder.iterdir()): raise Problem('任务目录尚未清理完毕')
            folder.mkdir(exist_ok=True)
            self.save(item,status='queued',stage='排队中',progress=0,usage={},original=[info.st_size,info.st_mtime_ns])
            self.configure(limit)
            self.data[key]=item
            self.cv.notify_all()
            return item.copy()

    def action(self,key,op):
        with self.cv:
            try: item=self.get(key)
            except Missing:
                if op=='cleanup': return {'id':key,'status':'done'}
                raise
            old=item['status']
            if ((op=='cancel' and old not in ('done','cancelled')) or
                    (op=='pause' and old in ('running','queued'))):
                if key in self.busy: self.busy[key].set()
                status,stage=('cancelled','已取消') if op=='cancel' else ('paused','已暂停')
                self.save(item,status=status,stage=stage,error='')
            elif (op=='retry' and old in ('error','cancelled')) or (op=='resume' and old=='paused'):
                self.save(item,status='queued',error='',stage='等待继续',nextTry=0)
            elif op=='cleanup':
                if old not in ('done','cancelled','error') or key in self.busy: raise Problem('任务尚未结束')
                folder=self.folder(key)
                self.clear_work(key)
                for name in ['result.pdf','resume.sqlite','resume.sqlite-journal','resume.sqlite-shm','resume.sqlite-wal','job.tmp']:
                    (folder/name).unlink(missing_ok=True)
                if any(p.name!='job.json' for p in folder.iterdir()):
                    raise Problem('任务目录仍有文件，稍后重试清理')
                (folder/'job.json').unlink(missing_ok=True)
                folder.rmdir()
                self.data.pop(key,None)
            self.cv.notify_all()
            return item.copy()

    def run(self):
        while True:
            with self.cv:
                if self.stopped: return
                job=next((x for x in self.data.values() if x['status']=='queued'
                          and x['id'] not in self.busy and x.get('nextTry',0)<=time.time()),None)
                if job is None or len(self.busy)>=self.limit:
                    self.cv.wait(1)
                    continue
                if self.busy and time.monotonic()<self.nextStart:
                    self.cv.wait(max(.05,self.nextStart-time.monotonic()))
                    continue
                # Leave headroom for the desktop. Only defer new work: never
                # kill a rendering document or discard completed paragraphs.
                key=job['id']
                try:
                    if self.memory() < (1536 if self.busy else 768):
                        stage='可用内存较低，等待释放后自动继续'
                        if job.get('stage')!=stage: self.save(job,stage=stage)
                        self.cv.wait(2)
                        continue
                    stop=threading.Event()
                    self.busy[key]=stop
                    self.nextStart=time.monotonic()+self.stagger
                    if job['provider'] not in self.gates:
                        self.gates[job['provider']]=RequestGate()
                    self.save(job,status='running',stage='准备翻译')
                    threading.Thread(target=self._execute,args=(job,stop),
                                     name='supervisor-'+key,daemon=True).start()
                except Exception as exc:
                    self.busy.pop(key,None)
                    self.failed(job,exc)

    def failed(self,job,exc):
        with self.cv:
            state=dict(status='error',stage='翻译中断',error=public_error(exc))
            try: self.save(job,**state)
            except (OSError,Problem): job.update(state)

    def _execute(self,job,stop):
        key=job['id']
        def abort():
            return stop.is_set() or self.stopped
        def update(**kw):
            with self.cv:
                if not abort(): self.save(job,**kw)
        try:
            if self.translate is None:
                isolated(translate_job,job.copy(),self.folder(key),self.api,
                         self.gates[job['provider']],abort,update)
            else:
                self.translate(job,self.folder(key),self.api,abort,update)
        except Offline:
            try: update(status='queued',stage='等待 DSH 连接',nextTry=time.time()+10)
            except OSError as exc:
                with self.cv:
                    if not abort(): self.failed(job,exc)
        except Exception as exc:
            with self.cv:
                if not abort(): self.failed(job,exc)
        finally:
            try: self.clear_work(key)
            except (OSError,Problem): pass  # retry when Zotero acknowledges cleanup
            finally:
                with self.cv:
                    self.busy.pop(key,None)
                    self.cv.notify_all()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send_json(self,n,obj):
        raw=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(n)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.connection.settimeout(25)
        s=self.server
        if not hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+s.token).encode()):
            return self.send_json(403,{'error':'本机连接未配对'})
        s.last=time.monotonic()
        try:
            endpoint=self.path
            data={}
            if self.command=='POST':
                size=int(self.headers.get('Content-Length','0'))
                if not 0<=size<=65536: raise Problem('请求体过长')
                data=json.loads(self.rfile.read(size) or b'{}')
                if not isinstance(data,dict): raise Problem('请求格式异常')
            match=re.fullmatch(r'/jobs/([a-zA-Z0-9_-]{1,100})(?:/(pause|resume|cancel|retry|cleanup))?',endpoint)
            if self.command=='GET':
                if endpoint=='/health': result={'ok':True,'version':'1.3.1','concurrency':s.jobs.limit}
                elif endpoint=='/models': result=s.jobs.api.models()
                elif match and not match[2]: result=s.jobs.snapshot(match[1])
                else: raise Missing()
            elif endpoint=='/concurrency': result=s.jobs.configure(data.get('concurrency'))
            elif endpoint=='/jobs': result=s.jobs.submit(data)
            elif match and match[2]: result=s.jobs.action(match[1],match[2])
            else: raise Missing()
        except Missing: return self.send_json(404,{'error':'没有该任务'})
        except Offline as exc: return self.send_json(503,{'error':str(exc)})
        except Problem as exc: return self.send_json(400,{'error':str(exc)})
        except Exception as exc: return self.send_json(500,{'error':'请求失败：'+type(exc).__name__})
        self.send_json(200,result)
    do_POST=do_GET

def serve(root=BASE,port=19381,apiport=19382):
    token=(root/'token.txt').read_text(encoding='utf-8-sig').strip()
    if len(token)<24: raise Problem('配对密钥不可用')
    try: server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    except OSError as e:
        if getattr(e,'winerror',0)==10048: return
        raise
    server.token=token
    server.jobs=Jobs(root/'jobs',Harness(token,apiport))
    server.timeout=3
    server.last=time.monotonic()
    with server:
        while True:
            server.handle_request()
            if time.monotonic()-server.last>600 and not server.jobs.busy: break

if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    serve()



