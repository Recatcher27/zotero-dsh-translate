import json, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from backend.translation import protect, restore, decode, Batch, Problem, MARK, byline, nonprose
from service import Jobs

class Fake:
    def __init__(self):
        self.inputs=[]
    def request(self, route, payload, abort):
        src=json.loads(payload['text'].splitlines()[-1])
        self.inputs.append(src)
        cooked={k:'退火后屈服强度'+''.join(m.group() for m in MARK.finditer(text)) for k,text in src.items()}
        if len(self.inputs)==1: cooked['1']='模拟遗漏'
        return {'text':json.dumps(cooked),'effort':'max','usage':{'totalTokens':15}}

class Tests(unittest.TestCase):
    def test_page_counters(self):
        for s in ('1 of 18', '  14\u00a0of 18\n', '{v1} of {v2}', '2 OF 18'):
            self.assertTrue(nonprose(s))
        self.assertFalse(nonprose('14 of 18 samples failed.'))

    def test_affiliation_markers(self):
        names='Jane Lee{v1},{v2}John Liu{v3}Ana Pérez{v4},{v5}Karl Meyer{v6}Anne Liu{v7},{v8}Wei Mo{v9}Li Wang{v10}Chen Su{v11}'
        self.assertTrue(byline(names))
        self.assertTrue(byline('Li Zhou a,b, Jane Zhang b, Xiao Liu a,b,c,*, Wei Chen b'))
        self.assertTrue(byline('Jian Wu,* Mei Li, and John D. Smith*'))
        self.assertTrue(byline('Jian Wu, MeiLi, Yifan An, John D. Smith'))
        self.assertFalse(byline('Li Zhou a,b, Jane Zhang b, Xiao Liu a,b,c reported the results.'))
        self.assertFalse(byline('Grain Size{v1}Yield Strength{v2}Phase Stability{v3}'))
        self.assertFalse(byline('Thermal Conductivity, Elastic Modulus'))
        self.assertFalse(byline(names+' showed an increase in strength.'))
        with tempfile.TemporaryDirectory() as tmp:
            api=Fake()
            q=Batch({'model':'m','provider':'p','effort':'highest'},Path(tmp),api,lambda:False,lambda *_:None)
            try:
                self.assertEqual(q(names),names)
                self.assertFalse(api.inputs)
            finally:q.close()
    def test_untranslated_prose_still_rejected(self):
        class Echo:
            def request(self,route,payload,abort):
                return {'text':payload['text'].splitlines()[-1]}
        with tempfile.TemporaryDirectory() as tmp:
            q=Batch({'model':'m','provider':'p','effort':'highest'},Path(tmp),Echo(),lambda:False,lambda *_:None)
            try:
                with self.assertRaisesRegex(Problem,'长段落缺少中文翻译'):
                    q('The alloy shows a major change in structure after annealing.')
            finally:q.close()

    def test_mask(self):
        src='The yield strength of Al0.5CoCrFeNi reached 350 MPa at 800 °C, {v1} [7].'
        text,parts=protect(src)
        self.assertEqual(restore(text,parts),src)
        for v in ('{v1}','[7]','350 MPa','800 °C','Al0.5CoCrFeNi'):
            self.assertIn(v,parts)
        self.assertEqual(protect('INTRODUCTION')[0],'INTRODUCTION')
        with self.assertRaises(Problem):restore(text+'⟦1⟧',parts)
        with self.assertRaises(Problem):decode('{"1":"甲","3":"丙"}',2)
    def test_batch(self):
        with tempfile.TemporaryDirectory() as temp:
            req={'model':'m','provider':'p','effort':'highest'}
            api=Fake()
            rows=[f"After annealing the yield strength increased to {n} MPa." for n in range(100,108)]
            for run in range(2):
                q=Batch(req,Path(temp),api,lambda:False,lambda *_:None)
                try:
                    with ThreadPoolExecutor(max_workers=8) as pool:
                        out=list(pool.map(q,rows))
                    for i,v in enumerate(out):self.assertIn(str(i+100)+' MPa',v)
                finally:q.close()
                self.assertEqual([len(x) for x in api.inputs],[8,1])
    def test_queue(self):
        def fake(job,folder,api,abort,update):
            while not abort():time.sleep(.01)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/'test.pdf'
            src.write_bytes(b'%PDF-1.7')
            payload=dict(source=str(src),id='A_01',title='Test',provider='example',model='m',effort='highest')
            q=Jobs(root/'jobs',None,fake)
            try:
                with self.assertRaises(Problem):q.submit(dict(payload,id='../'))
                q.submit(payload)
                self.assertEqual(q.submit(payload)['id'],'A_01')
                time.sleep(.05)
                self.assertEqual(q.action('A_01','pause')['status'],'paused')
                self.assertEqual(q.action('A_01','resume')['status'],'queued')
                self.assertEqual(q.action('A_01','cancel')['status'],'cancelled')
                time.sleep(.1)
                q.action('A_01','cleanup')
                self.assertTrue(src.exists())
            finally:
                with q.cv:
                    q.stopped=True
                    q.cv.notify_all()
                q.thread.join(2)
if __name__=='__main__': unittest.main()

