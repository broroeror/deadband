"""MouseHub: which connected mouse the mouse pages show."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QObject, Signal, QSettings
from mouse_hub import MouseHub


class FakeMouse(QObject):
    presenceChanged = Signal()

    def __init__(self, kind, name):
        super().__init__()
        self.kind, self.modelName, self.present = kind, name, False
        self.busy, self.activeProfile, self.switched = False, 1, []

    def plug(self, on):
        self.present = on
        self.presenceChanged.emit()

    def makeActive(self, sector):
        self.switched.append(sector)


class HubTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = QSettings(os.path.join(self.tmp.name, 's.ini'), QSettings.IniFormat)
        self.g, self.d = FakeMouse('logitech', 'G502 X'), FakeMouse('glorious', 'Model D Wireless')
        self.hub = MouseHub([self.g, self.d], settings=self.settings)
        self.changes = []
        self.hub.currentChanged.connect(lambda: self.changes.append(self.hub.currentKind))

    def test_follows_the_connected_mouse(self):
        self.assertEqual(self.hub.currentKind, 'logitech')
        self.d.plug(True)
        self.assertEqual(self.hub.currentKind, 'glorious')
        self.assertEqual(self.hub.mice, [{'kind': 'glorious', 'name': 'Model D Wireless'}])
        self.g.plug(True)                       # a second mouse doesn't steal the view
        self.assertEqual(self.hub.currentKind, 'glorious')
        self.assertEqual(len(self.hub.mice), 2)
        self.d.plug(False)
        self.assertEqual(self.hub.currentKind, 'logitech')

    def test_pick_is_remembered(self):
        self.g.plug(True); self.d.plug(True)
        self.hub.pick('logitech')
        self.assertEqual(self.hub.currentKind, 'logitech')
        hub2 = MouseHub([self.g, self.d], settings=self.settings)
        self.assertEqual(hub2.currentKind, 'logitech')
        self.g.plug(False)
        self.assertEqual(hub2.currentKind, 'glorious')   # picked one gone: use what's there
        self.g.plug(True)
        self.assertEqual(hub2.currentKind, 'logitech')   # and back when it returns

    def test_game_profiles_reach_the_current_mouse(self):
        self.d.plug(True)
        self.assertTrue(self.hub.present)
        self.hub.makeActive(3)
        self.assertEqual(self.d.switched, [3])
        self.assertEqual(self.g.switched, [])


if __name__ == '__main__':
    unittest.main()
