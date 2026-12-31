"""Ultimate2Bridge and the 8BitDo Ultimate 2 pages."""
import os
import struct
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication

import u2_gui
from vendors.eightbitdo.ultimate2 import config as c
from vendors.eightbitdo.ultimate2 import protocol as p


def erased_record():
    raw = bytearray(b'\xff' * p.RECORD_SIZE)
    struct.pack_into('<HH', raw, 16, c.MODE_XINPUT, c.DEFAULT_SLOT)
    return bytes(raw)


class FakeUltimate2:
    """Below the transport: keeps the record like the pad, or ignores writes."""

    def __init__(self, record=None, keep=True):
        self.record, self.keep, self.theme = record or erased_record(), keep, 2
        self.info = {'firmware': '1.02', 'receiver_firmware': '1.01', 'battery': 80, 'device': p.DEVICE_RECEIVER}
        self.writes = 0
        self.path = '/dev/hidraw4'

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def read_record(self):
        return self.record

    def write_record(self, new, old):
        self.writes += 1
        if self.keep:
            self.record = bytes(new)
        return self.record

    def get_theme(self):
        return self.theme

    def set_theme(self, t):
        self.themes_sent = getattr(self, 'themes_sent', 0) + 1
        if self.keep:
            self.theme = t


class BridgeTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.pad = FakeUltimate2()
        self.nodes = [('/dev/hidraw4', 1)]
        tmp = tempfile.mkdtemp()
        self.asked_for = 'unset'
        for target, new in {'vendors.eightbitdo.ultimate2.protocol.open_pad': self.open_pad,
                            'u2_gui.Ultimate2Bridge._current_nodes': lambda *a: tuple(self.nodes),
                            'u2_gui.backup_dir': lambda: tmp}.items():
            pt = mock.patch(target, new)
            pt.start()
            self.addCleanup(pt.stop)
        self.bridge = u2_gui.Ultimate2Bridge()
        self.bridge._timer.stop()
        self.messages = []
        self.bridge.message.connect(lambda t, e: self.messages.append((t, e)))

    def open_pad(self, only=None, **kw):
        self.asked_for = only
        if only is not None:
            self.pad.path = only
        return self.pad

    def poll(self, call=None):
        (call or self.bridge._poll)()
        end = time.time() + 3
        while time.time() < end:
            self.app.processEvents()
            if not self.bridge.busy:
                break
            time.sleep(0.005)
        self.app.processEvents()


class BridgeTests(BridgeTestCase):
    def test_two_receivers_are_listed_and_either_can_be_shown(self):
        self.nodes = [('/dev/hidraw4', 1), ('/dev/hidraw8', 1)]
        self.poll()
        self.assertTrue(self.bridge.present)
        self.assertEqual((self.bridge.deviceCount, self.bridge.deviceIndex), (2, 0))
        self.bridge.selectDevice(0)                        # the one shown: no reset
        self.assertTrue(self.bridge.present)
        self.assertIsNone(self.asked_for)
        self.bridge.selectDevice(1)
        end = time.time() + 3
        while (self.bridge.busy or not self.bridge.present) and time.time() < end:
            self.app.processEvents()
        self.assertEqual(self.asked_for, '/dev/hidraw8')
        self.assertEqual(self.bridge.deviceIndex, 1)
        self.nodes = [('/dev/hidraw4', 1)]
        self.poll()
        self.assertIsNone(self.bridge._chosen)

    def test_new_colours_of_the_active_profile_are_shown_at_once(self):
        self.poll()
        self.poll(lambda: self.bridge.createProfile(0, 'Lights'))
        self.poll(lambda: self.bridge.activateProfile(0))
        sent = self.pad.themes_sent
        self.poll(lambda: self.bridge.saveSlot({'sticks': self.bridge.slotData['sticks']}))
        self.assertEqual(self.pad.themes_sent, sent)              # no lights: theme left alone
        lights = self.bridge.slotData['lights']
        lights['hotwheel']['color'] = '#777d27'
        self.poll(lambda: self.bridge.saveSlot({'lights': lights}))
        self.assertEqual(self.pad.themes_sent, sent + 1)          # re-applied, same theme
        self.assertEqual(self.pad.theme, 2)

    def test_the_pad_appears_with_a_first_backup(self):
        self.poll()
        self.assertTrue(self.bridge.present)
        self.assertEqual(self.bridge.battery, 80)
        self.assertFalse(self.bridge.hasProfiles)
        self.assertEqual(len(self.bridge.backups), 1)
        self.assertIn('backup', self.messages[-1][0])

    def test_a_profile_is_created_used_and_saved(self):
        self.poll()
        self.poll(lambda: self.bridge.createProfile(0, 'Shooter'))
        self.poll(lambda: self.bridge.activateProfile(0))
        self.assertEqual(self.bridge.curSlot, 0)
        self.assertEqual(self.bridge.profiles[0]['name'], 'Shooter')
        self.poll(lambda: self.bridge.saveSlot({'mapping': {'PR': 'B+A'}, 'gyro': {'output': 1, 'key': 'LT'}}))
        self.assertFalse(any(e for _, e in self.messages), self.messages)
        self.assertEqual(self.bridge.slotData['mapping']['PR'], 'A+B')
        self.assertEqual(c.Record(self.pad.record).slot(0)['gyro']['output'], 1)

    def test_a_save_the_pad_ignores_is_reported(self):
        self.poll()
        self.poll(lambda: self.bridge.createProfile(0, ''))
        self.pad.keep = False
        self.messages.clear()
        self.poll(lambda: self.bridge.saveSlot({'sticks': {'left_start': 40}}))
        self.assertTrue(self.messages and self.messages[-1][1], self.messages)

    def test_bad_values_never_reach_the_pad(self):
        self.poll()
        self.poll(lambda: self.bridge.createProfile(0, ''))
        writes = self.pad.writes
        self.bridge.saveSlot({'mapping': {'PR': 'A+Home'}})
        self.assertEqual(self.pad.writes, writes)
        self.assertTrue(self.messages[-1][1])

    def test_an_unexpected_error_does_not_stop_the_worker(self):
        self.poll()
        self.poll(lambda: self.bridge._submit(lambda u: [][0]))
        self.assertTrue(self.messages[-1][1])
        self.poll(lambda: self.bridge.setTheme(5))
        self.assertEqual(self.bridge.theme, 5)
        self.assertFalse(self.bridge.busy)

    def test_a_backup_is_restored(self):
        self.poll()
        first = self.bridge.backups[0]
        self.poll(lambda: self.bridge.createProfile(0, ''))
        self.poll(lambda: self.bridge.restoreBackup(first))
        self.assertEqual(self.pad.record, erased_record())


class PageTests(BridgeTestCase):
    def setUp(self):
        super().setUp()
        from PySide6.QtQml import QQmlApplicationEngine
        self.warnings = []
        qInstallMessageHandler(lambda mode, ctx, msg: self.warnings.append(msg))
        self.addCleanup(qInstallMessageHandler, None)
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'qml'))
        self.engine.rootContext().setContextProperty('u2', self.bridge)
        self.kept = []
        self.poll()

    def page(self, name):
        from PySide6.QtQml import QQmlComponent
        comp = QQmlComponent(self.engine)
        comp.setData(f'import QtQuick; import App 1.0; {name} {{ width: 1000; height: 800 }}'.encode(), QUrl())
        item = comp.create()
        self.assertIsNotNone(item, comp.errorString())
        self.kept.append((comp, item))          # keep both alive for the test
        self.app.processEvents()
        return item

    def test_every_page_loads_with_and_without_a_profile(self):
        pages = ['U2ProfilesPage', 'U2RemapPage', 'U2SticksPage', 'U2MotionPage', 'U2VibrationPage',
                 'U2LightsPage', 'U2DevicePage']
        for with_profile in (False, True):
            if with_profile:
                self.poll(lambda: self.bridge.createProfile(0, 'x'))
            for name in pages:
                with self.subTest(name, profile=with_profile):
                    self.warnings.clear()
                    self.page(name)
                    bad = [w for w in self.warnings if 'qml' in w.lower() or 'Error' in w]
                    self.assertFalse(bad, bad)

    def test_unsaved_edits_survive_a_state_change(self):
        self.poll(lambda: self.bridge.createProfile(0, 'x'))
        page = self.page('U2SticksPage')
        page.set('sticks', 'left_start', 50)
        self.bridge.stateChanged.emit()
        self.assertEqual(page.property('s').toVariant()['sticks']['left_start'] if hasattr(page.property('s'), 'toVariant')
                         else page.property('s')['sticks']['left_start'], 50)
        self.assertTrue(page.property('dirty'))
        page.save()
        self.poll(lambda: None)
        self.assertEqual(c.Record(self.pad.record).slot(0)['sticks']['left_start'], 50)
        self.assertFalse(page.property('dirty'))


if __name__ == '__main__':
    unittest.main()
