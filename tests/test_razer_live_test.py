"""The Razer live-settings test: writes only live profile 0, restores everything."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vendors.razer import live_test, models, protocol


class StatefulMouse:
    """Keeps DPI, brightness and button records per profile; records every command."""

    def __init__(self):
        self.dpi = {p: (850, 850) for p in range(6)}
        self.bright = {(p, r): 84 for p in range(6) for r in models.LED_REGIONS}
        self.btn = {(p, b): bytes([1, 1, b, 0, 0, 0, 0]) for p in range(6) for b in models.BUTTONS}
        self.sent = []

    def send_feature_report(self, buf):
        f = bytearray(buf[1:])
        cmd, a = f[6] << 8 | f[7], f[8:8 + f[5]]
        self.sent.append((cmd, bytes(a)))
        p = a[0] if a else None
        if cmd == 0x0405:
            self.dpi[p] = (int.from_bytes(a[1:3], 'big'), int.from_bytes(a[3:5], 'big'))
        elif cmd == 0x0485:
            x, y = self.dpi[p]
            f[9:13] = x.to_bytes(2, 'big') + y.to_bytes(2, 'big')
        elif cmd == 0x0f04:
            self.bright[(p, a[1])] = a[2]
        elif cmd == 0x0f84:
            f[10] = self.bright[(p, a[1])]
        elif cmd == 0x020c:
            self.btn[(p, a[1])] = bytes(a[3:10])
        elif cmd == 0x028c:
            f[11:18] = self.btn[(p, a[1])]
        f[0] = protocol.STATUS_OK
        f[88] = protocol.checksum(f)
        self.reply = [0] + list(f)

    def get_feature_report(self, rid, n):
        return self.reply


def session(mouse, answers):
    it = iter(answers)
    link = live_test.LiveOnlyLink(mouse, 0x1f)
    link._sleep = lambda s: None
    return live_test.Session(link, [], answer=lambda q: next(it))


class LiveTest(unittest.TestCase):
    def test_pass_writes_only_live_and_restores(self):
        m = StatefulMouse()
        before = (dict(m.dpi), dict(m.bright), dict(m.btn))
        res = session(m, ['y', 'y', 'y', 'y', 'aaay', 'y']).run()   # 'aaa' typed by the remapped button
        self.assertTrue(all(res.values()), res)
        writes = [(c, a) for c, a in m.sent if not protocol.is_read(c)]
        self.assertTrue(writes)
        self.assertTrue(all(a[0] == 0 for _, a in writes))
        self.assertTrue(all(c in live_test.ALLOWED_WRITES for c, _ in writes))
        self.assertEqual((m.dpi, m.bright, m.btn), before)

    def test_user_saying_no_is_reported(self):
        res = session(StatefulMouse(), ['n', 'y', 'y', 'y', 'y', 'y']).run()
        self.assertFalse(res['dpi_felt'])
        self.assertTrue(res['live_restored'])

    def test_link_refuses_saved_profiles_and_other_commands(self):
        link = live_test.LiveOnlyLink(StatefulMouse(), 0x1f)
        with self.assertRaises(protocol.WriteRefused):
            link.ask(0x0405, bytes([1, 6, 0x40, 6, 0x40, 0, 0]), 7)
        with self.assertRaises(protocol.WriteRefused):
            link.ask(0x0004, bytes([0, 3]), 2)          # device mode
        with self.assertRaises(protocol.WriteRefused):
            link.ask(0x0502, bytes([0]), 1)             # new profile

    def test_restores_even_if_interrupted(self):
        m = StatefulMouse()
        before = dict(m.dpi)

        def answer(q):
            raise KeyboardInterrupt
        link = live_test.LiveOnlyLink(m, 0x1f)
        link._sleep = lambda s: None
        with self.assertRaises(KeyboardInterrupt):
            live_test.Session(link, [], answer=answer).run()
        self.assertEqual(m.dpi, before)


if __name__ == '__main__':
    unittest.main()
