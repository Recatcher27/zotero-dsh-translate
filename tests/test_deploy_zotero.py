"""Only disposable profiles are used by these installer tests."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import deploy_zotero as deploy


class ZoteroDeployTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="中 文 Zotero ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ini = self.root / "Zotero" / "Zotero" / "profiles.ini"
        self.profile = self.ini.parent / "Profiles" / "测试 日期.default"
        self.profile.mkdir(parents=True)
        self.target = self.profile / "extensions" / deploy.XPI_NAME
        self.backups = self.root / "备份"
        self.prefs = self.profile / "prefs.js"
        self.prefs.write_bytes(b"do not edit prefs")
        self.entry = "[Profile0]\nName=收集\nIsRelative=1\nPath=Profiles/测试 日期.default\n"
        self.ini.write_text(self.entry, encoding="utf-8-sig")
        env = patch.dict(os.environ, {"APPDATA": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def xpi(self, version="1.3.1", addon=deploy.ADDON_ID):
        xpi = self.root / (version + ".xpi")
        with zipfile.ZipFile(xpi, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({
                "manifest_version": 2, "version": version,
                "applications": {"zotero": {"id": addon}},
            }))
            z.writestr("bootstrap.js", "function startup() {}")
        return xpi

    def test_single_default_registry_utf8_and_explicit_paths(self):
        self.assertEqual(deploy.profiles(), [self.profile])
        self.assertEqual(deploy.resolve_profile(), self.profile)
        self.assertEqual(deploy.resolve_profile("收集", self.ini), self.profile)
        self.assertEqual(deploy.resolve_profile(self.profile), self.profile)
        with self.assertRaises(RuntimeError):
            deploy.resolve_profile(self.root)
        self.ini.unlink()
        self.assertEqual(deploy.profiles(), [])
        with self.assertRaises(RuntimeError):
            deploy.resolve_profile()
        self.assertEqual(deploy.resolve_profile(self.profile), self.profile)
        with self.assertRaises(RuntimeError):
            deploy.resolve_profile(self.root)

    def test_multiple_registered_and_install_default(self):
        other = self.root / "外部 1%配置"
        other.mkdir()
        cfg = self.entry + f"\n[Profile1]\nName=外部\nIsRelative=0\nPath={other}\n"
        self.ini.write_text(cfg, encoding="utf-8")
        self.assertEqual(deploy.profiles(self.ini), [self.profile, other])
        self.assertEqual(deploy.resolve_profile("外部", self.ini), other)
        with self.assertRaisesRegex(RuntimeError, "多个"):
            deploy.resolve_profile()
        self.ini.write_text(cfg + "Default=1\n", encoding="utf-8")
        self.assertEqual(deploy.resolve_profile(), other)
        cfg += "\n[Install123]\nDefault=Profiles\\测试 日期.default\n"
        self.ini.write_text(cfg, encoding="utf-8")
        self.assertEqual(deploy.resolve_profile(), self.profile)
        self.ini.write_text(cfg + f"[Install234]\nDefault={other}\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "多个"):
            deploy.resolve_profile()

    def test_relative_path_must_not_escape(self):
        self.ini.write_text("[Profile1]\nPath=../..\nIsRelative=1\nDefault=1\n", encoding="utf-8")
        self.assertEqual(deploy.profiles(), [])
        with self.assertRaises(RuntimeError):
            deploy.resolve_profile()

    def test_new_install_is_reversible_without_touching_other_data(self):
        source = self.xpi()
        self.target.parent.mkdir()
        untouched = [self.profile / "extensions.json", self.profile / "paper-dsh-queue.json",
                     self.target.with_name("other.xpi"), self.root / "zotero.sqlite"]
        for p in untouched:
            p.write_bytes(b"existing data")
        info = deploy.install(self.profile, source, self.backups)
        self.assertEqual(info["target"], str(self.target))
        self.assertTrue(info["changed"])
        self.assertEqual(info["version"], "1.3.1")
        self.assertEqual(info["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertIsNone(info["backup"])
        self.assertEqual(source.read_bytes(), self.target.read_bytes())
        self.assertFalse(deploy.install(self.profile, source, self.backups)["changed"])
        deploy.rollback(json.loads(json.dumps(info)))
        deploy.rollback(info)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.prefs.read_bytes(), b"do not edit prefs")
        for p in untouched:
            self.assertEqual(p.read_bytes(), b"existing data")

    def test_upgrade_backup_uninstall_and_rollback(self):
        first, second = self.xpi("1.0.0"), self.xpi("1.3.1")
        deploy.install(self.profile, first, self.backups)
        upgraded = deploy.install(self.profile, second, self.backups)
        self.assertEqual(Path(upgraded["backup"]).read_bytes(), first.read_bytes())
        self.assertEqual(self.target.read_bytes(), second.read_bytes())
        with self.assertRaises(RuntimeError):
            deploy.uninstall(self.profile, self.backups, expected_sha256=upgraded["previous_sha256"])
        info = deploy.uninstall(self.profile, self.backups, expected_sha256=upgraded["sha256"].upper())
        self.assertFalse(self.target.exists())
        self.assertFalse(deploy.uninstall(self.profile, self.backups)["changed"])
        deploy.rollback(info)
        self.assertEqual(self.target.read_bytes(), second.read_bytes())
        deploy.rollback(upgraded)
        self.assertEqual(self.target.read_bytes(), first.read_bytes())

    def test_invalid_or_foreign_xpi_never_replaced_or_removed(self):
        own, foreign = self.xpi(), self.xpi("0", "other")
        with self.assertRaises(RuntimeError):
            deploy.install(self.profile, foreign, self.backups)
        self.assertFalse(self.target.exists())
        self.target.parent.mkdir()
        for content in [foreign.read_bytes(), b"unrelated data"]:
            self.target.write_bytes(content)
            with self.assertRaises(RuntimeError):
                deploy.install(self.profile, own, self.backups)
            with self.assertRaises(RuntimeError):
                deploy.uninstall(self.profile, self.backups)
            self.assertEqual(self.target.read_bytes(), content)

    def test_failed_write_and_stale_rollback_keep_current_file(self):
        a, b, c = self.xpi("1"), self.xpi("2"), self.xpi("3")
        deploy.install(self.profile, a, self.backups)
        with patch.object(deploy.os, "replace", side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                deploy.install(self.profile, b, self.backups)
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        self.assertEqual(self.target.read_bytes(), a.read_bytes())
        upgrade = deploy.install(self.profile, b, self.backups)
        self.target.write_bytes(c.read_bytes())
        with self.assertRaises(RuntimeError):
            deploy.rollback(upgrade)
        self.assertEqual(self.target.read_bytes(), c.read_bytes())
        self.target.write_bytes(b.read_bytes())
        Path(upgrade["backup"]).write_bytes(b"bad")
        with self.assertRaises(RuntimeError):
            deploy.rollback(upgrade)
        self.assertEqual(self.target.read_bytes(), b.read_bytes())
