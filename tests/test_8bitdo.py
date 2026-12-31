"""8BitDo Ultimate 2: framing, the config record, and what is (not) sent to the pad."""
import os
import struct
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vendors.eightbitdo.ultimate2 import config as c
from vendors.eightbitdo.ultimate2 import protocol as p


def erased_record():
    """What a pad with no custom profile answers: erased flash, XInput mode, slot 3."""
    raw = bytearray(b'\xff' * p.RECORD_SIZE)
    struct.pack_into('<HH', raw, 16, c.MODE_XINPUT, c.DEFAULT_SLOT)
    return raw


class FakePad:
    """os-level hidraw stand-in: answers like the receiver (or a cable) with a pad behind it."""

    def __init__(self, device=p.DEVICE_RECEIVER, pad_on=True, keep_writes=True):
        self.device, self.pad_on, self.keep_writes = device, pad_on, keep_writes
        self.ram = erased_record()
        self.flash = bytes(self.ram)
        self.theme = 2
        self.sent, self.queue = [], []

    def answer(self, cmd, data=b'', length=None, offset=0):
        n = len(data) if length is None else length
        r = b'\x02\x04' + struct.pack('<HHHHII', 4, cmd, n, 0, 0, offset) + data
        self.queue.append(r.ljust(p.REPORT_SIZE, b'\0'))

    def write(self, pkt):
        pkt = bytes(pkt)
        self.sent.append(pkt)
        if pkt.startswith(p.Q_INFO[0]) and pkt[4:8] == bytes(4):
            r = bytearray(p.REPORT_SIZE)
            r[:6] = p.Q_INFO[1]
            r[18:20] = struct.pack('<H', 101)
            r[22:24] = struct.pack('<H', self.device)
            self.queue.append(bytes(r))
            return len(pkt)
        if pkt.startswith(p.Q_PAD[0]):
            if self.pad_on and self.device == p.DEVICE_RECEIVER:
                r = bytearray(p.REPORT_SIZE)
                r[:6] = p.Q_PAD[1]
                r[18], r[19:21] = 80, struct.pack('<H', 102)
                self.queue.append(bytes(r))
            return len(pkt)
        cmd, sub, n, crc, total, off = struct.unpack_from('<HHHHII', pkt, 2)
        data = pkt[18:18 + n]
        if cmd == p.CMD_READ:
            self.answer(cmd, bytes(self.ram[off:off + n]), offset=off)
        elif cmd == p.CMD_WRITE:
            assert crc == p.crc16(data)
            if self.keep_writes:
                self.ram[off:off + n] = data
            self.answer(cmd, length=n, offset=off)
        elif cmd == p.CMD_COMMIT:
            assert sub == p.COMMIT_KEY
            self.flash = bytes(self.ram)
            self.answer(cmd)
        elif cmd == p.CMD_GET_THEME:
            self.answer(cmd, bytes([self.theme]))
        elif cmd == p.CMD_SET_THEME:
            self.theme = sub
            self.answer(cmd)
        else:
            self.answer(cmd)
        return len(pkt)

    def commands(self):
        return [struct.unpack_from('<H', s, 2)[0] for s in self.sent
                if not s.startswith(p.Q_INFO[0]) and not s.startswith(p.Q_PAD[0])]


class FramingTests(unittest.TestCase):
    def test_crc_is_modbus(self):
        self.assertEqual(p.crc16(b'123456789'), 0x4B37)

    def test_a_request_frame(self):
        f = p.frame(p.CMD_READ, total=p.RECORD_SIZE, offset=45, length=20)
        self.assertEqual(len(f), p.REPORT_SIZE)
        self.assertEqual(f[:2], b'\x81\x04')
        self.assertEqual(struct.unpack_from('<HHHHII', f, 2),
                         (p.CMD_READ, 0, 20, p.crc16(bytes(20)), p.RECORD_SIZE, 45))

    def test_commands_off_the_allowlist_are_refused(self):
        for cmd in (0x102, 0x103, 0x104, 0x0120, 0x99):     # macro flash, pairing, unknown
            with self.subTest(cmd=hex(cmd)), self.assertRaises(p.ProtocolError):
                p.frame(cmd)


class RecordTests(unittest.TestCase):
    def test_a_new_profile_sends_every_button_as_itself(self):
        r = c.Record(erased_record())
        r.create_slot(1, 'Game')
        s = r.slot(1)
        self.assertTrue(s['enabled'])
        self.assertEqual(s['name'], 'Game')
        for b in ('A', 'B', 'X', 'Y', 'LB', 'Home', 'Up'):
            self.assertEqual(s['mapping'][b], b)
        self.assertEqual(s['mapping']['Star'], 'Menu')
        self.assertTrue(all(s['mapping'][b] == 'None' for b in c.EXTRA_BUTTONS))
        self.assertEqual(s['gyro']['output'], c.GYRO_OFF)
        self.assertFalse(r.enabled(0) or r.enabled(2))

    def test_combos_and_unknown_codes_round_trip(self):
        r = c.Record(erased_record())
        r.create_slot(0, 'x')
        r.set_slot(0, {'mapping': {'PR': 'B+A', 'PL': '0x00800001'}})
        again = c.Record(bytes(r)).slot(0)['mapping']
        self.assertEqual(again['PR'], 'A+B')
        self.assertEqual(again['PL'], '0x00800001')
        with self.assertRaises(c.RecordError):
            r.set_slot(0, {'mapping': {'PR': 'A+Home'}})

    def test_unknown_feature_bits_are_kept(self):
        r = c.Record(erased_record())
        r.create_slot(0, 'x')
        off = 200 + 4
        struct.pack_into('<I', r.raw, off, 0x40000 | c.FEATURES['swap_sticks'])
        r.set_slot(0, {'features': {'swap_sticks': False, 'invert_rs_y': True}})
        self.assertEqual(struct.unpack_from('<I', r.raw, off)[0], 0x40000 | c.FEATURES['invert_rs_y'])

    def test_only_the_slot_written_changes(self):
        r = c.Record(erased_record())
        r.create_slot(0, 'a')
        r.create_slot(2, 'c')
        before = bytes(r)
        r.set_slot(2, {'sticks': {'left_start': 30}, 'gyro': {'output': c.GYRO_RIGHT_STICK, 'key': 'LT'}})
        diff = [i for i in range(len(before)) if before[i] != r.raw[i]]
        offs = c.Record._offsets(2)
        self.assertTrue(all(i in (offs['sticks'] + 4,) or offs['gyro'] <= i < offs['gyro'] + 12
                            for i in diff), diff)
        g = r.slot(2)['gyro']
        self.assertEqual((g['output'], g['key']), (c.GYRO_RIGHT_STICK, 'LT'))

    def test_profiles_must_exist_to_be_edited_or_activated(self):
        r = c.Record(erased_record())
        with self.assertRaises(c.RecordError):
            r.set_slot(0, {'name': 'x'})
        with self.assertRaises(c.RecordError):
            r.cur_slot = 0
        r.create_slot(0, 'x')
        r.cur_slot = 0
        r.delete_slot(0)
        self.assertEqual((r.enabled(0), r.cur_slot), (False, c.DEFAULT_SLOT))


class PadTests(unittest.TestCase):
    def setUp(self):
        self.pads = {}
        patches = {
            'os.open': lambda path, flags: path,
            'os.write': lambda fd, pkt: self.pads[fd].write(pkt),
            'os.read': lambda fd, n: self.pads[fd].queue.pop(0),
            'os.close': lambda fd: None,
            'select.select': lambda r, w, x, t=None: ([f for f in r if f in self.pads and self.pads[f].queue],
                                                     [], []),
        }
        for target, new in patches.items():
            pt = mock.patch(target, new)
            pt.start()
            self.addCleanup(pt.stop)
        pt = mock.patch.object(p, 'find_nodes', lambda: [(n, None) for n in self.pads])
        pt.start()
        self.addCleanup(pt.stop)

    def pad(self, node='/dev/hidraw4', **kw):
        self.pads[node] = FakePad(**kw)
        return self.pads[node]

    def test_the_pad_behind_the_receiver_is_identified(self):
        self.pad()
        with p.open_pad(timeout=0.01) as u:
            self.assertEqual(u.info['firmware'], '1.02')
            self.assertEqual(u.info['receiver_firmware'], '1.01')
            self.assertEqual(u.info['battery'], 80)

    def test_nothing_is_written_to_another_device_or_an_empty_receiver(self):
        for kw, err in (({'device': 0x6007}, p.NotAnUltimate2), ({'pad_on': False}, p.NoReply)):
            with self.subTest(**kw):
                pad = self.pad(**kw)
                with self.assertRaises(err):
                    p.open_pad(timeout=0.01)
                self.assertFalse(set(pad.commands()) & set(p.WRITES))

    def test_writes_wait_for_the_identity(self):
        self.pad()
        u = p.Ultimate2('/dev/hidraw4', timeout=0.01)
        with self.assertRaises(p.ProtocolError):
            u.set_theme(5)

    def test_a_profile_is_written_checked_and_saved(self):
        pad = self.pad()
        with p.open_pad(timeout=0.01) as u:
            old = u.read_record()
            r = c.Record(old)
            r.create_slot(0, 'x')
            r.cur_slot = 0
            got = u.write_record(bytes(r), old)
        self.assertEqual(got, bytes(r))
        self.assertEqual(pad.flash, bytes(r))
        self.assertIn(p.CMD_COMMIT, pad.commands())

    def test_a_write_the_pad_did_not_keep_is_never_saved(self):
        pad = self.pad(keep_writes=False)
        with p.open_pad(timeout=0.01) as u:
            old = u.read_record()
            r = c.Record(old)
            r.create_slot(0, 'x')
            with self.assertRaises(p.ProtocolError):
                u.write_record(bytes(r), old)
        self.assertNotIn(p.CMD_COMMIT, pad.commands())
        self.assertEqual(pad.commands()[-1], p.CMD_REPORTS)     # input reports back on

    def test_light_theme(self):
        pad = self.pad()
        with p.open_pad(timeout=0.01) as u:
            u.set_theme(4)
            self.assertEqual(u.get_theme(), 4)
            with self.assertRaises(p.ProtocolError):
                u.set_theme(9)
        self.assertEqual(pad.theme, 4)


class DiscoveryTests(unittest.TestCase):
    def test_only_the_vendor_channel_of_310b_is_taken(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        usb = os.path.join(root, 'devices/usb1/1-1')

        def node(name, hid_id, desc, iface):
            dev = os.path.join(usb, f'1-1:1.{iface}', name)
            os.makedirs(dev)
            Path(dev, 'uevent').write_text(f'HID_ID={hid_id}\n')
            Path(dev, 'report_descriptor').write_bytes(desc)
            link = os.path.join(root, 'class/hidraw', name)
            os.makedirs(link)
            os.symlink(dev, link + '/device')

        node('hidraw3', '0003:00002DC8:0000310B', b'\x05\x01\x09\x06', 1)       # keyboard
        node('hidraw4', '0003:00002DC8:0000310B', b'\x06\x7a\xff\x09\x01', 2)   # vendor
        node('hidraw6', '0003:00002DC8:00006013', b'\x06\xa0\xff\x09\x01', 0)   # pad on a dock
        js = os.path.join(usb, '1-1:1.0/input/input20/js0')
        os.makedirs(js)
        os.makedirs(os.path.join(root, 'class/input/js0'))
        os.symlink(js, os.path.join(root, 'class/input/js0/device'))
        self.assertEqual(p.find_nodes(root, '/dev'), [('/dev/hidraw4', '/dev/input/js0')])


if __name__ == '__main__':
    unittest.main()
