"""GameSir T4 Kaleid (T4K) detection, protocol framing, bridge staging, lighting, and backup."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtGui import QGuiApplication

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import backup
from bridge import GamesirBridge
import controller_profile as profiles
import doctor
from gs_state import state
import reader
from vendors.gamesir import control
from vendors.gamesir.models.cyclone2 import led
from vendors.gamesir.models.t4k import protocol as t4k


class FakeHidDevice:
    def __init__(self):
        self.writes = []

    def write(self, data):
        self.writes.append(bytes(data))
        return len(data)


class FakeT4KBank:
    """In-memory Bank 1 (932 B) register store for bridge/backup round-trip tests."""

    def __init__(self):
        self.mem = bytearray(t4k.BANK_SIZE)
        # Seed realistic T4K defaults
        self.mem[t4k.PICKUP_WAKE] = 0
        self.mem[t4k.POLL_RATE] = 2
        self.mem[t4k.VIB_L] = 0x50
        self.mem[t4k.VIB_R] = 0x50
        self.mem[t4k.DPAD_SWAP] = 0
        self.mem[t4k.DPAD_SWAP + 1] = 0
        self.mem[t4k.LT_HAIR] = 0
        self.mem[t4k.RT_HAIR] = 0
        self.mem[t4k.DPAD_LOCK] = 0
        self.mem[t4k.SLEEP_TIMEOUT] = 10
        # Front remaps (LB has flags=0x6f, A has flags=0x0c)
        for _name, addr in t4k.FRONT_REMAP_SLOTS:
            flags = 0x6F if addr in (0x004A, 0x004E) else 0x0C
            self.mem[addr:addr + 4] = bytes((0x01, 0x00, flags, t4k.REMAP_SELF[addr]))
        # Rear paddles: R4 (0x007a) = 0x11, L4 (0x00f7) = 0x12
        self.mem[0x007A:0x007E] = bytes((0x01, 0x04, 0x0C, 0x11))
        self.mem[0x00F7:0x00FB] = bytes((0x01, 0x04, 0x0C, 0x12))
        # Triggers
        self.mem[t4k.LT_MODE] = 0x02
        self.mem[t4k.LT_DZ_MIN] = 5
        self.mem[t4k.LT_DZ_MAX] = 95
        self.mem[t4k.LT_TARGET] = 0x13
        self.mem[t4k.RT_MODE] = 0x02
        self.mem[t4k.RT_DZ_MIN] = 5
        self.mem[t4k.RT_DZ_MAX] = 95
        self.mem[t4k.RT_TARGET] = 0x14
        # Sticks: inner=5, outer=100, Circle
        self.mem[t4k.ST_DZ_MIN] = 5
        self.mem[t4k.ST_TRAJ_DZ_MAX] = 0x64
        self.mem[t4k.RS_DZ_MIN] = 5
        self.mem[t4k.RS_TRAJ_DZ_MAX] = 0x64
        # Lighting: slot 0 active, Flow preset in slot 0..3
        self.mem[t4k.LIGHT_SELECTORS[0]] = 0
        self.mem[t4k.LIGHT_SELECTORS[1]] = 0
        for slot in range(t4k.LIGHT_SLOTS):
            base = t4k.LIGHT_RECORDS_START + slot * led.LED_REC
            self.mem[base:base + led.LED_REC] = bytes(led.PATTERNS['Flow'])
        self.mem[t4k.AUDIO_REACTIVE] = 0
        self.results = {}
        self.writes = []

    def write_reg(self, bank, addr, data, write_style=None, gen=None):
        assert bank == t4k.BANK
        self.writes.append((bank, addr, list(data)))
        self.mem[addr:addr + len(data)] = bytes(data)
        return True

    def request_regs(self, reqs):
        for bank, addr, ln in reqs:
            assert bank == t4k.BANK
            assert ln <= t4k.READ_CHUNK
            self.results[(bank, addr)] = list(self.mem[addr:addr + ln])

    def reg_result(self, bank, addr):
        return self.results.get((bank, addr))


class T4KProtocolTests(unittest.TestCase):
    def setUp(self):
        self.old_prof = profiles.active() if profiles.is_recognized() else None
        self.dev = FakeHidDevice()
        control.set_device(self.dev)

    def tearDown(self):
        control.clear_device()
        profiles.set_active(self.old_prof)

    def test_1004_disambiguation_fails_closed(self):
        self.assertIs(profiles.detect_one(0x1004, 'Xbox360 Controller for Windows'), profiles.T4K)
        self.assertIs(profiles.detect_one(0x1004, 'GameSir T4 Kaleid'), profiles.T4K)
        self.assertIs(profiles.detect_one(0x1004, 'GameSir-G7 Pro'), profiles.G7_PRO)
        self.assertIsNone(profiles.detect_one(0x1004, None))
        self.assertIsNone(profiles.detect_one(0x1004, ''))
        self.assertIsNone(profiles.detect_one(0x1004, 'Unknown Device'))
        self.assertIs(profiles.detect_one(0x9129, 'Controller'), profiles.T4K)
        self.assertIs(profiles.detect_one(0x1005, 'GameSir-T4K Controller'), profiles.T4K_OTHER)

    def test_xinput_interface_guard_blocks_non_xinput_sysfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            devdir = Path(tmp) / '3-4'
            intf = devdir / '3-4:1.0'
            intf.mkdir(parents=True)
            for name, val in (('bInterfaceClass', 'ff'), ('bInterfaceSubClass', '47'),
                              ('bInterfaceProtocol', 'd0')):
                (intf / name).write_text(val + '\n')
            self.assertFalse(t4k.is_xinput_interface(str(devdir)))
            with self.assertRaisesRegex(RuntimeError, 'ff/5d/01'):
                t4k.open_transition_device(3, 15, str(devdir))
            (intf / 'bInterfaceSubClass').write_text('5d\n')
            (intf / 'bInterfaceProtocol').write_text('01\n')
            self.assertTrue(t4k.is_xinput_interface(str(devdir)))

    def test_t4kapp_knock_carries_00_08_header_on_all_12_packets(self):
        pkts = t4k.t4kapp_packets()
        self.assertEqual(len(pkts), 12)
        for i, ch in enumerate(b'T4KAPP'):
            self.assertEqual(pkts[2 * i], bytes((0x00, 0x08, 0x00, ch, ch, 0x00, 0x00, 0x00)))
            self.assertEqual(pkts[2 * i + 1], bytes((0x00, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)))

    def test_control_framing_and_rumble(self):
        profiles.set_active(profiles.T4K)
        self.assertTrue(control.write_reg(1, 0x0021, [0x01]))
        pkt = self.dev.writes[0]
        self.assertEqual(len(pkt), 64)
        self.assertEqual(pkt[:10], bytes((0x0F, 0x00, 0x00, 0x3C, 0x03, 0x01, 0x00, 0x21, 0x01, 0x01)))

        self.dev.writes.clear()
        control.request_regs([(1, 0x01AB, 0x37)])
        control.pump_reads()
        rq = self.dev.writes[0]
        self.assertEqual(len(rq), 64)
        self.assertEqual(rq[:9], bytes((0x0F, 0x00, 0x00, 0x3C, 0x04, 0x01, 0x01, 0xAB, 0x37)))

        # Motor test: byte 4 = Right, byte 5 = Left (32 bytes)
        self.dev.writes.clear()
        with patch.object(control.time, 'sleep'):
            control.rumble_test(motor='left', strength=0xAA).join(1)
        pulse, stop = self.dev.writes
        self.assertEqual(len(pulse), 32)
        self.assertEqual(pulse[:6], bytes((0x05, 0x01, 0x00, 0x00, 0x00, 0xAA)))
        self.assertEqual(stop[:6], bytes((0x05, 0x01, 0x00, 0x00, 0x00, 0x00)))

    def test_multi_chunk_write_waits_for_flash_commit_ack(self):
        profiles.set_active(profiles.T4K)
        chunk_seen = []

        class AckDrivenDevice:
            def __init__(self):
                self.writes = []

            def write(self, data):
                self.writes.append(bytes(data))
                chunk_seen.append(len(self.writes))
                # Do not ack chunk 0 until after verifying chunk 1 isn't sent yet
                return len(data)

        dev = AckDrivenDevice()
        control.set_device(dev)
        control.request_regs([(1, 0x031F, 4)])
        done = threading.Event()
        result = []

        def writer():
            result.append(control.write_reg(1, 0x031F, [0xAA] * 124, write_style='t4k'))
            done.set()

        t = threading.Thread(target=writer, daemon=True)
        t.start()
        deadline = time.monotonic() + 1.0
        while not dev.writes and time.monotonic() < deadline:
            time.sleep(0.005)
        time.sleep(0.03)
        # Chunk 1 must wait for chunk 0's 0x06 ACK, and pump_reads must defer 0x04 reads
        self.assertEqual(len(dev.writes), 1)
        control.pump_reads()
        self.assertEqual(len(dev.writes), 1)
        for expected_total in (2, 3):
            control.note_t4k_write_ack()
            deadline = time.monotonic() + 1.0
            while len(dev.writes) < expected_total and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertEqual(len(dev.writes), expected_total)
        control.note_t4k_write_ack()
        self.assertTrue(done.wait(1.0))
        self.assertEqual(result, [True])
        self.assertEqual([w[8] for w in dev.writes], [0x37, 0x37, 14])

    def test_parse_input_and_firmware(self):
        self.assertEqual(t4k.firmware_from_payload('0144'.encode('utf-16-le')), '1.44')
        rep = bytearray(64)
        rep[0] = 0x01
        rep[1:5] = bytes((0x80, 0x00, 0xFF, 0x80))
        rep[5] = 0x02 | 0x20       # right + A
        rep[6] = 0x01 | 0x10       # LB + View
        rep[7] = 0x01 | 0x02 | 0x08 | 0x10 | 0x20  # Home + Share + L4 + R4 + M
        rep[8], rep[9] = 100, 200
        parsed = t4k.parse_input(rep)
        self.assertEqual(parsed['dpad'], 'right')
        self.assertTrue(parsed['a'])
        self.assertTrue(parsed['lb'])
        self.assertTrue(parsed['view'])
        self.assertTrue(parsed['home'])
        self.assertTrue(parsed['share'])
        self.assertTrue(parsed['l4'])
        self.assertTrue(parsed['r4'])
        self.assertTrue(parsed['m'])
        self.assertEqual((parsed['lt'], parsed['rt']), (100, 200))

        # Physical L4 (0x10) and R4 (0x08) follow T4K's R4-before-L4 order.
        rep[7] = 0x10
        l4_only = t4k.parse_input(rep)
        self.assertTrue(l4_only['l4'])
        self.assertFalse(l4_only['r4'])
        rep[7] = 0x08
        r4_only = t4k.parse_input(rep)
        self.assertFalse(r4_only['l4'])
        self.assertTrue(r4_only['r4'])

    def test_profile_fields_have_no_overlaps_and_correct_rt_hair(self):
        self.assertEqual(profiles.T4K.LT_HAIR, 0x0035)
        self.assertEqual(profiles.T4K.RT_HAIR, 0x0036)
        fields = profiles.T4K.read_fields()
        addrs = [a for a, _ln in fields]
        self.assertEqual(len(addrs), len(set(addrs)))
        self.assertIn((0x0035, 1), fields)
        self.assertIn((0x0036, 1), fields)
        self.assertIn((0x0033, 2), fields)

    def test_lighting_playback_and_dual_selector(self):
        profiles.set_active(profiles.T4K)
        led.select_slot(2)
        self.assertEqual(len(self.dev.writes), 2)
        self.assertEqual(self.dev.writes[0][:10], bytes((0x0F, 0x00, 0x00, 0x3C, 0x03, 0x01, 0x01, 0xAA, 0x01, 0x02)))
        self.assertEqual(self.dev.writes[1][:10], bytes((0x0F, 0x00, 0x00, 0x3C, 0x03, 0x01, 0x03, 0x9C, 0x01, 0x02)))
        self.dev.writes.clear()
        led.set_playback(False, 1)
        self.assertEqual(self.dev.writes[0][:7], bytes((0x0F, 0x00, 0x00, 0x3C, 0xE0, 0x00, 0x01)))


class T4KBridgeAndBackupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.old_prof = profiles.active() if profiles.is_recognized() else None
        self.old_state = dict(state)
        self.tmp = tempfile.TemporaryDirectory()
        self.pad = FakeT4KBank()
        self.patches = [
            patch.dict(state, selected='t4k', driving='t4k', connected=True,
                       controller=profiles.T4K.short,
                       profile=1, edit_profile=1, led_slot=0, demo=False),
            patch.dict(os.environ, XDG_DATA_HOME=self.tmp.name),
            patch.object(control, 'write_reg', self.pad.write_reg),
            patch.object(control, 'request_regs', self.pad.request_regs),
            patch.object(control, 'reg_result', self.pad.reg_result),
        ]
        self._bridges = []
        for p in self.patches:
            p.start()
        profiles.set_active(profiles.T4K)

    def tearDown(self):
        for b in self._bridges:
            for t in (b._input_timer, b._sensor_timer, b._status_timer, b._light_timer):
                t.stop()
        for p in reversed(self.patches):
            p.stop()
        profiles.set_active(self.old_prof)
        state.clear()
        state.update(self.old_state)
        self.tmp.cleanup()

    def make_bridge(self):
        b = GamesirBridge()
        self._bridges.append(b)
        b._prof = profiles.T4K
        b._driving = 't4k'
        b._apply_profile(profiles.T4K)
        vals = {}
        for addr, ln in profiles.T4K.read_fields():
            vals[addr] = list(self.pad.mem[addr:addr + ln])
        for _n, addr in profiles.T4K.REMAP_SLOTS:
            ln = profiles.T4K.remap_len(addr)
            vals[addr] = list(self.pad.mem[addr:addr + ln])
        b._config = b._build_config(vals)
        b._loaded_profile = 1
        b._config_generation = control.generation()
        rec_addr = led.record_addr(0)
        b._light_loaded = {
            rec_addr: list(self.pad.mem[rec_addr:rec_addr + led.LED_REC]),
            t4k.AUDIO_REACTIVE: [self.pad.mem[t4k.AUDIO_REACTIVE]],
            t4k.PICKUP_WAKE: [self.pad.mem[t4k.PICKUP_WAKE]],
            t4k.SLEEP_TIMEOUT: [self.pad.mem[t4k.SLEEP_TIMEOUT]],
        }
        b._led_rec_slot = 0
        b._lighting_ui_from_staged()
        return b

    def save(self, b):
        b.applyConfig()
        end = time.monotonic() + 10
        while b._backup_busy and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def test_shared_raw_and_outer_dz_bit_preserving_save(self):
        b = self.make_bridge()
        b.setTraj('st', 1)            # Raw on -> 0x80 | 100 = 0xE4
        b.setScalar('st_dz_max', 80)  # Outer DZ 80 -> 0x80 | 80 = 0xD0
        self.assertEqual(b._pending[(1, t4k.ST_TRAJ_DZ_MAX)]['data'], [0xD0])
        self.save(b)
        self.assertEqual(self.pad.mem[t4k.ST_TRAJ_DZ_MAX], 0xD0)
        self.assertEqual(b._config['st_traj'], 1)
        self.assertEqual(b._config['st_dz_max'], 80)

        # Changing outer DZ back while keeping Raw preserves bit 7
        b.setScalar('st_dz_max', 90)
        self.assertEqual(b._pending[(1, t4k.ST_TRAJ_DZ_MAX)]['data'], [0x80 | 90])

    def test_three_remap_shapes_and_macro_guard(self):
        b = self.make_bridge()
        # 1. Front button LB (0x004a) preserves flags=0x6f when remapped to X (0x0b)
        b.setRemapCode('LB', 0x0B)
        self.assertEqual(b._pending[(1, 0x004A)]['data'], [0x01, 0x04, 0x6F, 0x0B])
        # 2. Rear paddle R4 (0x007a, self 0x11) remapped to A (0x09)
        b.setRemapCode('R4', 0x09)
        self.assertEqual(b._pending[(1, 0x007A)]['data'], [0x01, 0x04, 0x0C, 0x09])
        # 3. Trigger LT (0x0175/0x0179) remapped to Y (0x0c) without touching DZ
        b.setRemapCode('LT', 0x0C)
        self.assertEqual(b._pending[(1, t4k.LT_MODE)]['data'], [0x06])
        self.assertEqual(b._pending[(1, t4k.LT_TARGET)]['data'], [0x0C])
        self.save(b)
        self.assertEqual(list(self.pad.mem[0x004A:0x004E]), [0x01, 0x04, 0x6F, 0x0B])
        self.assertEqual(list(self.pad.mem[0x007A:0x007E]), [0x01, 0x04, 0x0C, 0x09])
        self.assertEqual(self.pad.mem[t4k.LT_MODE], 0x06)
        self.assertEqual(self.pad.mem[t4k.LT_TARGET], 0x0C)
        self.assertEqual(self.pad.mem[t4k.LT_DZ_MIN], 5)
        self.assertEqual(self.pad.mem[t4k.LT_DZ_MAX], 95)

        # Reset LT back to Default -> mode 0x02, target 0x13
        b.setRemapCode('LT', -1)
        self.save(b)
        self.assertEqual(self.pad.mem[t4k.LT_MODE], 0x02)
        self.assertEqual(self.pad.mem[t4k.LT_TARGET], 0x13)

        # On-pad macro on L4 (byte +0 == 0x02) refuses editing
        self.pad.mem[0x00F7] = 0x02
        b = self.make_bridge()
        b.setRemapCode('L4', 0x09)
        self.assertNotIn((1, 0x00F7), b._pending)
        self.assertIn('macro', b.applyStatus.lower())

    def test_dpad_hair_and_inline_lighting_save(self):
        b = self.make_bridge()
        self.assertTrue(b.hasConfigSession)
        self.assertFalse(b.hasKeyboardMouseTargets)
        self.assertEqual(b.hairModes, ['Off', 'On'])
        b.setG7Extra('dpad_swap', 1)
        b.setG7Extra('dpad_lock', 1)
        b.setHair('lt', 1)
        b.setPoll(0)
        b.setBrightness(50)
        b.setPickupWake(True)
        self.save(b)
        self.assertEqual(list(self.pad.mem[t4k.DPAD_SWAP:t4k.DPAD_SWAP + 2]), [1, 1])
        self.assertEqual(self.pad.mem[t4k.DPAD_LOCK], 1)
        self.assertEqual(self.pad.mem[t4k.LT_HAIR], 1)
        self.assertEqual(self.pad.mem[t4k.POLL_RATE], 0)
        self.assertEqual(self.pad.mem[t4k.PICKUP_WAKE], 1)
        self.assertEqual(self.pad.mem[led.record_addr(0) + led.REC_BRIGHT_OFF], 50)

    def test_backup_export_and_restore_round_trip(self):
        path = os.path.join(self.tmp.name, 't4k.json')
        done, out = threading.Event(), {}
        with patch.object(threading.Thread, 'start', lambda t: t.run()):
            backup.export_async(path, on_done=lambda ok, msg: (out.update(ok=ok, msg=msg), done.set()))
        self.assertTrue(done.wait(5))
        self.assertTrue(out['ok'], out['msg'])
        data = backup.load(path)
        self.assertEqual(sorted(data['lighting']['slots']), ['0', '1', '2', '3'])

        # Mutate pad and restore
        self.pad.mem[t4k.POLL_RATE] = 0
        self.pad.mem[t4k.ST_TRAJ_DZ_MAX] = 0xE4
        done.clear()
        out.clear()
        with patch.object(threading.Thread, 'start', lambda t: t.run()):
            backup.apply_backup(data, on_done=lambda ok, msg: (out.update(ok=ok, msg=msg), done.set()))
        self.assertTrue(done.wait(5))
        self.assertTrue(out['ok'], out['msg'])
        self.assertEqual(self.pad.mem[t4k.POLL_RATE], 2)
        self.assertEqual(self.pad.mem[t4k.ST_TRAJ_DZ_MAX], 0x64)

    def test_doctor_reports_t4k_xinput_and_never_mislabels_as_g7pro(self):
        if not sys.platform.startswith('linux'):
            return
        dev = {'id': '3-4', 'port': '3-4', 'pid': 0x1004, 'nodes': [], 'bcd': 0x0144,
               'product': 'Xbox360 Controller for Windows',
               'usb': {'bus': 3, 'address': 15, 'sysfs': '/nonexistent'}}
        xinput_if = [{'name': '3-4:1.0', 'cls': 'ff', 'sub': '5d', 'proto': '01', 'driver': 'xpad'}]
        with patch('doctor._sysfs_nodes', return_value=[]), \
             patch('doctor._usb_links', return_value=[]), \
             patch('doctor._platform_mode_devices', return_value=[]), \
             patch('doctor._interfaces', return_value=xinput_if), \
             patch('doctor.os.access', return_value=True), \
             patch('gs_common.find_controllers', return_value=[dev]), \
             patch('gs_common.parse_devices', return_value=[]):
            rep = doctor.collect()
        self.assertTrue(any(v.startswith('GameSir T4 Kaleid (3537:1004)') for v in rep['verdict']))
        self.assertFalse(any('G7 Pro' in v for v in rep['verdict']))


if __name__ == '__main__':
    unittest.main()
