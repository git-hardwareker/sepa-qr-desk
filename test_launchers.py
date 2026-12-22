"""Exercise launcher paths and arguments without launching the GUI."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent
MENU = runpy.run_path(str(ROOT / 'Sepa-QR-Desk_Install-Menu_Linux.py'))


@unittest.skipIf(sys.platform == 'win32', 'POSIX launcher integration')
class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.folder = base / 'App space % $ quote\' " `'
        self.folder.mkdir()
        for name in ('Sepa-QR-Desk_Start_Linux.sh', 'Sepa-QR-Desk_Start_macOS.command',
                     'Sepa-QR-Desk.desktop'):
            shutil.copyfile(ROOT / name, self.folder / name)
        (self.folder / 'sepa_qr.py').write_text('# Test stand-in\n')
        fake = self.folder / '.venv' / 'bin' / 'python'
        fake.parent.mkdir(parents=True)
        fake.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path(os.environ['SEPA_QR_CAPTURE']).write_text(json.dumps({'args':sys.argv[1:], 'cwd':os.getcwd()}))
raise SystemExit(int(os.environ.get('SEPA_QR_TEST_STATUS', '0')))
''')
        fake.chmod(0o755)
        self.capture = base / 'capture.json'
        self.env = os.environ | {'SEPA_QR_CAPTURE': str(self.capture)}

    def tearDown(self):
        self.tmp.cleanup()

    def test_shell_launchers_use_venv_folder_and_preserve_arguments(self):
        for name in ('Sepa-QR-Desk_Start_Linux.sh', 'Sepa-QR-Desk_Start_macOS.command'):
            with self.subTest(name=name):
                result = subprocess.run(['/bin/sh', str(self.folder / name), '--db', 'account name.sqlite3'],
                                        cwd=self.tmp.name, env=self.env, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(self.capture.read_text())
                self.assertEqual(data['args'], ['sepa_qr.py', '--db', 'account name.sqlite3'])
                self.assertEqual(data['cwd'], str(self.folder))

    def test_failed_program_returns_nonzero_without_hanging(self):
        for name in ('Sepa-QR-Desk_Start_Linux.sh', 'Sepa-QR-Desk_Start_macOS.command'):
            result = subprocess.run(['/bin/sh', str(self.folder / name)], cwd=self.tmp.name,
                                    env=self.env | {'SEPA_QR_TEST_STATUS': '7'},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 7)

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('gio') and
                         shutil.which('desktop-file-validate'), 'Linux desktop integration tools required')
    def test_installed_menu_launches_with_special_characters_in_paths(self):
        data_home = Path(self.tmp.name) / 'data % $ "'
        bin_home = Path(self.tmp.name) / 'bin % $ "'
        desktop = MENU['install_menu'](self.folder, data_home, bin_home)
        subprocess.run(['desktop-file-validate', str(desktop)], check=True, capture_output=True)
        result = subprocess.run(['gio', 'launch', str(desktop)], env=self.env,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 3
        while not self.capture.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(self.capture.exists(), result.stderr)
        data = json.loads(self.capture.read_text())
        self.assertEqual(data['args'], ['sepa_qr.py'])
        self.assertEqual(data['cwd'], str(self.folder))


if __name__ == '__main__':
    unittest.main()
