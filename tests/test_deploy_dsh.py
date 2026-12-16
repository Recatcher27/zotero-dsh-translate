"""Offline DSH installation tests. Never reads a real DSH desktop profile."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.deploy_dsh import default_profile, install_dsh, uninstall_dsh, stage_node


BASE = Path(__file__).resolve().parents[1]
NODE = Path(os.environ.get("PAPER_DSH_NODE_DIR") or BASE / "tmp" / "deploy-dsh" / "node")
PLUGIN = "dsh-paper-translate"
LOCK = """lockfileVersion: '9.0'

settings:
  excludeLinksFromLockfile: false

importers:

  .:
    dependencies:
      other-plugin:
        specifier: 1.3.0
        version: 1.3.0

packages:

  other-plugin@1.3.0: {}
"""


@unittest.skipUnless(os.name=="nt" and (NODE/"node.exe").is_file(), "Requires Windows DSH installation payload")
class DshInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name) / "测试 user's #2" / "app"
        stage_node(cls.root/"node")
        for rel in ["tools/dsh-profile.mjs","dsh/package.json","dsh/index.js","dsh/bridge.js","dsh/cordis.patch.yml"]:
            dst = cls.root/rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASE/rel,dst)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)/"临时 DSH"
        self.profile = self.home/"profiles"/"desktop"
        self.modules = self.profile/"node_modules"
        self.link = self.modules/PLUGIN
        self.manifest = self.profile/"package.json"
        self.profile.mkdir(parents=True)
        self.original = dict(name="dsh-profile-desktop",dsh={"profile":{"bundles":["other-plugin"]}},
                             dependencies={"other-plugin":"1.3.0"},private=True)
        self.manifest.write_bytes(json.dumps(self.original,indent=2).encode()+b"\n")

    def test_two_pnpm_locks_and_real_junction(self):
        internal = self.modules/".pnpm"/"lock.yaml"
        internal.parent.mkdir(parents=True)
        top = self.profile/"pnpm-lock.yaml"
        top.write_bytes(LOCK.encode())
        internal.write_bytes(LOCK.replace("\n","\r\n").encode("utf-8-sig"))
        before={p:p.read_bytes() for p in [top,internal,self.manifest]}
        with patch.dict(os.environ, DSH_HOME=str(self.home), NODE_OPTIONS="--this-option-should-not-be-inherited"):
            self.assertEqual(default_profile(),self.profile)
            preview=install_dsh(self.root,preview=True)
            self.assertEqual(len(preview["changed"]),3)
            self.assertFalse(self.link.exists())
            self.assertFalse((self.profile/".paper-translate-backups").exists())
            self.assertTrue(all(p.read_bytes()==v for p,v in before.items()))
            info=install_dsh(self.root)
            for p,v in before.items():
                self.assertEqual((Path(info["backup"])/p.relative_to(self.profile)).read_bytes(),v)
            self.assertTrue(self.link.is_junction() and self.link.samefile(self.root/"dsh"))
            self.assertTrue((self.link/"index.js").is_file())
            self.assertIn("specifier: 'link:",top.read_text(encoding="utf8"))
            self.assertIn("user''s #2",top.read_text(encoding="utf8"))
            self.assertEqual(install_dsh(self.root)["changed"],[])
            self.assertTrue(uninstall_dsh(self.root,preview=True)["linkChanged"])
            self.assertTrue(self.link.exists())
            self.assertTrue(uninstall_dsh(self.root)["linkChanged"])
            self.assertFalse(self.link.exists())
            self.assertTrue((self.root/"dsh"/"index.js").exists())
            self.assertTrue(all(p.read_bytes()==v for p,v in before.items()))
            self.assertFalse(uninstall_dsh(self.root)["linkChanged"])

    def test_zero_plugins_and_empty_importer(self):
        obj={"name":"dsh-profile-desktop","dsh":{"profile":{"bundles":[]}},"dependencies":{}}
        self.manifest.write_text(json.dumps(obj),encoding="utf8")
        path=self.profile/"pnpm-lock.yaml"
        initial=b"lockfileVersion: '9.0'\n\nimporters:\n\n  .: {}\n"
        path.write_bytes(initial)
        install_dsh(self.root,self.profile,preview=True)
        self.assertFalse(self.modules.exists())
        install_dsh(self.root,self.profile)
        self.assertEqual(json.loads(self.manifest.read_bytes())["dsh"]["profile"]["bundles"],[PLUGIN])
        uninstall_dsh(self.root,self.profile)
        self.assertEqual(path.read_bytes(),initial)
        self.assertEqual(json.loads(self.manifest.read_bytes()),obj)

    def test_reject_foreign_bundle_and_unknown_locks_without_changes(self):
        path=self.profile/"pnpm-lock.yaml"
        for contents in [LOCK.replace("9.0","6.0"),LOCK.replace("other-plugin",PLUGIN)]:
            path.write_bytes(contents.encode())
            before=self.manifest.read_bytes()
            with self.assertRaises(RuntimeError):
                install_dsh(self.root,self.profile)
            self.assertEqual(before,self.manifest.read_bytes())
            self.assertEqual(path.read_bytes(),contents.encode())
            self.assertFalse(self.modules.exists())
        path.unlink()
        self.original["dependencies"][PLUGIN]="link:../other"
        self.manifest.write_bytes(json.dumps(self.original).encode())
        for fn in [install_dsh,uninstall_dsh]:
            with self.assertRaises(RuntimeError):
                fn(self.root,self.profile)
        self.assertEqual(json.loads(self.manifest.read_bytes()),self.original)
        self.assertFalse(self.modules.exists())

    def test_preserve_excluded_locks_and_unrelated_edits(self):
        path=self.profile/"pnpm-lock.yaml"
        initial=LOCK.replace("excludeLinksFromLockfile: false","excludeLinksFromLockfile: true").encode()
        path.write_bytes(initial)
        install_dsh(self.root,self.profile)
        obj=json.loads(self.manifest.read_bytes())
        obj["unrelated"]="a user edit"
        self.manifest.write_bytes(json.dumps(obj).encode())
        uninstall_dsh(self.root,self.profile)
        self.assertEqual(json.loads(self.manifest.read_bytes()),dict(self.original,unrelated="a user edit"))
        self.assertEqual(path.read_bytes(),initial)

    def test_no_lock_and_foreign_directory(self):
        self.link.mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            install_dsh(self.root,self.profile)
        self.link.rmdir()
        info=install_dsh(self.root,self.profile)
        self.assertEqual(info["changed"],["package.json"])
        uninstall_dsh(self.root,self.profile)
        self.assertFalse((self.profile/"pnpm-lock.yaml").exists())
        with self.assertRaises(RuntimeError):
            install_dsh(self.root,self.home/"missing")
