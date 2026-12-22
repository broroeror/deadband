"""GloriousBridge (the Model D mouse pages' backend) against a simulated mouse."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication

from vendors.glorious import protocol
from vendors.glorious import macros as gm
from tests.test_glorious_protocol import FakeModelD
import glorious_bridge as gb

app = None


def setUpModule():
    # created here, not at import, so test discovery never makes the app type
    # for other test files (most need a QGuiApplication)
    global app
    app = QGuiApplication.instance() or QGuiApplication([])


def settle(bridge, timeout=5.0):
    """Run the event loop until the bridge's worker threads are done."""
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if not bridge._busy and not bridge._refreshing:
            app.processEvents()
            return
        time.sleep(0.005)
    raise AssertionError('bridge did not settle')


class Harness:
    def __init__(self, pid=0x2012, **fake):
        self.mouse = FakeModelD(**fake)
        self.pid = pid
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = QSettings(os.path.join(self.tmp.name, 's.ini'), QSettings.IniFormat)

    def opener(self, allow_writes=False):
        return self.mouse, protocol.Link(self.mouse, allow_writes=allow_writes, sleep=lambda s: None), self.pid

    def bridge(self):
        b = gb.GloriousBridge(settings=self.settings, opener=self.opener,
                              enumerate_fn=lambda: [{'path': b'x'}], autostart=False)
        b.refresh()
        settle(b)
        return b


class RecordTests(unittest.TestCase):
    def test_specs_round_trip_to_labels(self):
        for spec, label in [('mouse:1', 'Left Click'), ('mouse:4', 'Back'), ('dpi-cycle', 'DPI Cycle'),
                            ('scroll-up', 'Scroll Up'), ('key:a', 'A'), ('key:ctrl+c', 'Ctrl+C'),
                            ('disabled', 'Disabled'), ('profile-cycle', 'Profile Cycle')]:
            rec = gb.record_for_spec(spec)
            self.assertEqual(len(rec), 7, spec)
            self.assertEqual(gb.label_for_record(rec), label, spec)

    def test_unsupported_spec(self):
        with self.assertRaises(ValueError):
            gb.record_for_spec('macro:3')
        with self.assertRaises(ValueError):
            gb.record_for_spec('mouse:9')

    def test_speed(self):
        self.assertEqual(gb.speed_to_fw(3, 100), 1)
        self.assertEqual(gb.speed_to_fw(3, 0), 21)
        self.assertEqual(gb.speed_to_fw(8, 100), 10)


class BridgeTests(unittest.TestCase):
    def test_reads_the_mouse(self):
        h = Harness()
        b = h.bridge()
        self.assertTrue(b.present)
        self.assertEqual(b.permission, 'ok')
        self.assertEqual(b.activeProfile, 1)
        self.assertEqual(b.selectedProfile, 1)
        self.assertEqual(b.dpiStages, [400, 800, 1600, 3200])
        self.assertEqual(b.dpiDefault, 1)
        self.assertEqual(b.reportRate, 1000)
        self.assertEqual(b.sleepMinutes, 7)
        self.assertEqual(b.debounceMs, 10)
        self.assertEqual(b.bindings['20'], 'DPI Cycle')
        self.assertEqual(b.bindings['4'], 'Back')
        self.assertEqual(len(b.profiles), 3)
        self.assertFalse(b.wireless)
        self.assertEqual(b.modelName, 'Model D Wireless')

    def test_absent_and_no_mouse(self):
        h = Harness()
        b = gb.GloriousBridge(settings=h.settings, opener=lambda allow_writes=False: (_ for _ in ()).throw(LookupError('absent')),
                              enumerate_fn=lambda: [], autostart=False)
        b.refresh(); settle(b)
        self.assertFalse(b.present)
        self.assertEqual(b.profiles, [])
        h2 = Harness(pid=0x2023, no_mouse=True)
        b2 = h2.bridge()
        self.assertFalse(b2.present)

    def test_apply_buttons_and_sensor_read_back(self):
        h = Harness()
        b = h.bridge()
        b.stage('default', 5, 'key:a')
        b.stageReportRate(500)
        b.stageDebounce(4)
        b.stageSleep(0)
        b.stageLiftOff(1)
        self.assertEqual(b.pendingCount, 5)
        names = {i['name'] for i in b.pendingList}
        self.assertIn('Forward', names)
        b.apply(); settle(b)
        self.assertEqual(b.pendingCount, 0, b.applyStatus)
        self.assertTrue(b.applyStatus.startswith('✓'), b.applyStatus)
        self.assertEqual(b.bindings['5'], 'A')
        self.assertEqual(b.reportRate, 500)
        self.assertEqual(b.debounceMs, 4)
        self.assertEqual(b.sleepMinutes, 0)
        self.assertEqual(b.liftOff, 1)
        # only profile 1's button changed
        self.assertEqual(h.mouse.store[('button', 2, 5)][3:6], bytes([1, 1, 5]))

    def test_dpi_stage_count_and_active(self):
        h = Harness()
        b = h.bridge()
        b.stageDpiDefault(3)
        b.stageDpiCount(2)                    # active stage 3 no longer exists -> last stage
        self.assertEqual(b.pendingSensor['dpi_default'], 1)
        b.stageDpi(0, 1234)                   # snaps to the 50 step
        self.assertEqual(b.pendingSensor['dpi:0'], 1250)
        b.apply(); settle(b)
        self.assertTrue(b.applyStatus.startswith('✓'), b.applyStatus)
        self.assertEqual(b.dpiStages, [1250, 800])
        self.assertEqual(b.dpiDefault, 1)
        b.stageDpiCount(4)
        b.apply(); settle(b)
        self.assertEqual(b.dpiStages, [1250, 800, 1600, 3200])

    def test_lights_are_remembered_per_profile(self):
        h = Harness()
        b = h.bridge()
        self.assertFalse(b.lights['known'])
        b.stageLights(4, 50, '#00ff00', '#0000ff', 100)
        self.assertTrue(b.lights['staged'])
        b.apply(); settle(b)
        self.assertTrue(b.applyStatus.startswith('✓'), b.applyStatus)
        self.assertEqual(h.mouse.lights[0], bytes([1, 0xff, 4, 0, gb.speed_to_fw(4, 50), 0, 0xff, 0]))
        self.assertEqual(h.mouse.lights[1:], [bytes([1, 255]), bytes([0, 255])])
        lights = b.lights
        self.assertTrue(lights['known'])
        self.assertEqual((lights['effect'], lights['color'], lights['brightness']), (4, '#00ff00', 100))
        # a new bridge (a restart) still knows
        b2 = h.bridge()
        self.assertEqual(b2.lights['effect'], 4)
        # profile 2 was never set
        b2.selectProfile(2); settle(b2)
        self.assertFalse(b2.lights['known'])

    def test_rave_and_seamless_breathing_messages(self):
        # as mxw sends them: rave carries two colours; seamless breathing an extra ff
        data, size = gb.led_message(2, {'effect': 7, 'speed': 50, 'color': '#ff0000', 'color2': '#00ff00'})
        self.assertEqual((data, size), (bytes([2, 0xff, 7, 0, 110, 0xff, 0, 0, 0, 0xff, 0]), 11))
        data, size = gb.led_message(1, {'effect': 2, 'speed': 50})
        self.assertEqual((data, size), (bytes([1, 0xff, 2, 0, 11, 0xff]), 5))
        h = Harness()
        b = h.bridge()
        b.stageLights(7, 50, '#ff0000', '#00ff00', 100)
        b.apply(); settle(b)
        self.assertTrue(b.applyStatus.startswith('✓'), b.applyStatus)
        self.assertEqual(h.mouse.lights[0], bytes([1, 0xff, 7, 0, 110, 0xff, 0, 0, 0, 0xff, 0]))
        self.assertEqual(b.lights['color2'], '#00ff00')
        frame = [f for f in h.mouse.sent if f[5] == 2 and f[6] == 0][-1]
        self.assertEqual(frame[4], 11)

    def test_select_profile_blocked_by_pending(self):
        h = Harness()
        b = h.bridge()
        b.stageReportRate(250)
        b.selectProfile(2)
        self.assertEqual(b.selectedProfile, 1)
        b.discard()
        b.selectProfile(2); settle(b)
        self.assertEqual(b.selectedProfile, 2)

    def test_make_active_keeps_the_edited_profile(self):
        h = Harness()
        b = h.bridge()
        b.makeActive(3); settle(b)
        self.assertEqual(b.activeProfile, 3)
        self.assertEqual(b.selectedProfile, 1)
        self.assertIn('Profile 3', b.applyStatus)

    def test_backup_and_restore(self):
        h = Harness()
        b = h.bridge()
        b.stageLights(3, 80, '#0000ff', '#00ff00', 40)
        b.apply(); settle(b)
        path = os.path.join(h.tmp.name, 'm.json')
        seen = []
        b.backupStatus.connect(lambda ok, msg: seen.append((ok, msg)))
        b.exportBackup(path); settle(b)
        self.assertTrue(seen[-1][0], seen)
        data = json.load(open(path))
        self.assertIn('remembered_lighting', data)
        # change things, then restore
        b.stageReportRate(125); b.stage('default', 4, 'key:b'); b.apply(); settle(b)
        h.mouse.lights.clear()
        b.importBackup(path); settle(b); settle(b)
        self.assertTrue(seen[-1][0], seen)
        self.assertEqual(b.reportRate, 1000)
        self.assertEqual(b.bindings['4'], 'Back')
        self.assertTrue(any(l[2] == 3 for l in h.mouse.lights))   # the remembered lighting went back
        self.assertEqual(b.lights['effect'], 3)

    def test_macro_write_read_back_and_reopen(self):
        h = Harness()
        b = h.bridge()
        mdef = {'steps': [{'t': 'key', 'combo': 'ctrl+c', 'hold': 20, 'delay': 300},
                          {'t': 'click', 'button': 1, 'hold': 600, 'delay': 0}],
                'mode': 'hold', 'speed': 1.0}
        b.stageMacro(5, json.dumps(mdef))
        self.assertEqual(b.pendingCount, 1)
        self.assertTrue(b.pending['default:5'].startswith('Macro: ctrl+c'))
        self.assertEqual(b.stagedMacro(5)['mode'], 'hold')
        b.apply(); settle(b)
        self.assertTrue(b.applyStatus.startswith('✓'), b.applyStatus)
        self.assertEqual(b.pendingCount, 0)
        slot = gm.slot_for(1, 5)
        self.assertEqual(h.mouse.macros[slot], gm.build(mdef))
        self.assertEqual(b.bindings['5'], 'Macro')
        saved = b.savedMacro(5)
        self.assertEqual(saved['mode'], 'hold')
        self.assertEqual([s['t'] for s in saved['steps']], ['key', 'click'])
        self.assertEqual(saved['steps'][0]['combo'], 'ctrl+c')
        self.assertEqual(saved['steps'][1]['hold'], 600)
        # profile 2's Forward is untouched, and has no macro
        self.assertEqual(b.savedMacro(4), {})
        # a long macro spans several pieces
        long = {'steps': [{'t': 'text', 'text': 'hello world, this is long', 'delay': 0}], 'mode': 'once'}
        b.stageMacro(4, json.dumps(long)); b.apply(); settle(b)
        self.assertTrue(b.applyStatus.startswith('✓'), b.applyStatus)
        self.assertGreater(len(h.mouse.macros[gm.slot_for(1, 4)]), 51)
        # a plain binding frees Deadband's slot
        b.stage('default', 5, 'mouse:5'); b.apply(); settle(b)
        self.assertNotIn(slot, h.mouse.macros)
        self.assertEqual(b.savedMacro(5), {})

    def test_macro_refuses_what_the_mouse_cannot_do(self):
        h = Harness()
        b = h.bridge()
        b.stageMacro(5, json.dumps({'steps': [{'t': 'scroll', 'delta': 1}], 'mode': 'once'}))
        b.stageMacro(5, json.dumps({'steps': [{'t': 'key', 'combo': 'a'}], 'mode': 'pctoggle'}))
        b.stageMacro(1, json.dumps({'steps': [{'t': 'key', 'combo': 'a'}], 'mode': 'once'}))  # left button
        self.assertEqual(b.pendingCount, 0)
        self.assertIn('bad macro', b.status)

    def test_foreign_macro_is_left_alone(self):
        h = Harness()
        h.mouse.macros[2] = bytes([1, 3, 0x20, 50, 1, 0])          # two buttons at once (MausMakro)
        h.mouse.store[('button', 1, 5)] = bytes([1, 5, 0]) + gm.button_record('once', 2)
        b = h.bridge()
        self.assertEqual(b.savedMacro(5), {'unreadable': True})
        b.stage('default', 5, 'mouse:5'); b.apply(); settle(b)
        self.assertIn(2, h.mouse.macros)                            # not Deadband's slot: kept

    def test_backup_includes_macros(self):
        h = Harness()
        b = h.bridge()
        mdef = {'steps': [{'t': 'key', 'combo': 'b', 'hold': 10, 'delay': 0}], 'mode': 'once'}
        b.stageMacro(20, json.dumps(mdef)); b.apply(); settle(b)
        path = os.path.join(h.tmp.name, 'm.json')
        b.exportBackup(path); settle(b)
        data = json.load(open(path))
        slot = str(gm.slot_for(1, 20))
        self.assertIn(slot, data['macros'])
        h.mouse.macros.pop(int(slot))
        b.importBackup(path); settle(b); settle(b)
        self.assertEqual(h.mouse.macros[int(slot)], gm.build(mdef))

    def test_receiver_stray_answers_and_busy(self):
        h = Harness(pid=0x2023, busy_first=2)
        b = h.bridge()
        self.assertTrue(b.present)
        self.assertTrue(b.wireless)


if __name__ == '__main__':
    unittest.main()
