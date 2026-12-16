"""Stage a self-contained x64 CPython for the local typesetting service.

Run on a build machine with this project's prepared .venv. The target machine
does not need a Python installation or pip. No venv launchers are copied.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
SITE = VENV / "Lib" / "site-packages"
ABI = "312"
# The service never launches PDF2zh's CLI, HTTP server, or Gradio application.
OMIT_DISTS = {
    "pip", "ruff", "gradio", "gradio-client", "gradio-i18n", "gradio-pdf",
    "pandas", "groovy", "safehttpx", "sse-starlette", "uvicorn",
}
SKIP_DIRS = {"test", "tests", "testsuite", "benchmarks", "__pycache__", ".git"}
SKIP_EXT = {".pyc", ".pyo", ".exe", ".bat", ".cmd", ".pth", ".pdb", ".lib", ".whl"}
SKIP_NAMES = {"direct_url.json", "REQUESTED", "INSTALLER", "RECORD"}


def _amd64(path: Path) -> bool:
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            return False
        f.seek(0x3C)
        f.seek(struct.unpack("<I", f.read(4))[0])
        return f.read(6) == b"PE\0\0\x64\x86"


def _base_python() -> Path:
    conf = (VENV / "pyvenv.cfg").read_text(encoding="utf-8")
    version = re.search(r"(?m)^version\s*=\s*(\d+)\.(\d+)", conf)
    if not version or "".join(version.groups()) != ABI:
        raise RuntimeError("Project requires a prepared CPython 3.12 x64 environment")
    configured = os.environ.get("PAPER_DSH_BUILD_PYTHON")
    dsh = Path(os.environ.get("DSH_HOME") or Path.home()/".dsh")
    base = Path(re.search(r"(?m)^home\s*=\s*(.+)$", conf).group(1).strip())
    candidates = [Path(configured)] if configured else [
        base, dsh / "dsh-runtimes/dsh-primary-runtime/dependencies/python"
    ]
    for folder in candidates:
        # Use only a standalone distribution. Developer-specific trust
        # configuration and machine-specific sitecustomize must stay behind.
        if (folder/"Lib"/"codex-rejected-cas.pem").exists():
            continue
        if ((folder/"python312.dll").is_file() and (folder/"Lib/os.py").is_file()
                and _amd64(folder/"python.exe") and _amd64(folder/"pythonw.exe")):
            return folder.resolve()
    raise RuntimeError("Set PAPER_DSH_BUILD_PYTHON to a standalone CPython 3.12 x64 directory")


def _stdlib(base: Path):
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "LICENSE.txt",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        yield base / name, Path(name)
    for file in (base / "DLLs").iterdir():
        if (file.suffix.lower() in {".pyd", ".dll"}
                and not file.name.startswith(("_test", "tcl", "tk86", "_tkinter", "_ctypes_test"))):
            yield file, file.relative_to(base)
    ignored = SKIP_DIRS | {"site-packages", "ensurepip", "tkinter", "turtledemo", "idlelib", "venv"}
    for root, dirs, names in os.walk(base / "Lib"):
        dirs[:] = [n for n in dirs if n not in ignored]
        for name in names:
            if name in ("sitecustomize.py", "usercustomize.py"):
                continue
            if name.endswith((".py", ".txt", ".pickle")):
                file = Path(root) / name
                yield file, file.relative_to(base)


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _wheels():
    installed = {}
    for meta in SITE.glob("*.dist-info"):
        package, version = meta.name[:-10].rsplit("-", 1)
        installed[_canonical(package), version] = meta
    for line in (ROOT / "engine/requirements.lock").read_text(encoding="utf8").splitlines():
        if not line or line.startswith("#"):
            continue
        package, version = line.split("==")
        package = _canonical(package)
        if package in OMIT_DISTS:
            continue
        meta = installed.get((package, version))
        if not meta:
            raise RuntimeError(f"Missing locked wheel {line}")
        # The wheel's file manifest is an allowlist. Untracked files, local
        # interpreter state and generated entry points cannot enter the bundle.
        with (meta / "RECORD").open(encoding="utf8", newline="") as fd:
            for row in csv.reader(fd):
                rel = PurePosixPath(row[0].replace("\\", "/"))
                if (not rel.parts or rel.is_absolute() or ":" in str(rel) or ".." in rel.parts
                        or set(rel.parts) & SKIP_DIRS or rel.suffix.lower() in SKIP_EXT
                        or rel.name in SKIP_NAMES or rel.name.startswith("opencv_videoio_ffmpeg")):
                    continue
                if rel.parts[0] == "onnx" and len(rel.parts)>1 and rel.parts[1] in {"backend","examples"}:
                    continue
                yield SITE / rel, Path("Lib/site-packages") / rel


def stage_python(dest: Path) -> None:
    """Write only to a new or empty directory. Fail before packaging stale files."""
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise FileExistsError(f"Python staging directory is not empty: {dest}")
    base = _base_python()
    selected = {}
    for src, rel in (*_stdlib(base), *_wheels()):
        if rel in selected and selected[rel]!=src:
            raise RuntimeError(f"Conflicting Python runtime file {rel}")
        selected[rel] = src
    for folder in {rel.parent for rel in selected}:
        (dest / folder).mkdir(exist_ok=True, parents=True)
    def copy(rel):
        src = selected[rel]
        if src.is_symlink() or src.is_junction():
            raise ValueError(f"Linked wheel file {rel}")
        shutil.copyfile(src, dest / rel)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(copy, selected))
    subprocess.run([str(dest/"python.exe"), "-E", "-s", "-B", "-X", "utf8", "-c",
        "from pathlib import Path;import sys,sqlite3,ssl,psutil,pymupdf;"
        "assert Path(sys.base_prefix).resolve()==Path.cwd().resolve();"
        "assert sys.version_info[:2]==(3,12);print('Staged CPython',sys.version.split()[0])"],
        check=True, cwd=dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    stage_python(parser.parse_args().dest)
