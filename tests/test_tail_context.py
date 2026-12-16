"""Synthetic checks for preserving references without losing adjacent prose."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock

from backend.tail_context import additional_reference_ids
from engine.vendor.reference_layout import _records, _supplemental_ids
from engine.vendor.reference_skip import find_reference_paragraph_ids


def page(*texts):
    return NS(pdf_paragraph=[NS(unicode=t, debug_id=i, layout_label="text")
                             for i, t in enumerate(texts)])


def refs(first=43, n=4):
    return [f"[{i}] A. Doe, B. Lane, Friction of alloys, Wear 400 (2022) 100–110."
            for i in range(first, first+n)]


def ids(p):
    return {id(r) for r in p.pdf_paragraph}


class TailContext(unittest.TestCase):
    def setUp(self):
        self.body = page(*(["The measured coefficient of friction increased."] * 32))

    def detect(self, *tail):
        doc = NS(page=[self.body, *tail])
        return find_reference_paragraph_ids(doc, supplemental=_supplemental_ids)

    def test_continuation_may_start_in_the_middle_and_cross_a_page(self):
        a, b = page(*refs(44, 2)), page(*refs(46, 3))
        self.assertEqual(self.detect(a, b), ids(a) | ids(b))
        self.assertEqual(additional_reference_ids([self.body, a, b], ids(a)), ids(b))
        self.assertFalse(self.detect(a, page(*refs(48, 2))))
        self.assertFalse(self.detect(page(*refs(1, 3))))
        self.assertFalse(self.detect(a, b, page("End"), page("More"), page("Final")))

    def test_split_suffix_and_alternate_numbering(self):
        records = []
        for i in range(21, 25):
            records.extend([f"({i}) Wang, J. Friction research, J. Tribol.", "2024, 43, 120."])
        tail = page(*records)
        self.assertEqual(self.detect(tail), ids(tail))

    def test_prose_negative_controls(self):
        self.assertFalse(self.detect(page("References", "1. We model wear.", "2. Our model is valid.")))
        for example in ("We found a difference in 2024 at 100–110 K.",
                        "Smith, A. et al. (2024) showed that the range was 20–30 MPa.",
                        "Smith et al. (2024) measured hardness over the range 20–30 MPa.",
                        "A. Li, B. Tang, and C. Huang reported results in 2022.",
                        "The dataset is available at https://doi.org/10.1234/data."):
            with self.subTest(example=example):
                self.assertFalse(self.detect(page(*(f"[{i}] {example}" for i in range(21, 26)))))

    def test_exit_on_the_same_page_and_stay_out_across_pages(self):
        for stop in ("Highlights", "Declaration of interests", "Author biographies",
                     "Qing ZHOU. He received his Ph.D. degree in 2002.",
                     "Jane DOE. She obtained a master's degree in engineering.",
                     "He received his Ph.D. in 2004.", "She obtained her degree in 2010."):
            with self.subTest(stop=stop):
                tail = page("References", *refs(), stop, "This material needs translation.")
                self.assertEqual(self.detect(tail, page(*refs(51))),
                                 {id(r) for r in tail.pdf_paragraph[1:5]})
        tail = page("References", *refs(), "Fig. 3. Measurements.", "More prose.")
        tail.pdf_paragraph[5].layout_label = "figure_caption"
        self.assertEqual(self.detect(tail), {id(r) for r in tail.pdf_paragraph[1:5]})

    def test_biography_within_the_last_native_reference_block(self):
        lines = refs(51, 1) + ["Qing ZHOU. He received his Ph.D.", "degree in 2008."]
        native = NS(rect=NS(width=600), get_text=lambda *a, **kw: {"blocks": [{"lines": [
            {"bbox": [20, 10*i, 210, 10*i+9], "spans": [{"text": t}]}
            for i, t in enumerate(lines)]}]})
        records = _records(native, NS(boxes=[]))
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].unicode, lines[0])
        self.assertIn("degree in 2008", records[1].unicode)

    def test_native_fuse_and_combined_height_are_enforced(self):
        tail = page("References", *refs())
        probe = Mock(return_value=set())
        self.assertFalse(find_reference_paragraph_ids(NS(page=[tail]), supplemental=probe))
        probe.assert_not_called()
        first, second = page(*refs()), page(*refs(60))
        body = page(*(["Some body text."] * 10))
        self.assertFalse(additional_reference_ids([body, first, second], ids(first)))
        failed = Mock(side_effect=ValueError("bad optional input"))
        doc = NS(page=[self.body, tail])
        self.assertEqual(find_reference_paragraph_ids(doc, supplemental=failed),
                         find_reference_paragraph_ids(doc))
