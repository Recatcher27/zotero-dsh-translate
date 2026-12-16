"""Run with the installed venv. Real PDF engines, synthetic documents, local mock DSH."""
import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
def offline(event, args):
    if event == 'socket.connect' and args[1][0] not in ('localhost', '127.0.0.1', '::1'):
        raise RuntimeError('Offline test refuses external connections')
sys.addaudithook(offline)
from service import Jobs, Handler, Harness, available_mb


def run(root):
    import pymupdf
    token = secrets.token_hex(32)
    barrier = threading.Barrier(2)
    seen = set()
    lock = threading.Lock()
    fixtures = {'Copper': '铜试样', 'Nickel': '镍试样'}

    class MockDSH(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self, data):
            raw = json.dumps(data).encode()
            self.send_response(200)
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            assert self.path == '/models'
            self.reply({'models':[{'model':'demo', 'provider':'offline'}]})
        def do_POST(self):
            assert self.path == '/translate'
            data = json.loads(self.rfile.read(int(self.headers['content-length'])))
            assert data['provider']=='offline' and data['effort']=='highest'
            batch = json.loads(data['text'].splitlines()[-1])
            key, = [k for k in fixtures if k in str(batch)]
            with lock:
                first = key not in seen
                seen.add(key)
            if first:
                barrier.wait(timeout=55)
            if key=='Copper': time.sleep(1.5)
            vals = {k: fixtures[key]+'的退火实验表明，热处理后屈服强度提高。'
                    + ''.join(re.findall('⟦[0-9]+⟧', v)) for k,v in batch.items()}
            self.reply({'text': json.dumps(vals), 'effort':'max', 'usage':{'totalTokens':123}})

    dsh = ThreadingHTTPServer(('127.0.0.1',0), MockDSH)
    host = ThreadingHTTPServer(('127.0.0.1',0), Handler)
    host.jobs = jobs = Jobs(root/'jobs',Harness(token, dsh.server_port))
    host.token = token
    for s in (dsh,host):
        threading.Thread(target=s.serve_forever,daemon=True).start()
    opener = build_opener(ProxyHandler({}))
    def call(path, data=None):
        request = Request('http://127.0.0.1:'+str(host.server_port)+path,
                          data=json.dumps(data).encode() if data is not None else None,
                          headers={'Authorization':'Bearer '+token})
        with opener.open(request,timeout=10) as response:
            return json.load(response)
    inputs = {}
    try:
        print('local service', call('/health'), 'free MB', available_mb(), flush=True)
        assert call('/concurrency',{'concurrency':2})=={'concurrency':2}
        for key, title in fixtures.items():
            src=root/(key+'.pdf')
            with pymupdf.open() as pdf:
                p=pdf.new_page()
                p.insert_text((45,65),key+' alloy in thermal treatment',fontname='tiro',fontsize=18)
                p.insert_textbox((45,120,525,380),
                    (key+' alloy samples were annealed at high temperature. The results show that the yield strength increased after heat treatment. ')*3,
                    fontsize=12,fontname='tiro')
                pdf.save(src)
            inputs[key]=(src,hashlib.sha256(src.read_bytes()).digest())
            call('/jobs',dict(id=key,provider='offline',model='demo',source=str(src),
                              title=key,zhTitle=title,concurrency=2))
        start=time.monotonic()
        stages={}
        while time.monotonic()-start<110:
            results={k:call('/jobs/'+k) for k in fixtures}
            for k,job in results.items():
                if stages.get(k)!=job['stage']:
                    stages[k]=job['stage']
                    print(round(time.monotonic()-start,1),k,job['status'],job['stage'],job.get('error',''),flush=True)
                if job['status']=='error':
                    raise AssertionError(job['error'])
            if all(j['status']=='done' for j in results.values()): break
            time.sleep(.25)
        assert not barrier.broken and seen==set(fixtures)
        for k,j in results.items():
            assert j['status']=='done' and j['actualEffort']=='max' and j['zhTitle']==fixtures[k]
            assert j['usage']['totalTokens']==123*j['usage']['calls']
            assert Path(j['output']).parent==root/'jobs'/k
            with pymupdf.open(j['output']) as pdf:
                assert len(pdf)==1
                text=re.sub(r'\s','',pdf[0].get_text())
                assert fixtures[k] in text and all(t not in text for name,t in fixtures.items() if name!=k),text[:100]
            src,digest=inputs[k]
            assert hashlib.sha256(src.read_bytes()).digest()==digest
        print('PASS simultaneous DSH requests, per-paper outputs, progress, titles, original hashes and usage',flush=True)
    finally:
        with jobs.cv:
            jobs.stopped=True
            jobs.cv.notify_all()
            jobs.cv.wait_for(lambda: not jobs.busy,timeout=25)
        for s in (host,dsh):
            s.shutdown()
            s.server_close()

if __name__=='__main__':
    if len(sys.argv)>1:
        sys.stdout=sys.stderr=open(sys.argv[1],'w',encoding='utf-8',buffering=1)
    try:
        with tempfile.TemporaryDirectory(prefix='offline-parallel-') as directory:
            run(Path(directory))
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
