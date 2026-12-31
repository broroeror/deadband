"""T3ProBridge: the device tab appears only for a pad that said what it is."""
import os
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication

import t3pro_gui
from vendors.gamesir.models.t3pro import protocol as p


class FakeTarantula(p.Tarantula):
    """A confirmed pad with factory-like answers, below the request() framing.
    With remember=True it keeps what it is sent and answers with it, like the
    real pad; without, it ignores every write."""

    def __init__(self, remember=False):
        self.sent, self._confirmed, self.remember, self.store = [], True, remember, {}
        self.path = '/dev/hidraw7'

    def close(self):
        pass

    def request(self, grp, op, payload=b'', match=b'', retries=2, min_len=0):
        name = p.COMMANDS[(grp, op)]
        self.sent.append(name)
        if (grp, op) in p.WRITES:
            if self.remember:
                where = (('map', payload[6]) if name == 'set_key_mapping' else
                         {'set_motion_curve': 'curve', 'set_motion_mapping': 'motion',
                          'set_dpad_param': 'dpad'}.get(name))
                if where is not None:
                    self.store[where] = bytes(payload)
            return None
        stored = (('map', payload[1]) if name == 'get_key_mapping' else
                  {'get_motion_curve': 'curve', 'get_motion_mapping': 'motion',
                   'get_dpad_param': 'dpad'}.get(name))
        if stored in self.store:
            return self.store[stored]
        if name == 'get_device_info':
            return bytes([0x7E, 2, 6, 1, 2, 3, 4, 5, 6, 80, 0])
        if name == 'get_key_mapping':
            return p.Tarantula.mapping_body(payload[1], p.MAP_JOYSTICK, (payload[1],))
        if name == 'get_light_color':
            return bytes(payload) + bytes([85, 100, 50] * 4)
        return bytes(payload) + bytes(24)


def steps(*events):
    return [('+'.join(s['names']), s['hold'], s['delay'])
            for s in t3pro_gui.steps_from_events([(ms, frozenset(b.split())) for ms, b in events])]


class RecordedStepsTests(unittest.TestCase):
    def test_presses_keep_their_order_and_timing(self):
        self.assertEqual(steps((0, 'LEFT'), (129, ''), (289, 'DOWN'), (410, ''), (937, 'A'), (1104, '')),
                         [('LEFT', 129, 160), ('DOWN', 121, 527), ('A', 167, 0)])

    def test_two_buttons_pressed_together_are_one_step(self):
        # as recorded on a real pad: X 12 ms before Y, LT 59 ms before A
        self.assertEqual(steps((0, 'X'), (12, 'X Y'), (570, ''), (5707, 'LT'), (5766, 'A LT'), (6103, '')),
                         [('X+Y', 570, 5137), ('A+LT', 396, 0)])
        self.assertEqual(steps((0, 'X'), (10, 'X Y'), (200, 'Y'), (215, '')), [('X+Y', 215, 0)])
        self.assertEqual(steps((0, 'X'), (10, 'X Y'), (18, 'A X Y'), (200, 'A'), (210, '')), [('A+X+Y', 210, 0)])

    def test_a_roll_and_a_held_button_keep_their_steps(self):
        self.assertEqual([s[0] for s in steps((0, 'DOWN'), (50, 'DOWN RIGHT'), (90, 'RIGHT'), (140, 'X'), (200, ''))],
                         ['DOWN', 'DOWN+RIGHT', 'RIGHT', 'X'])
        self.assertEqual([s[0] for s in steps((0, 'LB'), (500, 'A LB'), (600, 'LB'), (1000, ''))],
                         ['LB', 'A+LB', 'LB'])

    def test_nothing_pressed_and_too_many_presses(self):
        self.assertEqual(steps(), [])
        many = [e for i in range(20) for e in ((i * 100, 'A'), (i * 100 + 50, ''))]
        self.assertEqual(len(steps(*many)), p.MACRO_MAX_STEPS)


class T3ProBridgeTests(unittest.TestCase):
    def saved(self, call, pad):
        self.pad = pad
        self.nodes = [('/dev/hidraw0', 1)]
        self.poll()
        self.messages.clear()
        call()
        self.poll()
        return self.messages[-1]

    def test_a_write_the_pad_ignores_is_reported(self):
        calls = {'remap': lambda: self.bridge.setRemap('L4', 'kb', ['A', 'LCTRL'], True, 12),
                 'motion': lambda: self.bridge.setMotion({'output': 4, 'activation': 2, 'sens_x': 70}),
                 'layout': lambda: self.bridge.setLayout(2)}
        for name, call in calls.items():
            with self.subTest(name, pad='ignores writes'):
                text, error = self.saved(call, FakeTarantula())
                self.assertTrue(error, text)
            with self.subTest(name, pad='keeps writes'):
                text, error = self.saved(call, FakeTarantula(remember=True))
                self.assertFalse(error, text)

    def test_an_unexpected_error_does_not_stop_the_worker(self):
        self.nodes = [('/dev/hidraw0', 1)]
        self.poll()
        self.bridge._submit(lambda t: [][0])            # IndexError, as from a bad reply
        self.poll()
        self.assertTrue(self.messages[-1][1])
        self.bridge.setLayout(1)                        # the worker still answers
        self.poll()
        self.assertFalse(self.bridge.busy)

    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.nodes, self.answer, self.pad = [], None, FakeTarantula()
        for target, attr, new in (
                (t3pro_gui.T3ProBridge, '_current_nodes', lambda _s: tuple(self.nodes)),
                (p, 'open_pad', self.open_pad)):
            patcher = mock.patch.object(target, attr, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.opened = 0
        self.bridge = t3pro_gui.T3ProBridge()
        self.bridge._timer.stop()
        self.messages = []
        self.bridge.message.connect(lambda text, err: self.messages.append((text, err)))

    def open_pad(self, only=None, **_kw):
        self.opened += 1
        self.asked_for = only
        if self.answer is not None:
            raise self.answer
        if only is not None:
            self.pad.path = only
        return self.pad

    def test_two_dongles_are_listed_and_either_can_be_shown(self):
        self.nodes = [('/dev/hidraw7', 1), ('/dev/hidraw9', 1)]
        self.poll()
        self.assertTrue(self.bridge.present)
        self.assertEqual(self.bridge.deviceCount, 2)
        self.assertEqual(self.bridge.deviceIndex, 0)       # the first that answered
        self.bridge.selectDevice(0)                        # the one shown: no reset
        self.assertTrue(self.bridge.present)
        self.assertIsNone(self.asked_for)
        self.bridge.selectDevice(1)
        end = time.time() + 5
        while (self.bridge.busy or not self.bridge.present) and time.time() < end:
            self.app.processEvents()
        self.assertEqual(self.asked_for, '/dev/hidraw9')
        self.assertEqual(self.bridge.deviceIndex, 1)
        self.bridge.selectDevice(5)                        # out of range: ignored
        self.assertEqual(self.bridge.deviceIndex, 1)
        self.nodes = [('/dev/hidraw7', 1)]                 # the chosen dongle is unplugged
        self.poll()
        self.assertIsNone(self.bridge._chosen)
        self.assertEqual(self.asked_for, None)

    def poll(self):
        self.bridge._poll()
        end = time.time() + 5
        while self.bridge.busy and time.time() < end:
            self.app.processEvents()
        self.assertFalse(self.bridge.busy)

    def test_a_confirmed_pad_appears_and_leaves_with_its_dongle(self):
        self.poll()
        self.assertFalse(self.bridge.present)
        self.nodes = [('/dev/hidraw0', 1)]
        self.poll()
        self.assertTrue(self.bridge.present)
        self.assertEqual(self.bridge.battery, 80)
        self.nodes = []
        self.poll()
        self.assertFalse(self.bridge.present)

    def test_a_super_nova_is_asked_once_and_never_shown(self):
        self.nodes, self.answer = [('/dev/hidraw0', 1)], p.NotATarantulaPro('type 3')
        for _ in range(3):
            self.poll()
        self.assertFalse(self.bridge.present)
        self.assertEqual(self.opened, 1)
        self.nodes, self.answer = [('/dev/hidraw0', 2)], None       # replugged with ours
        self.poll()
        self.assertTrue(self.bridge.present)

    def test_a_late_answer_does_not_count_against_a_new_dongle(self):
        self.nodes = [('/dev/hidraw0', 1)]
        self.answer = p.NotATarantulaPro('type 3')
        self.bridge._poll()
        self.bridge._nodes = (('/dev/hidraw0', 2),)         # swapped before the answer came
        self.nodes = [('/dev/hidraw0', 2)]
        end = time.time() + 5
        while self.bridge.busy and time.time() < end:
            self.app.processEvents()
        self.answer = None
        self.poll()
        self.assertTrue(self.bridge.present)

    def test_a_sleeping_pad_is_asked_again_without_error_messages(self):
        self.nodes, self.answer = [('/dev/hidraw0', 1)], p.NoReply('asleep')
        self.poll()
        self.poll()
        self.assertEqual((self.opened, self.bridge.present, self.messages), (2, False, []))
        self.answer = None
        self.poll()
        self.assertTrue(self.bridge.present)

    def test_a_pad_swapped_behind_the_dongle_hides_the_tab(self):
        self.nodes = [('/dev/hidraw0', 1)]
        self.poll()
        self.answer = p.NotATarantulaPro('type 3')
        self.bridge.setLayout(2)
        self.poll()
        self.assertFalse(self.bridge.present)
        self.assertEqual(self.pad.sent.count('set_dpad_param'), 0)
        self.assertTrue(self.messages[0][1])

    def test_removing_a_remap_maps_the_button_to_itself(self):
        self.nodes = [('/dev/hidraw0', 1)]
        self.poll()
        with mock.patch.object(self.pad, 'set_key_mapping') as write:
            self.bridge.resetRemap('C1')
            self.poll()
        self.assertEqual(write.call_args.args, ('C1', ['C1']))


if __name__ == '__main__':
    unittest.main()


class UnsavedEditsTests(unittest.TestCase):
    """A change saved from another tab must not wipe what is being edited."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtQml import QQmlApplicationEngine
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'qml'))

    def page(self, name):
        from PySide6.QtQml import QQmlComponent
        bridge = t3pro_gui.T3ProBridge()
        bridge._timer.stop()
        bridge._macros = {k: {'steps': [], 'hold': False, 'loop': False, 'loopTime': 0, 'active': False}
                          for k in p.MACRO_KEYS}
        bridge._remaps = {k: {'kind': 'pad', 'names': [k], 'toggle': False, 'turbo': 0, 'vacant': False}
                          for k in p.APP_KEYS}
        self.engine.rootContext().setContextProperty('t3', bridge)
        self.comp = QQmlComponent(self.engine)
        self.comp.setData(f'import QtQuick; import App 1.0; {name} {{ width: 900; height: 700 }}'.encode(), QUrl())
        item = self.comp.create()
        self.assertIsNotNone(item, self.comp.errorString())
        self.bridge, self.item = bridge, item              # keep both alive for the test
        self.addCleanup(item.deleteLater)
        return bridge, item

    def test_macro_steps_survive_a_state_change(self):
        bridge, page = self.page('T3MacrosPage')
        page.setProperty('steps', [{'kind': 'pad', 'names': ['A'], 'hold': 60, 'delay': 40}])
        bridge.stateChanged.emit()                     # e.g. a light saved meanwhile
        self.assertEqual(len(page.property('steps')), 1)
        self.assertTrue(page.property('dirty'))

    def test_a_rebind_being_edited_survives_a_state_change(self):
        bridge, page = self.page('T3RemapPage')
        page.setProperty('turbo', 12)
        bridge.stateChanged.emit()
        self.assertEqual(page.property('turbo'), 12)
        bridge._remaps['L4'] = dict(bridge._remaps['L4'], turbo=20)
        page.setProperty('dirty', False)               # after Save, the pad's answer shows
        bridge.stateChanged.emit()
        self.assertEqual(page.property('turbo'), 20)
