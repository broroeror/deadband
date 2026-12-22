"""Razer protocol framing, the read-only guard, and the probe against a fake mouse."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vendors.razer import models, probe, protocol


class Framing(unittest.TestCase):
    def test_layout_and_checksum(self):
        f = protocol.build(0x0485, b'\x01', size=7)
        self.assertEqual(len(f), 90)
        self.assertEqual(f[0], 0)            # status: new
        self.assertEqual(f[1], 0x1f)         # V3 family transaction id
        self.assertEqual(f[5], 7)            # data size
        self.assertEqual((f[6], f[7]), (0x04, 0x85))
        self.assertEqual(f[8], 0x01)
        x = 0
        for b in f[2:88]:
            x ^= b
        self.assertEqual(f[88], x)
        self.assertEqual(f[88], 7 ^ 0x04 ^ 0x85 ^ 0x01)
        self.assertEqual(f[89], 0)

    def test_parse_accepts_report_id_prefix(self):
        f = bytearray(protocol.build(0x0081, size=4))
        f[0] = protocol.STATUS_OK
        f[8:12] = b'\x01\x02\x03\x00'
        for raw in (bytes(f), b'\x00' + bytes(f)):
            r = protocol.parse(raw)
            self.assertEqual(r['cmd'], 0x0081)
            self.assertEqual(r['status'], protocol.STATUS_OK)
            self.assertEqual(r['args'][:4], b'\x01\x02\x03\x00')

    def test_rejects_bad_sizes(self):
        with self.assertRaises(ValueError):
            protocol.build(0x0081, bytes(81))
        with self.assertRaises(ValueError):
            protocol.build(0x0081, b'\x01\x02', size=1)

    def test_read_bit(self):
        self.assertTrue(protocol.is_read(0x028c))
        self.assertFalse(protocol.is_read(0x020c))


class FakeMouse:
    """Answers reads from a table; records every command it was sent."""

    def __init__(self, answers, busy_first=0):
        self.answers = answers           # (cmd, args prefix) -> reply args, or status int
        self.sent = []
        self.busy_first = busy_first
        self._pending = None

    def open_path(self, path):
        pass

    def close(self):
        pass

    def send_feature_report(self, buf):
        frame = bytes(buf[1:])
        cmd = frame[6] << 8 | frame[7]
        self.sent.append((cmd, frame[8:8 + frame[5]]))
        self._pending = frame
        self._busy = self.busy_first

    def get_feature_report(self, rid, n):
        f = bytearray(self._pending)
        if self._busy:
            self._busy -= 1
            f[0] = protocol.STATUS_BUSY
            return [0] + list(f)
        cmd = f[6] << 8 | f[7]
        args = bytes(f[8:8 + f[5]])
        reply = None
        for (c, pre), v in self.answers.items():
            if c == cmd and args.startswith(pre):
                reply = v
                break
        if reply is None:
            f[0] = protocol.STATUS_UNSUPPORTED
        elif isinstance(reply, int):
            f[0] = reply
        else:
            f[0] = protocol.STATUS_OK
            f[8:8 + len(reply)] = reply
        f[88] = protocol.checksum(f)
        return [0] + list(f)


class LinkTests(unittest.TestCase):
    def test_busy_then_ok(self):
        m = FakeMouse({(0x0081, b''): b'\x01\x02\x03\x00'}, busy_first=2)
        link = protocol.Link(m, sleep=lambda s: None)
        self.assertEqual(link.ask(0x0081, size=4), b'\x01\x02\x03\x00')

    def test_failure_status_raises(self):
        m = FakeMouse({(0x0081, b''): protocol.STATUS_FAILED})
        with self.assertRaises(protocol.RazerError):
            protocol.Link(m, sleep=lambda s: None).ask(0x0081, size=4)

    def test_write_refused_before_sending(self):
        m = FakeMouse({})
        with self.assertRaises(protocol.WriteRefused):
            protocol.Link(m, sleep=lambda s: None).ask(0x020c, b'\x01\x01\x00', 10)
        self.assertEqual(m.sent, [])

    def test_reply_for_another_command(self):
        class Other(FakeMouse):
            def get_feature_report(self, rid, n):
                f = bytearray(protocol.build(0x0485, size=7))
                f[0] = protocol.STATUS_OK
                return [0] + list(f)
        with self.assertRaises(protocol.ReplyMismatch):
            protocol.Link(Other({}), sleep=lambda s: None).ask(0x0081, size=4)


def _mouse_answers():
    a = {
        (0x0081, b''): b'\x01\x02\x03\x00',
        (0x0084, b''): b'\x00\x00',
        (0x0780, b''): b'\x00\xff',
        (0x0784, b''): b'\x00\x01',
        (0x068e, b''): bytes(14),
        (0x0680, b''): b'\x00\x02',
        (0x058a, b''): b'\x05',
        (0x0580, b''): b'\x02',
        (0x0581, b''): b'\x05\x01\x02',
    }
    for p in (0, 1, 2):
        a[(0x008e, bytes([p]))] = bytes([p, 1])
        a[(0x0485, bytes([p]))] = bytes([p, 0x06, 0x40, 0x06, 0x40, 0, 0])
        a[(0x0486, bytes([p]))] = bytes([p, 2, 2]) + bytes([1, 0x03, 0x20, 0x03, 0x20, 0, 0,
                                                          2, 0x06, 0x40, 0x06, 0x40, 0, 0]) + bytes(21)
        for b in models.BUTTONS:
            for layer in (0, 1):
                a[(0x028c, bytes([p, b, layer]))] = bytes([p, b, layer, 0x01, 0x01, b, 0, 0, 0, 0])
    return a


class ProbeTests(unittest.TestCase):
    def test_probe_only_reads_and_never_asks_serial(self):
        m = FakeMouse(_mouse_answers())
        infos = [{'product_id': 0x00AB, 'interface_number': 3, 'path': b'/dev/hidraw9'}]
        with mock.patch.object(probe, 'find_interfaces', return_value=infos), \
             mock.patch.object(probe, '_open', return_value=m), \
             mock.patch.object(probe, 'other_drivers', return_value=[]), \
             mock.patch.object(protocol.time, 'sleep', lambda s: None):
            lines = probe.probe_lines()
        text = '\n'.join(lines)
        self.assertTrue(m.sent)
        self.assertTrue(all(protocol.is_read(cmd) for cmd, _ in m.sent))
        self.assertNotIn(0x0082, [cmd for cmd, _ in m.sent])         # serial number
        self.assertIn('Basilisk V3 Pro (HyperSpeed dongle)', text)
        self.assertIn('firmware 01 02 03 00', text)
        self.assertIn('battery: 100%', text)
        self.assertIn('list [1, 2]', text)
        self.assertIn('poll rate: 1000 Hz', text)
        self.assertIn('DPI now: 1600 x 1600', text)
        self.assertIn('#1 800x800, #2 1600x1600', text)
        self.assertIn('Hypershift Wheel tilt left: mouse button 0x34', text)
        self.assertNotIn('not in our table', text)

    def test_records_seen_on_a_real_v3_pro(self):
        d = models.describe_function
        self.assertEqual(d(bytes.fromhex('0e01680014 0000'.replace(' ', ''))), 'repeat wheel left every 20 ms')
        self.assertEqual(d(bytes.fromhex('0e030100320000')), 'repeat left every 50 ms')
        self.assertEqual(d(bytes.fromhex('06010501900190')), 'DPI sniper 400 x 400 while held')
        self.assertEqual(d(bytes.fromhex('07010400000000')), 'profile cycle')
        self.assertEqual(d(bytes.fromhex('06010600000000')), 'DPI cycle up')
        self.assertEqual(d(bytes.fromhex('12010100000000')), 'toggle free-spin scrolling')

    def test_dongle_prefers_interface_0(self):
        self.assertEqual(models.control_interface(0x00AB), 0)
        self.assertEqual(models.control_interface(0x00AA), 3)

    def test_link_defaults_to_read_only(self):
        self.assertFalse(protocol.Link(FakeMouse({})).allow_writes)


if __name__ == '__main__':
    unittest.main()
