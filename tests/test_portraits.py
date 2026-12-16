from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz
from engine.portraits import _moves, reflow_portraits


def glyphs(text):
    return [dict(c=c,origin=(50+i%22*10,218+i//22*15),
                 bbox=(50+i%22*10,206+i//22*15,60+i%22*10,220+i//22*15))
            for i,c in enumerate(text)]


class PortraitTests(unittest.TestCase):
    def test_wrap_around_face_without_splitting_names(self):
        face=fitz.Rect(50,206,114,286)
        column=fitz.Rect(50,205,290,329)
        chars=glyphs("王教授研究高熵合金的摩擦性能。Haifeng Wang 教授随后继续开展研究。"*2)
        points=_moves(chars,face,column)
        self.assertEqual(len(points),len(chars))
        for c in chars:
            x,y=points[c["origin"]]
            self.assertGreaterEqual(x,121 if y<300 else 50)
            self.assertLessEqual(x+10,290)
            self.assertLessEqual(y+2,330)
        pos="".join(c["c"] for c in chars).index("Haifeng")
        self.assertEqual(len({points[c["origin"]][1] for c in chars[pos:pos+7]}),1)

    def test_unsupported_or_cramped_text_is_untouched(self):
        face=fitz.Rect(50,206,114,286)
        col=fitz.Rect(50,205,290,280)
        self.assertFalse(_moves(glyphs("John Smith received a degree."),face,col))
        self.assertFalse(_moves(glyphs("中文简介"*80),face,col))

    def test_normal_page_remains_byte_identical(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"test.pdf"
            out=path.with_name("candidate.pdf")
            with fitz.open() as doc:
                doc.new_page().insert_text((30,48),"Unrelated article text.")
                doc.save(path)
            before=path.read_bytes()
            self.assertEqual(reflow_portraits(path,path,out),path)
            self.assertFalse(out.exists())
            self.assertEqual(path.read_bytes(),before)
