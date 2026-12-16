import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pymupdf
from backend.front_matter import author_region, in_author_region, read_author_regions
from backend.translation import Batch, nonprose


TITLE = "Microstructure and sliding wear of a new alloy"
NAMES = "Liyun Zhang a, Van Son b, Kim Lee c, Chung Park d"
AFFILIATION = "a Department of Physics, Test University"


class FirstPageTests(unittest.TestCase):
    def test_fragment_only_recognized_in_current_paper(self):
        lines = [(.15, TITLE[:19]), (.18, TITLE[19:]), (.22, NAMES), (.25, AFFILIATION)]
        band = author_region(lines,TITLE)
        fragment = "Zhang{v1}Van Son{v2}Kim Lee"
        self.assertFalse(nonprose(fragment))
        self.assertTrue(in_author_region(fragment,(band,)))
        self.assertFalse(in_author_region(fragment,()))
        self.assertFalse(in_author_region("Chung Park reported a new mechanism.",(band,)))
        self.assertFalse(in_author_region(AFFILIATION,(band,)))
        self.assertFalse(in_author_region("Kim Lee and Tang Wu",(band,)))

    def test_do_not_exempt_prose_or_unknown_boundaries(self):
        lines = [(.17,TITLE),(.22,NAMES),(.25,AFFILIATION)]
        self.assertFalse(author_region(lines,"Another paper with a completely different title"))
        self.assertFalse(author_region(lines[:2],TITLE))
        self.assertFalse(author_region([(.18,TITLE),(.6,NAMES),(.66,AFFILIATION)],TITLE))
        for prose in ("The samples were heated, tested and measured.",
                      "Bright Field TEM, Dark Field TEM, High Resolution TEM",
                      "Fig. 1: Zhang, Lee, Wu and coauthors",
                      "Results and Discussion, Mechanical Properties"):
            self.assertFalse(author_region([lines[0],(.22,prose),lines[2]],TITLE))

    def test_title_composition_subscript(self):
        title = "FeCrMnVSi high entropy alloy coatings with enhanced frictional properties"
        lines = [(.2,title.replace("VSi ","VSix ")),(.26,NAMES),(.31,AFFILIATION)]
        self.assertTrue(author_region(lines,title))

    def test_preproof_extra_page_and_missing_text_layer(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"source.pdf"
            with pymupdf.open() as pdf:
                pdf.new_page()
                page = pdf.new_page()
                for y,s in ((135,TITLE),(168,NAMES),(190,AFFILIATION)):
                    page.insert_text((38,y),s)
                pdf.save(path)
            self.assertEqual(len(read_author_regions(path,TITLE)),1)
            api=Mock()
            job=dict(model="offline",provider="test",effort="high",title=TITLE)
            with closing(Batch(job,Path(folder),api,lambda:False,lambda *_:None)) as b:
                s="Zhang{v1}Van Son{v2}Kim Lee"
                self.assertEqual(b(s),s)
            api.request.assert_not_called()
            self.assertFalse(read_author_regions(path.with_name("missing.pdf"),TITLE))
