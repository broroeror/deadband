"""The close-to-tray setting must survive a restart (it used to read back as off)."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

RUN = '''
import sys
sys.path.insert(0, {root!r})
from PySide6.QtCore import QSettings
import background, settings_migration
s = QSettings({path!r}, QSettings.IniFormat)
{body}
'''


def run(path, body):
    code = RUN.format(root=ROOT, path=path, body=body)
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                         env=dict(os.environ, QT_QPA_PLATFORM='offscreen'))
    if out.returncode:
        raise AssertionError(out.stderr)
    return out.stdout.strip()


class TraySettingKey(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'Deadband.conf')

    def tearDown(self):
        self.tmp.cleanup()

    def test_survives_a_restart(self):
        run(self.path, "s.setValue('language', 'en'); s.setValue(background.CLOSE_TO_TRAY_KEY, True); s.sync()")
        self.assertEqual(run(self.path, "print(s.value(background.CLOSE_TO_TRAY_KEY, False, bool))"), 'True')

    def test_old_general_key_is_moved(self):
        with open(self.path, 'w') as f:      # what 0.8-0.9.1 left behind, twice over
            f.write('[General]\nlanguage=en\n\n[%General]\ncloseToTray=true\n\n'
                    '[appearance]\ndensity=compact\n\n[%General]\ncloseToTray=true\n\n'
                    '[settings]\nschemaVersion=1\n')
        run(self.path, "settings_migration.migrate_settings(s, legacy=QSettings())")
        self.assertEqual(run(self.path, "print(s.value(background.CLOSE_TO_TRAY_KEY, False, bool))"), 'True')
        text = open(self.path).read()
        self.assertNotIn('%General', text)
        self.assertIn('language=en', text)

    def test_no_setting_lives_in_a_general_group(self):
        pat = re.compile(r'''['"](general|General)/''')
        for dirpath, _, files in os.walk(ROOT):
            if any(part in dirpath for part in ('/tests', '/.git', '/tools', 'squashfs', '/dist', '/build')):
                continue
            for name in files:
                if name.endswith(('.py', '.qml')):
                    with open(os.path.join(dirpath, name), encoding='utf-8', errors='replace') as f:
                        for i, line in enumerate(f, 1):
                            if pat.search(line) and 'MOVED_KEYS' not in line and not line.lstrip().startswith('#'):
                                self.fail(f'{name}:{i} uses a "general/" settings key: {line.strip()}')


if __name__ == '__main__':
    unittest.main()
