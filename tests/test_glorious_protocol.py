"""Glorious protocol, probe, backup and restore against a simulated Model D Wireless."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vendors.glorious import models, probe, protocol, restore

FIXED_LIGHT_BLOCK = bytes.fromhex('01ff0000000000000000ffff')


class FakeModelD:
    """Answers like the real mouse: reads are write id | 0x80 with the same
    layout; lighting reads return a fixed block whatever was written."""

    def __init__(self, busy_first=0, fail_first=0, no_mouse=False):
        self.store = {('profile',): b'\x01', ('sleep',): b'\x01\xa4', ('poll',): b'\x01',
                      ('lift_off',): b'\x00'}
        for p in models.PROFILES:
            self.store[('dpi_stages', p)] = bytes([p]) + bytes.fromhex('040190019003200320064006400c800c80')
            self.store[('active_dpi', p)] = bytes([p, 2])
            self.store[('dpi_colors', p)] = bytes([p]) + bytes.fromhex('ffff000000ffff000000ff00') + bytes(6)
            self.store[('debounce', p)] = bytes([p, 10])
            for b in models.BUTTONS:
                fn = (0x07, 0x01, 0x06) if b == 0x14 else (0x01, 0x01, b)
                self.store[('button', p, b)] = bytes([p, b, 0, *fn, 0, 0, 0, 0])
        self.lights = []
        self.sent = []
        self.macros = {1: b''}            # slot -> bytes; slot 1 exists but is empty, like the real mouse
        self.busy_first, self.fail_first, self.no_mouse = busy_first, fail_first, no_mouse
        self._answer = None

    def _key(self, name, data):
        if name == 'button':
            return (name, data[0], data[1])
        return (name, data[0]) if models.SETTINGS[name][2] else (name,)

    def send_feature_report(self, frame):
        frame = bytes(frame)
        self.sent.append(frame)
        cls, cmd, size, args = frame[5], frame[6], frame[4], frame[7:]
        st, data = protocol.STATUS_OK, bytes(58)
        if self.no_mouse and frame[3] == protocol.TARGET_MOUSE:
            st = protocol.STATUS_NO_MOUSE
        elif self.fail_first:
            self.fail_first -= 1
            st = protocol.STATUS_FAILED
        elif (cls, cmd) == models.FIRMWARE:
            data = bytes.fromhex('00030800201200')
        elif (cls, cmd) == models.BATTERY:
            data = bytes([1, 100])
        elif cls == 0x04:
            st, data = self._macro(cmd, args, size)
        else:
            name = next((n for n, (c, i, _) in models.SETTINGS.items() if c == cls and i == cmd & 0x7f), None)
            if name is None:
                st = protocol.STATUS_UNSUPPORTED
            elif name in models.WRITE_ONLY:
                if cmd & 0x80:
                    data = FIXED_LIGHT_BLOCK
                else:
                    self.lights.append(bytes(args[:size]))
            elif cmd & 0x80:
                data = self.store[self._key(name, args)]
            else:
                key = self._key(name, args)
                old = self.store[key]
                self.store[key] = bytes(args[:size]) + old[size:]
        self._answer = bytes([0, st, 0, frame[3], size, cls, cmd]) + data.ljust(58, b'\0')

    def _macro(self, cmd, args, size):
        slot = args[0] << 8 | args[1]
        ok = protocol.STATUS_OK
        if cmd == 0x02:                                   # clear
            self.macros.pop(slot, None)
            return ok, bytes(58)
        if cmd == 0x01:                                   # length
            n = args[4] << 8 | args[5]
            self.macros[slot] = bytes(n)
            return ok, bytes(58)
        if cmd == 0x03:                                   # a piece of data
            off, count = args[4] << 8 | args[5], args[6]
            cur = bytearray(self.macros.get(slot, b''))
            piece = bytes(args[7:7 + count])
            end = min(len(cur), off + count)
            cur[off:end] = piece[:end - off]
            self.macros[slot] = bytes(cur)
            return ok, bytes(58)
        if slot not in self.macros:
            return protocol.STATUS_FAILED, bytes(58)       # an empty slot
        if cmd == 0x81:
            n = len(self.macros[slot])
            return ok, bytes([args[0], args[1], 0, 0, n >> 8, n & 0xff]).ljust(58, b'\0')
        if cmd == 0x83:
            off = args[4] << 8 | args[5]
            d = self.macros[slot][off:off + 51].ljust(51, b'\xff')
            return ok, bytes([args[0], args[1], 0, 0, args[4], args[5], 0x33]) + d
        return protocol.STATUS_UNSUPPORTED, bytes(58)

    def get_feature_report(self, rid, n):
        if self.busy_first:
            self.busy_first -= 1
            return list(bytes([0, protocol.STATUS_BUSY]) + self._answer[2:])
        return list(self._answer)

    def close(self):
        pass


def link(mouse, writes=False):
    return protocol.Link(mouse, allow_writes=writes, sleep=lambda s: None)


class ProtocolTests(unittest.TestCase):
    def test_build_layout(self):
        f = protocol.build(0x01, 0x81, b'\x01', size=58)
        self.assertEqual(len(f), 65)
        self.assertEqual(f[:8], bytes([0, 0, 0, 2, 58, 1, 0x81, 1]))

    def test_read_only_link_sends_nothing_for_writes(self):
        m = FakeModelD()
        with self.assertRaises(protocol.WriteRefused):
            link(m).write('poll', b'\x02')
        with self.assertRaises(protocol.WriteRefused):
            link(m).ask(0x03, 0x00, bytes(10))
        self.assertEqual(m.sent, [])

    def test_busy_then_ok(self):
        m = FakeModelD(busy_first=3)
        self.assertEqual(bytes(link(m).read('poll'))[0], 1)

    def test_failed_resends(self):
        m = FakeModelD(fail_first=1)
        link(m, True).write('poll', b'\x02')
        self.assertEqual(bytes(link(m).read('poll'))[0], 2)
        self.assertEqual(len([f for f in m.sent if f[6] == 0x00 and f[5] == 1]), 2)

    def test_receiver_without_mouse(self):
        with self.assertRaises(protocol.NoMouse):
            link(FakeModelD(no_mouse=True)).read('poll')

    def test_unsupported(self):
        with self.assertRaises(protocol.GloriousError) as cm:
            link(FakeModelD()).ask(0x01, 0x8a)
        self.assertEqual(cm.exception.status, protocol.STATUS_UNSUPPORTED)

    def test_lighting_cannot_be_read(self):
        with self.assertRaises(protocol.GloriousError):
            link(FakeModelD()).read('led_effect', 1, 0xff)

    def test_one_stray_answer_is_asked_again(self):
        m = FakeModelD()
        real_get = m.get_feature_report
        stray = [True]

        def get(rid, n):
            if stray and stray.pop():
                return list(bytes([0, protocol.STATUS_OK, 0, 2, 2, 0x00, 0x83, 1, 100]) + bytes(56))
            return real_get(rid, n)
        m.get_feature_report = get
        self.assertEqual(bytes(link(m).read('poll'))[0], 1)

    def test_mismatched_reply(self):
        m = FakeModelD()
        l = link(m)
        m.send_feature_report(protocol.build(0x01, 0x80))
        real_send = m.send_feature_report
        m.send_feature_report = lambda f: None
        with self.assertRaises(protocol.ReplyMismatch):
            l.ask(0x00, 0x87)
        m.send_feature_report = real_send


class ModelTests(unittest.TestCase):
    def test_decode_real_answers(self):
        self.assertEqual(models.decode('sleep', bytes.fromhex('01a4')), '7 min')
        self.assertEqual(models.decode('sleep', b'\xff\xff'), 'never')
        self.assertEqual(models.decode('poll', b'\x02'), '500 Hz')
        self.assertEqual(models.decode('dpi_stages', bytes.fromhex('01040190019003200320064006400c800c80')),
                         '400 / 800 / 1600 / 3200')
        self.assertEqual(models.decode('button', bytes.fromhex('01140007010600000000')), 'DPI cycle up')
        self.assertEqual(models.decode('button', bytes.fromhex('03050004020004000000')), 'key 0x04')
        self.assertEqual(models.describe_function(bytes.fromhex('1103000501')), 'macro 5 (repeat while held)')

    def test_write_sizes(self):
        self.assertEqual(models.write_size('dpi_stages', bytes([1, 4])), 18)
        self.assertEqual(models.write_size('button', b''), 10)


class BackupTests(unittest.TestCase):
    def test_probe_lines(self):
        lines = probe.describe_lines(probe.read_all(link(FakeModelD())))
        text = '\n'.join(lines)
        self.assertIn('firmware 0.3.8.0', text)
        self.assertIn('poll rate 1000 Hz', text)
        self.assertIn('DPI button: DPI cycle up', text)
        self.assertIn('cannot report', text)

    def test_probe_only_reads(self):
        m = FakeModelD()
        probe.read_all(link(m))
        self.assertTrue(all(f[6] & 0x80 for f in m.sent))

    def test_restore_round_trip_without_lighting(self):
        m = FakeModelD()
        saved = probe.backup(link(m), 0x2012)
        self.assertNotIn('brightness_cable', saved['global'])
        self.assertNotIn('led_effect', saved['profiles']['1'])
        w = link(m, True)
        w.write('poll', b'\x08')
        w.write('dpi_stages', bytes.fromhex('03040190019003200320064006400c800c80')[:2] + bytes.fromhex('01c201c2') + bytes(12))
        w.write('button', bytes([2, 5, 0, 0x04, 0x02, 0, 0x04, 0, 0, 0]))
        w.write('profile', b'\x03')
        self.assertTrue(restore.differences(saved, probe.read_all(link(m))))
        self.assertEqual(restore.restore(w, saved), [])
        self.assertEqual(m.lights, [])

    def test_restore_sets_profile_last(self):
        order = [n for n, _ in restore.writes(probe.backup(link(FakeModelD()), 0x2012))]
        self.assertEqual(order[-1], 'profile')
        self.assertNotIn('led_effect', order)
        self.assertNotIn('brightness', order)


if __name__ == '__main__':
    unittest.main()
