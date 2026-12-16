"""Offline checks for the Windows Python payload, independent of live profiles."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.portable_runtime import ROOT


STAGE = ROOT / "tmp" / "deploy-runtime" / "python"
PROBE = """
import multiprocessing as mp
import sys
from pathlib import Path


def offline(event, args):
    if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("Network access forbidden in offline smoke test")


sys.addaudithook(offline)
root = Path(sys.executable).parent
assert Path.cwd() == Path.home() == Path(__file__).parent
assert Path(sys.prefix) == Path(sys.base_prefix) == root
assert all(Path(p) == Path.cwd() or Path(p).is_relative_to(root) for p in sys.path)


def worker():
    import psutil
    import pymupdf
    import sqlite3
    assert psutil.Process().pid
    assert pymupdf.version[0]
    assert sqlite3.sqlite_version


if __name__ == "__main__":
    import ssl
    import cv2
    import onnxruntime
    from sklearn.cluster import DBSCAN
    from babeldoc.format.pdf import high_level
    from pdf2zh_next import high_level as pdf_high_level
    from pdf2zh_next.config.model import SettingsModel
    from pdf2zh_next.translator.base_translator import BaseTranslator
    assert ssl.create_default_context()
    child = mp.get_context("spawn").Process(target=worker)
    child.start()
    child.join(45)
    if child.is_alive():
        child.terminate()
        child.join()
        raise RuntimeError("Spawn timed out")
    assert child.exitcode == 0
    Path("probe.ok").write_text("ok", encoding="ascii")
"""


@unittest.skipUnless(os.name == "nt" and (STAGE / "python.exe").is_file(),
                     "Requires staged Windows runtime")
class PortableRuntime(unittest.TestCase):
    def test_isolated_launchers(self):
        for name in ("python.exe", "pythonw.exe"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(
                    prefix="独立 & probe ", dir=STAGE.parent) as tmp:
                work = Path(tmp)
                script = work / "external.py"
                script.write_text(PROBE, encoding="utf8")
                system = os.environ["SystemRoot"]
                env = dict(SystemRoot=system, WINDIR=system, PATH=system + r"\System32",
                           USERPROFILE=tmp, HOME=tmp, APPDATA=tmp, LOCALAPPDATA=tmp,
                           TEMP=tmp, TMP=tmp, PYTHONPATH="X:/invalid", PYTHONHOME="X:/invalid",
                           OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
                subprocess.run([STAGE / name, "-E", "-s", "-B", "-X", "utf8", script],
                               check=True, env=env, cwd=tmp, timeout=120)
                self.assertEqual((work / "probe.ok").read_text("ascii"), "ok")
