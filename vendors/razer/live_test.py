"""First write test for a Razer Basilisk V3 Pro: LIVE settings only.

Razer mice have a "live" profile (number 0): settings written there take
effect at once but are not stored, so they vanish when the mouse powers off.
This test changes three things there, one at a time, asks you whether you
noticed, and puts each one back:

  1. pointer speed (DPI)      -> 1600, then back
  2. lighting brightness      -> full, then back
  3. the FRONT side button    -> types the letter "a", then back

It then checks that the saved profile 1 was not touched. It never writes to
profiles 1-5: the link below refuses any write whose profile byte isn't 0,
and any command that isn't one of these three. If anything goes wrong,
switching the mouse off and on again restores it from its saved profile.

Run with Deadband closed:   sudo python3 vendors/razer/live_test.py
It saves what it did to razer-live-test.txt in the current folder.
"""

import os
import sys

try:
    from . import models, probe, protocol
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import models
    import probe
    import protocol

LIVE = 0
CMD_DPI, CMD_BRIGHT, CMD_BUTTON = 0x0405, 0x0f04, 0x020c
ALLOWED_WRITES = {CMD_DPI, CMD_BRIGHT, CMD_BUTTON}
FRONT_SIDE = 0x05
TYPE_A = bytes([0x02, 0x02, 0x00, 0x04, 0, 0, 0])    # keyboard key, no modifiers, HID 0x04 = "a"


class LiveOnlyLink(protocol.Link):
    """Writes allowed only for the three commands above, and only to profile 0."""

    def __init__(self, dev, txn):
        super().__init__(dev, txn=txn, allow_writes=True)

    def ask(self, cmd, args=b'', size=None, polls=15):
        if not protocol.is_read(cmd):
            if cmd not in ALLOWED_WRITES:
                raise protocol.WriteRefused(f'{cmd:04x} is not part of this test')
            if not args or args[0] != LIVE:
                raise protocol.WriteRefused(f'{cmd:04x} would write profile {args[:1].hex()}, not live')
        return super().ask(cmd, args, size, polls)


class Session:
    def __init__(self, link, log, answer=input):
        self.link = link
        self.log = log
        self.answer = answer

    def say(self, text=''):
        print(text, flush=True)
        self.log.append(text)

    def ask_user(self, question):
        while True:
            # the button test types 'a' into this same prompt: ignore those
            a = self.answer(f'{question} [y/n] ').strip().lower().lstrip('a ')
            if a in ('y', 'n'):
                self.log.append(f'{question} -> {a}')
                return a == 'y'

    # --- reads -----------------------------------------------------------
    def dpi(self, p):
        r = self.link.ask(0x0485, bytes([p]), 7)
        return int.from_bytes(r[1:3], 'big'), int.from_bytes(r[3:5], 'big')

    def brightness(self, p, region):
        return self.link.ask(0x0f84, bytes([p, region]), 3)[2]

    def button(self, p, btn):
        return bytes(self.link.ask(0x028c, bytes([p, btn, 0]), 10)[3:10])

    def snapshot(self, p):
        return {'dpi': self.dpi(p),
                'bright': {r: self.brightness(p, r) for r in models.LED_REGIONS},
                'front': self.button(p, FRONT_SIDE)}

    # --- live writes -----------------------------------------------------
    def set_dpi(self, xy):
        self.link.ask(CMD_DPI, bytes([LIVE]) + xy[0].to_bytes(2, 'big') + xy[1].to_bytes(2, 'big') + b'\0\0', 7)

    def set_bright(self, region, value):
        self.link.ask(CMD_BRIGHT, bytes([LIVE, region, value]), 3)

    def set_button(self, btn, rec):
        self.link.ask(CMD_BUTTON, bytes([LIVE, btn, 0]) + bytes(rec), 10)

    def restore(self, orig):
        self.set_dpi(orig['dpi'])
        for r, v in orig['bright'].items():
            self.set_bright(r, v)
        self.set_button(FRONT_SIDE, orig['front'])

    def run(self):
        results = {}
        saved_before = self.snapshot(1)
        orig = self.snapshot(LIVE)
        self.say(f'live now: DPI {orig["dpi"]}, brightness {orig["bright"]}, '
                 f'front side button {models.describe_function(orig["front"])} ({orig["front"].hex(" ")})')
        self.say(f'profile 1 now: DPI {saved_before["dpi"]}, brightness {saved_before["bright"]}, '
                 f'front side button {saved_before["front"].hex(" ")}')
        try:
            # 1. DPI
            self.say('\n--- Test 1: pointer speed ---')
            self.set_dpi((1600, 1600))
            got = self.dpi(LIVE)
            self.say(f'wrote DPI 1600 x 1600, mouse reports {got}')
            results['dpi_readback'] = got == (1600, 1600)
            results['dpi_felt'] = self.ask_user('Move the mouse around. Is the pointer clearly FASTER than before?')
            self.set_dpi(orig['dpi'])
            self.say(f'put DPI back: mouse reports {self.dpi(LIVE)}')
            results['dpi_back'] = self.ask_user('Is the pointer back to its normal speed?')

            # 2. brightness
            self.say('\n--- Test 2: lighting brightness ---')
            for r in models.LED_REGIONS:
                self.set_bright(r, 255)
            got = {r: self.brightness(LIVE, r) for r in models.LED_REGIONS}
            self.say(f'wrote brightness 255 to every zone, mouse reports {got}')
            results['bright_readback'] = all(v == 255 for v in got.values())
            results['bright_felt'] = self.ask_user('Look at the mouse. Is the lighting clearly BRIGHTER?')
            for r, v in orig['bright'].items():
                self.set_bright(r, v)
            self.say(f'put brightness back: mouse reports '
                     f'{ {r: self.brightness(LIVE, r) for r in models.LED_REGIONS} }')
            results['bright_back'] = self.ask_user('Is the lighting back to how it was?')

            # 3. a button
            self.say('\n--- Test 3: front side button ---')
            self.set_button(FRONT_SIDE, TYPE_A)
            got = self.button(LIVE, FRONT_SIDE)
            self.say(f'wrote "type a" ({TYPE_A.hex(" ")}), mouse reports {got.hex(" ")} '
                     f'= {models.describe_function(got)}')
            results['button_readback'] = got == TYPE_A
            results['button_felt'] = self.ask_user(
                'Press the FRONT side button (the side button nearer the front of the mouse) a '
                'couple of times. Did it type the letter a here?')
            self.set_button(FRONT_SIDE, orig['front'])
            got = self.button(LIVE, FRONT_SIDE)
            self.say(f'put the button back: mouse reports {got.hex(" ")}')
            results['button_back'] = self.ask_user(
                'Press the front side button again. Does it NOT type anything now?')
        finally:
            try:
                self.restore(orig)
                after = self.snapshot(LIVE)
                results['live_restored'] = after == orig
                self.say(f'\nlive settings after the test: {"same as before" if after == orig else after}')
            except Exception as e:
                results['live_restored'] = False
                self.say(f'\ncould not confirm the live settings were put back ({e!r}); '
                         'switch the mouse off and on again to be sure')
        saved_after = self.snapshot(1)
        results['profile1_untouched'] = saved_after == saved_before
        self.say(f'saved profile 1 untouched: {results["profile1_untouched"]}')
        ok = all(results.values())
        self.say('\nRESULTS: ' + ', '.join(f'{k}={"yes" if v else "NO"}' for k, v in results.items()))
        self.say(f'RESULT: {"PASS" if ok else "CHECK"}')
        return results


def main():
    log = []
    infos = probe.find_interfaces()
    if not infos:
        print('No Basilisk V3 Pro found. Is the dongle plugged in and the mouse switched on?')
        return 1
    dev = link = None
    for info in infos:
        dev, link, fw = probe._connect(info)
        if dev is not None:
            log.append(f'{models.describe(info["product_id"])} on interface '
                       f'{info.get("interface_number")}, firmware {fw.hex(" ")}')
            break
    if dev is None:
        print('The mouse did not answer. Close Deadband (and anything else using the mouse) and try again.')
        return 1
    print('This test changes the mouse\'s LIVE settings only and puts each one back.')
    print('Your saved profiles are not written. Switching the mouse off and on also resets everything.\n')
    try:
        Session(LiveOnlyLink(dev, link.txn), log).run()
    finally:
        dev.close()
        path = os.path.abspath('razer-live-test.txt')
        with open(path, 'w') as f:
            f.write('\n'.join(log) + '\n')
        uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
        if uid and gid:
            try:
                os.chown(path, int(uid), int(gid))
            except OSError:
                pass
        print(f'\nSaved to {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
