"""Offline rendering smoke test. No model calls or Zotero data required."""
import concurrent.futures
import hashlib
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

import pymupdf
import engine

def offline_guard(event, args):
    if event == "socket.connect" and args[1][0] not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("Offline test must never connect outside the machine")

def write_input(path):
    with pymupdf.open() as doc:
        for i in range(2):
            page = doc.new_page(width=595, height=842)
            page.insert_text((50, 82), "Experimental results" if i else "Annealing of stainless steel", fontsize=20, fontname="tiro")
            for j in range(5):
                page.insert_textbox((50, 128+j*115, 545, 221+j*115),
                    f"The yield strength of the alloy increased from 350 MPa to 580 MPa after annealing. "
                    f"The alloy specimen {i+1}{j+1} showed higher strength and stable ductility at ambient temperature. "
                    "The grain size was measured using scanning electron microscopy.",
                    fontsize=12, fontname="tiro")
        doc.save(path)

def run(folder):
    sys.addaudithook(offline_guard)
    print("BabelDOC assets", engine.check_assets(), flush=True)
    src, dest = folder / "Original.pdf", folder / "不锈钢退火.pdf"
    write_input(src)
    def digest():
        return hashlib.sha256(src.read_bytes()).hexdigest()
    before = digest()
    seen = []
    def translate(s):
        seen.append(s)
        if "Annealing of" in s:
            return "不锈钢退火"
        if "Experimental results" in s:
            return "实验结果"
        return "退火后合金屈服强度由 350 MPa 提高到 580 MPa。试样表现出较高的强度和稳定的延展性。采用扫描电子显微镜测量晶粒尺寸。" + "".join(re.findall(r"\{v\d+\}", s))
    def show(p, s):
        print(f"{p:.1f} {s}", flush=True)
    for _ in range(2):
        engine.translate_pdf(src, dest, translate, show, lambda:False)
        assert before == digest()
        with pymupdf.open(dest) as out:
            assert out.page_count == 2
            for page in out:
                content = unicodedata.normalize("NFC", page.get_text())
                assert "580" in content and "合金" in content, content[:200]
            print("translated", len(seen), "calls", out[0].get_text()[:80])
    old = dest.read_bytes()
    class TestError(Exception):
        pass
    def fail(_):
        raise TestError("offline callback failure")
    try:
        engine.translate_pdf(src, dest, fail, lambda *args:None, lambda:False)
    except TestError:
        pass
    else:
        raise AssertionError("Failed translation must not produce an output")
    try:
        engine.translate_pdf(src, dest, translate, show, lambda:True)
    except concurrent.futures.CancelledError:
        pass
    else:
        raise AssertionError("Cancellation must propagate")
    assert dest.read_bytes() == old and digest() == before
    assert not list(folder.glob(".pdf2zh-*"))
    print("PASS: serial reuse, page count, original integrity, failure, cancellation, cleanup")

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="offline-engine-") as tmp:
        run(Path(tmp))
