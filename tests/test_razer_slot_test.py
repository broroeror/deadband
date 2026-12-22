"""The Razer saved-slot test: only the empty test slot is created, written and deleted."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vendors.razer import models, protocol, slot_test
from tests.test_razer_live_test import StatefulMouse


class ProfileMouse(StatefulMouse):
    def __init__(self, used=(1,)):
        super().__init__()
        self.used = list(used)
        self.btn.update({(p, b, 1): r for (p, b), r in list(self.btn.items())})
        self.btn = {(k if len(k) == 3 else (k[0], k[1], 0)): v for k, v in self.btn.items()}
        self.active = 1

    def send_feature_report(self, buf):
        f = bytearray(buf[1:])
        cmd, a = f[6] << 8 | f[7], bytes(f[8:8 + f[5]])
        if cmd in (0x020c, 0x028c):
            self.sent.append((cmd, a))
            key = (a[0], a[1], a[2])
            if cmd == 0x020c:
                self.btn[key] = a[3:10]
            else:
                f[11:18] = self.btn[key]
        elif cmd == 0x0580:
            self.sent.append((cmd, a)); f[8] = len(self.used)
        elif cmd == 0x0581:
            self.sent.append((cmd, a)); f[8:9 + len(self.used)] = bytes([5] + self.used)
        elif cmd == 0x0502:
            self.sent.append((cmd, a)); self.used.append(a[0])
        elif cmd == 0x0503:
            self.sent.append((cmd, a)); self.used.remove(a[0])
        else:
            return super().send_feature_report(buf)
        f[0] = protocol.STATUS_OK
        f[88] = protocol.checksum(f)
        self.reply = [0] + list(f)


def run(mouse, answers, slot=2):
    it = iter(answers)
    link = slot_test.SlotOnlyLink(mouse, 0x1f, slot)
    link._sleep = lambda s: None
    return slot_test.SlotSession(link, [], answer=lambda q: next(it)).run()


class SlotTest(unittest.TestCase):
    def test_pass_and_cleanup(self):
        m = ProfileMouse()
        p1 = {k: v for k, v in m.btn.items() if k[0] == 1}
        res = run(m, ['y', 'aay', 'y', 'y'])
        self.assertTrue(all(res.values()), res)
        self.assertEqual(m.used, [1])
        writes = [(c, a) for c, a in m.sent if not protocol.is_read(c)]
        self.assertTrue(all(a[0] == 2 for _, a in writes))
        self.assertEqual({k: v for k, v in m.btn.items() if k[0] == 1}, p1)
        self.assertEqual(m.dpi[1], (850, 850))

    def test_refuses_profile_1_and_live(self):
        link = slot_test.SlotOnlyLink(ProfileMouse(), 0x1f, 3)
        for p in (0, 1, 2):
            with self.assertRaises(protocol.WriteRefused):
                link.ask(0x0405, bytes([p, 6, 0x40, 6, 0x40, 0, 0]), 7)
        with self.assertRaises(protocol.WriteRefused):
            link.ask(0x0503, bytes([1]), 1)
        with self.assertRaises(ValueError):
            slot_test.SlotOnlyLink(ProfileMouse(), 0x1f, 1)

    def test_stops_if_slot_in_use(self):
        m = ProfileMouse(used=(1, 2))
        res = run(m, [])
        self.assertEqual(res, {'slot_was_empty': False})
        self.assertFalse([c for c, _ in m.sent if not protocol.is_read(c)])

    def test_deletes_even_if_interrupted(self):
        m = ProfileMouse()

        def boom(q):
            raise KeyboardInterrupt
        link = slot_test.SlotOnlyLink(m, 0x1f, 2)
        link._sleep = lambda s: None
        with self.assertRaises(KeyboardInterrupt):
            slot_test.SlotSession(link, [], answer=boom).run()
        self.assertEqual(m.used, [1])


if __name__ == '__main__':
    unittest.main()
