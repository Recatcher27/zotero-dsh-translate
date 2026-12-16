"""Offline regression tests for split author lists and scientific headings."""
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from backend.translation import Batch, Problem, byline, nonprose, protect


# Synthetic author list split into two BabelDOC-style paragraphs.
AUTHORS = (
    "Ivy FOX{v1}Noel SUN{v2}",
    "Kai MA{v1}Lena FORD{v2},{v3}, Alexander WINTERS{v4}Bo SUN{v5}"
    "Marissa REED{v6},{v7}, Nina WEST",
)
HEADINGS = "Bright Field TEM{v1}Dark Field TEM{v2}High Resolution TEM{v3}"
JOB = {"provider": "mock", "model": "offline", "effort": "high"}


def batch(folder, api):
    return closing(Batch(JOB, Path(folder), api, lambda: False, lambda *_: None))


class AuthorLineTests(unittest.TestCase):
    def test_split_uppercase_surnames_bypass_the_model(self):
        masked, parts = protect(AUTHORS[1])
        self.assertEqual((len(masked), len(parts)), (87, 12))
        api = Mock()
        with tempfile.TemporaryDirectory() as tmp, batch(tmp, api) as translate:
            for text in AUTHORS:
                with self.subTest(text=text):
                    self.assertTrue(byline(text))
                    self.assertTrue(nonprose(text))
                    self.assertEqual(translate(text), text)
        api.request.assert_not_called()

    def test_names_in_sentences_and_technical_acronyms_are_not_bylines(self):
        for text in (
            AUTHORS[1] + " reported an increase in wear resistance.",
            "SEM Images{v1}TEM Images{v2}EBSD Maps{v3}",
            HEADINGS,
            "X. Liu a,1, Z. Yun b,2, Z. Wang c, 2022",
            "this Wang a,b, Yi Liu a, Lin Chen b, Wen Bai c",
            "Results, Hui Tan, Jun Cheng, Jiao Chen, Qichun Sun, Shengyu Zhu",
            "Geng, Hui Tan, Jun Cheng",
            "An Overview, An Introduction, An Evaluation",
            "The EBSD and TEM results show finer grains after annealing.",
        ):
            with self.subTest(text=text):
                self.assertFalse(byline(text))
                self.assertFalse(nonprose(text))

    def test_author_initials_numbered_footnotes_and_partial_first_name(self):
        for line in (
            "J.Z. Li a, X.F. Han a, R.H. Sun b, S. Lin{v1},{v2}, Jian Wu a,**",
            "Jie Lin a,1, Xiao Sun a,1,**, Wei Tan b, Anya Li{v1}, Qing Sun a,c,*",
            "Martin Fischer a, M.K. Gupta b,e, Peter T. Jones a, David Owen a,*",
            "lin Wang a,b, Xiao Tang a,*, Jane Li a, Chen Zhou a, Qi Wu{v1}",
            "Geng, Hui Tan, Jun Cheng, Jiao Chen, Qichun Sun, Shengyu Zhu, Jun Yang",
            "Qingchun Chen a,b, An Li c, Juan Du{v1},{v2}, Tianyu Zhao a, Yuan Wang d, Yangfang Li a,b,**",
        ):
            with self.subTest(line=line):
                self.assertTrue(nonprose(line))
                self.assertFalse(nonprose(line+" found finer grains after annealing."))

    def test_untranslated_headings_still_fail_and_good_text_stays_cached(self):
        source = "The yield strength increased to 350 MPa after annealing."
        api = Mock()

        def reply(route, payload, abort):
            inputs = json.loads(payload["text"].splitlines()[-1])
            if inputs["1"].startswith("The yield strength"):
                return {"text": json.dumps({"1": "退火后屈服强度提高至 ⟦1⟧。"})}
            return {"text": json.dumps(inputs)}

        api.request.side_effect = reply
        with tempfile.TemporaryDirectory() as tmp:
            with batch(tmp, api) as translate:
                self.assertEqual(translate(source), "退火后屈服强度提高至 350 MPa。")
                with self.assertRaisesRegex(Problem, "长段落缺少中文翻译"):
                    translate(HEADINGS)
            self.assertEqual(api.request.call_count, 3)  # Body, headings, repair.
            api.reset_mock()
            with batch(tmp, api) as resumed:
                self.assertEqual(resumed(source), "退火后屈服强度提高至 350 MPa。")
                self.assertEqual(resumed(AUTHORS[1]), AUTHORS[1])
            api.request.assert_not_called()
