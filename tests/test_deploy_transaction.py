"""Cross-component rollback tests with a small, synthetic Windows release."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import deploy as setup


@unittest.skipUnless(os.name == 'nt', 'Windows setup')
class InstallerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.home = root/'用户 空格'
        self.app = self.home/'.paper-translate-dsh/app'
        self.z = self.home/'profile'
        self.d = self.home/'desktop'
        self.xpi = self.z/'extensions'/setup.zotero.XPI_NAME
        self.release = root/'release'
        for path in (self.z, self.d, self.release/'dsh'):
            path.mkdir(parents=True)
        (self.z/'prefs.js').write_bytes(b'keep')
        (self.d/'package.json').write_bytes(b'{}')
        self.token = self.app.parent/'token.txt'
        self.enterContext(patch.dict(os.environ, {'USERPROFILE':str(self.home), 'APPDATA':str(self.home)}))
        self.enterContext(patch.object(setup, 'ROOT', self.release))
        self.enterContext(patch.object(setup, 'say'))
        self.validate = self.enterContext(patch.object(setup,'validate_release'))
        self.register = self.enterContext(patch.object(setup.dsh,'install_dsh'))
        self.remove = self.enterContext(patch.object(setup.dsh,'uninstall_dsh'))
        self.make('1.3.0')

    def make(self, version):
        path = self.release/'PaperTranslateDSH.xpi'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('manifest.json',json.dumps({'version':version,
                        'applications':{'zotero':{'id':setup.OWNER}}}))
        (self.release/'service.py').write_text(version)
        self.validate.return_value = {'version':version, 'xpi':hashlib.sha256(path.read_bytes()).hexdigest()}

    def apply(self, action='install'):
        setup.deploy(action, str(self.z), str(self.d), sandbox=self.home)

    def test_failed_dsh_after_zotero_does_not_leave_a_half_install(self):
        self.register.side_effect = [{}, RuntimeError('model profile conflict')]
        with self.assertRaisesRegex(RuntimeError, 'conflict'):
            self.apply()
        for path in (self.token, self.app, self.xpi):
            self.assertFalse(path.exists())
        self.assertEqual((self.z/'prefs.js').read_bytes(), b'keep')

    def test_failed_update_restores_both_components(self):
        self.apply()
        before = self.token.read_bytes(), self.xpi.read_bytes()
        self.make('1.3.1')
        self.register.side_effect = [{}, RuntimeError('failed to write lock')]
        with self.assertRaisesRegex(RuntimeError, 'lock'):
            self.apply()
        self.assertEqual(before, (self.token.read_bytes(), self.xpi.read_bytes()))
        self.assertEqual((self.app/'service.py').read_text(), '1.3.0')
        self.assertEqual(setup.previous_install(self.app)['version'], '1.3.0')

    def test_failed_uninstall_restores_xpi(self):
        self.apply()
        original = self.xpi.read_bytes()
        self.remove.side_effect = [{}, RuntimeError('busy')]
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            self.apply('uninstall')
        self.assertEqual(self.xpi.read_bytes(), original)
        self.assertTrue(self.app.is_dir())

    def test_unowned_folder_is_preserved(self):
        self.app.mkdir(parents=True)
        (self.app/'unrelated.txt').write_text('preserve')
        for action in ('install','uninstall'):
            with self.assertRaises(RuntimeError):
                self.apply(action)
        self.assertEqual((self.app/'unrelated.txt').read_text(), 'preserve')
        self.register.assert_not_called()
        self.remove.assert_not_called()
