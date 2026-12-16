"""DSH Desktop integration for the Windows offline installer.

The small registration script runs in the bundled Node process. DSH itself
loads the plugin in its own runtime. No npm installation, shell or network
access is required.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


# Build-time inputs: official Node 24.18.0 Windows x64 release and its LICENSE.
# https://nodejs.org/dist/v24.18.0/SHASUMS256.txt
# https://raw.githubusercontent.com/nodejs/node/v24.18.0/LICENSE
_NODE = {
    "node.exe": "9a4eb5f1c29c6a2e93852ead46b999e284a6a5ca8bab4d4e241d587d025a52de",
    "LICENSE": "148eacf7863ef4329224a29398623077200a27194aa075569faf4a0a85566ca5",
}


def _verified(file: Path) -> bool:
    if not file.is_file() or file.is_symlink():
        return False
    with file.open("rb") as inp:
        return hashlib.file_digest(inp, "sha256").hexdigest() == _NODE[file.name]


def stage_node(dest: Path) -> Path:
    """Build only. Copy the verified runtime and license into app/node/."""
    dest = Path(dest)
    root = Path(__file__).resolve().parents[1]
    source = Path(os.environ.get("PAPER_DSH_NODE_DIR") or root / "tmp" / "deploy-dsh" / "node")
    if not all(_verified(source / name) for name in _NODE):
        raise RuntimeError("需要经校验的 Node.js 24.18.0 Windows x64 版和对应 LICENSE，请检查 PAPER_DSH_NODE_DIR。")
    dest.mkdir(parents=True, exist_ok=True)
    for name in _NODE:
        if (source / name).resolve() != (dest / name).resolve():
            shutil.copyfile(source / name, dest / name)
        if not _verified(dest / name):
            raise RuntimeError(f"复制后校验失败：{name}")
    return dest / "node.exe"


def default_profile() -> Path:
    configured = os.environ.get("DSH_HOME")
    home = Path(configured).expanduser() if configured else Path.home() / ".dsh"
    return home / "profiles" / "desktop"


def _run(root: Path, profile: Path | None, action: str, preview: bool) -> dict:
    app = Path(root).resolve()
    target = Path(profile if profile is not None else default_profile()).expanduser().resolve()
    node = app / "node" / "node.exe"
    script = app / "tools" / "dsh-profile.mjs"
    if not (target / "package.json").is_file():
        raise RuntimeError(f"未找到已初始化的 DSH 桌面配置。请先启动一次 DSH 并完全退出，然后重试。\n{target}")
    if not script.is_file() or not _verified(node):
        raise RuntimeError("安装包中的 DSH 注册程序缺失或已损坏。请重新解压完整安装包。")
    # In particular, do not inherit NODE_OPTIONS or account/API variables.
    env = {k: v for k,v in os.environ.items()
           if k.upper() in {"SYSTEMROOT","WINDIR","TEMP","TMP","USERPROFILE","HOMEDRIVE","HOMEPATH"}}
    mode = "preview" if preview else "apply"
    try:
        result = subprocess.run(
            [str(node), str(script), action, str(target), mode],
            cwd=app, env=env, stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as error:
        raise RuntimeError(f"无法运行 DSH 注册程序：{error}") from error
    if result.returncode:
        msg = result.stderr.strip() or f"退出码 {result.returncode}"
        raise RuntimeError(f"DSH 插件配置失败。{msg[:900]}")
    try:
        report = json.loads(result.stdout)
    except ValueError as error:
        raise RuntimeError("无法读取 DSH 注册程序的结果。") from error
    if not isinstance(report, dict) or report.get("action") != action or report.get("mode") != mode:
        raise RuntimeError("DSH 注册程序返回的操作不匹配。")
    return report


def install_dsh(root: Path, profile: Path | None = None, *, preview: bool = False) -> dict:
    return _run(root, profile, "Install", preview)


def uninstall_dsh(root: Path, profile: Path | None = None, *, preview: bool = False) -> dict:
    return _run(root, profile, "Uninstall", preview)
