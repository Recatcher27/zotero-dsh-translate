from types import SimpleNamespace as NS
import unittest
from engine.vendor.reference_skip import find_reference_paragraph_ids


class References(unittest.TestCase):
    def test_running_author_header_at_page_break(self):
        def page(rows):
            return NS(pdf_paragraph=[NS(layout_label="text",unicode=s,debug_id=i)
                                    for i,s in enumerate(rows)])
        a=page(["Ordinary text."]*35+["References","[1] Roy S, Wang Y.",
                                        "Investigating wear. Wear 2024; 12: 34-36.","8"])
        b=page(["Tribology International 189 (2023) 108980","Y. Liu et al.",
                "[2] Smith B, Zhang J. Test. Wear 2023; 10: 13-17.",
                "[3] Zhou K. Heat. Wear 2024; 11: 14-16."])
        refs=find_reference_paragraph_ids(NS(page=[a,b]))
        self.assertIn(id(a.pdf_paragraph[-3]),refs)
        self.assertIn(id(b.pdf_paragraph[-1]),refs)

    def test_finish_right_column_above_author_portraits(self):
        from engine.vendor.reference_layout import _reading_order
        def row(x,y,s):
            return NS(bounds=(x,y,x+135,y+10),unicode=s)
        rows=[row(45,62,"[49] Roy S. Example."),row(45,94,"[50] Long title"),
              row(95,183,"Fei CHEN. He received his Ph.D. degree in 2020."),
              row(310,62,"of a long article."),row(310,94,"[51] More."),
              row(310,183,"He then worked on alloys.")]
        self.assertEqual([rows.index(r) for r in _reading_order(rows,570)],[0,1,3,4,2,5])

    def masks(self, rows):
        parts=[NS(layout_label='text',unicode=s,debug_id=i) for i,s in enumerate(rows)]
        doc=NS(page=[NS(pdf_paragraph=parts)])
        found=find_reference_paragraph_ids(doc)
        return [i for i,p in enumerate(parts) if id(p) in found]

    def test_unheaded_bibliography_with_split_entries(self):
        body=['This is the article body.']*20+['Published online: February 29, 2024']
        refs=[]
        for i in range(1,5):
            refs.extend([f'[{i}] A. Liu, M. Brown, J. Mater. Sci.,','2024, 72, 1034.'])
        self.assertEqual(self.masks(body+refs+['Supporting Information','Further figures']),
                         list(range(len(body),len(body)+len(refs))))

    def test_prose_citations_not_a_bibliography(self):
        rows=['This is the article body.']*20
        rows.extend(f'[{i}] We report results from 2024, including tests, at room temperature.'
                    for i in range(1,6))
        self.assertEqual(self.masks(rows),[])
