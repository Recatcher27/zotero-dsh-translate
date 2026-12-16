"""Install the local XPI in a closed Windows Zotero profile.

The caller closes Zotero first. Only our XPI is changed; Zotero owns add-on
registration, preferences and the library. No account or library access.
"""
from __future__ import annotations

import configparser
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile


ADDON_ID = "paper-dsh@local.zotero"
XPI_NAME = ADDON_ID + ".xpi"


def _registry(ini):
    if ini is not None:
        return Path(ini).resolve()
    roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return roaming / "Zotero" / "Zotero" / "profiles.ini"


def _read_profiles(ini):
    registry = _registry(ini)
    if not registry.is_file():
        return {}, set()
    cfg = configparser.ConfigParser(interpolation=None)
    try:
        cfg.read_string(registry.read_text(encoding="utf-8-sig"))
    except (UnicodeError, configparser.Error) as exc:
        raise RuntimeError(f"无法读取 Zotero 配置列表，请检查 {registry}") from exc
    root = registry.parent.resolve()
    names, defaults = {}, set()
    for section in cfg.sections():
        row = cfg[section]
        install = section.lower().startswith("install")
        if not install and not re.fullmatch(r"Profile\d+", section, re.I):
            continue
        raw = row.get("Default" if install else "Path", "").strip()
        if not raw:
            continue
        path = Path(raw.replace("\\", "/"))
        relative = not path.is_absolute() if install else row.getboolean("IsRelative", fallback=not path.is_absolute())
        if relative:
            if path.drive or path.root or ".." in path.parts:
                continue
            path = (root / path).resolve()
            if not path.is_relative_to(root) or path == root:
                continue
        elif path.is_absolute():
            path = path.resolve()
        else:
            continue
        if not path.is_dir():
            continue
        if install or row.getboolean("Default", fallback=False):
            defaults.add(path)
        if not install:
            names.setdefault(path, set()).add(row.get("Name", section))
    return names, defaults.intersection(names)


def profiles(ini: Path | None = None) -> list[Path]:
    """Existing registered profile directories, in profiles.ini order."""
    return list(_read_profiles(ini)[0])


def resolve_profile(profile: Path | str | None = None, ini: Path | None = None) -> Path:
    """Select a registered profile by name or path; never infer from recency."""
    names, defaults = _read_profiles(ini)
    if profile:
        value = Path(profile).expanduser()
        if value.is_absolute():
            path = value.resolve()
            if path in names:
                return path
            # A portable or custom Zotero profile may have no profiles.ini.
            if not _registry(ini).exists() and any((path / marker).is_file() for marker in ("prefs.js", "user.js")):
                return path
        matches = [path for path, aliases in names.items() if str(profile) in aliases]
        if len(matches) == 1:
            return matches[0]
        raise RuntimeError(f"无法唯一确认所选 Zotero 配置，请指定配置文件夹的完整路径。{profile}")
    if len(defaults) == 1:
        return next(iter(defaults))
    if len(names) == 1:
        return next(iter(names))
    if not names:
        raise RuntimeError("没有找到 Zotero 配置。请先安装并打开一次 Zotero 10，正常退出后再安装。")
    raise RuntimeError("检测到多个 Zotero 配置，无法确定默认配置。请指定其中一个文件夹。\n"
                       + "\n".join(str(path) for path in names))


def _reject_link(path):
    if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
        raise RuntimeError(f"遇到链接或联接点，已停止更改。{path}")


def _target(profile):
    root = Path(profile).resolve(strict=True)
    if not root.is_dir():
        raise RuntimeError(f"找不到 Zotero 配置文件夹。{root}")
    extensions = root / "extensions"
    _reject_link(extensions)
    target = extensions / XPI_NAME
    _reject_link(target)
    if target.exists() and not target.is_file():
        raise RuntimeError(f"插件路径已被其他文件夹占用。{target}")
    return target


def _inspect(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            if package.namelist().count("manifest.json") != 1:
                raise ValueError
            if package.getinfo("manifest.json").file_size > 1024 * 1024:
                raise ValueError
            manifest = json.loads(package.read("manifest.json"))
            version = manifest["version"]
            if (manifest["applications"]["zotero"]["id"] != ADDON_ID
                    or not isinstance(version, str) or not version.strip()):
                raise ValueError
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, RuntimeError) as exc:
        raise RuntimeError("不能确认 XPI 属于 PDF 全文翻译（DSH），已保留原文件。") from exc
    return version


def _hash(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _write(target, data, previous):
    # Publish the completed file on the same volume; never truncate an
    # installed XPI, even if the package fails to copy.
    target.parent.mkdir(exist_ok=True)
    _reject_link(target.parent)
    pending = None
    try:
        if data is not None:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".paper-dsh-", suffix=".tmp", delete=False) as f:
                pending = Path(f.name)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        _reject_link(target)
        if (target.read_bytes() if target.exists() else None) != previous:
            raise RuntimeError("Zotero 插件文件已被其他程序更改，已停止操作。")
        if data is None:
            target.unlink()
        else:
            os.replace(pending, target)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def _apply(profile, backup_dir, new, expected_sha256=None):
    target = _target(profile)
    previous = target.read_bytes() if target.is_file() else None
    old_version = _inspect(previous) if previous is not None else None
    if expected_sha256 and previous is not None and _hash(previous) != expected_sha256.lower():
        raise RuntimeError("Zotero 已安装其他版本，已保留现有插件。")
    version = _inspect(new) if new is not None else old_version
    info = {"action": "install" if new is not None else "uninstall", "changed": new != previous,
            "profile": str(target.parent.parent), "target": str(target), "version": version,
            "sha256": _hash(new), "previous_sha256": _hash(previous), "backup": None}
    if not info["changed"]:
        return info
    if previous is not None:
        folder = Path(backup_dir).resolve()
        if folder.is_relative_to(target.parent):
            raise RuntimeError("请将插件备份目录设在 Zotero 扩展目录之外。")
        folder.mkdir(parents=True, exist_ok=True)
        backup = folder / ("zotero-" + _hash(previous) + ".xpi")
        _reject_link(backup)
        if not backup.exists():
            with backup.open("xb") as f:
                f.write(previous)
                f.flush()
                os.fsync(f.fileno())
        if backup.read_bytes() != previous:
            raise RuntimeError("Zotero 插件备份校验失败，已保留原文件。")
        info["backup"] = str(backup)
    _write(target, new, previous)
    return info


def install(profile: Path, xpi: Path, backup_dir: Path) -> dict:
    return _apply(profile, backup_dir, Path(xpi).read_bytes())


def uninstall(profile: Path, backup_dir: Path, *, expected_sha256: str | None = None) -> dict:
    return _apply(profile, backup_dir, None, expected_sha256)


def rollback(info: dict) -> None:
    """Undo one change, provided nothing else modified the installed XPI."""
    if not info["changed"]:
        return
    target = _target(info["profile"])
    if target != Path(info["target"]):
        raise RuntimeError("Zotero 插件回滚目标不匹配。")
    current = target.read_bytes() if target.exists() else None
    if _hash(current) == info["previous_sha256"]:
        return
    if _hash(current) != info["sha256"]:
        raise RuntimeError("Zotero 插件在操作后已更改，未执行回滚。")
    if current is not None:
        _inspect(current)
    previous = Path(info["backup"]).read_bytes() if info["backup"] else None
    if _hash(previous) != info["previous_sha256"]:
        raise RuntimeError("无法验证 Zotero 插件备份，未执行回滚。")
    if previous is not None:
        _inspect(previous)
    _write(target, previous, current)
