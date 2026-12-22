"""Second write test for a Razer Basilisk V3 Pro: SAVED settings, in an empty slot.

The mouse has 5 profile slots; usually only some are in use. This test:

  1. creates a new profile in the first EMPTY slot (2-5),
  2. copies profile 1's buttons, DPI and brightness into it, then changes two
     things so it's easy to tell apart: DPI 1600 and the front side button
     typing "a",
  3. asks you to switch to it with the mouse's profile button, try it, and
     switch back,
  4. asks you to turn the mouse off and on, then checks the slot kept its
     settings (that they really were saved),
  5. deletes the test slot again, so the mouse ends up as it started.

Profile 1 and any other slot in use are never written: the link refuses any
write that isn't for the test slot, and any command not on its list.

Run with Deadband closed:   sudo python3 vendors/razer/slot_test.py
It saves what it did to razer-slot-test.txt in the current folder.
"""

import os
import sys

try:
    from . import live_test, models, probe, protocol
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import live_test
    import models
    import probe
    import protocol

CMD_NEW, CMD_DELETE = 0x0502, 0x0503
CMD_DPI, CMD_BRIGHT, CMD_BUTTON = 0x0405, 0x0f04, 0x020c
FRONT_SIDE = 0x05


class SlotOnlyLink(protocol.Link):
    """Writes allowed only for one slot: create/delete it, and DPI /
    brightness / buttons inside it."""

    def __init__(self, dev, txn, slot):
        super().__init__(dev, txn=txn, allow_writes=True)
        if slot not in (2, 3, 4, 5):
            raise ValueError(f'test slot must be 2-5, not {slot}')
        self.slot = slot

    def ask(self, cmd, args=b'', size=None, polls=15):
        if not protocol.is_read(cmd):
            if cmd not in (CMD_NEW, CMD_DELETE, CMD_DPI, CMD_BRIGHT, CMD_BUTTON):
                raise protocol.WriteRefused(f'{cmd:04x} is not part of this test')
            if not args or args[0] != self.slot:
                raise protocol.WriteRefused(
                    f'{cmd:04x} would write profile {args[:1].hex()}, not test slot {self.slot}')
        return super().ask(cmd, args, size, polls)


class SlotSession(live_test.Session):
    def __init__(self, link, log, answer=input, buttons=None):
        super().__init__(link, log, answer)
        self.buttons = list(buttons or models.BUTTONS)

    def profiles(self):
        count = self.link.ask(0x0580, size=1)[0]
        lst = self.link.ask(0x0581, size=1 + count)
        return [x for x in lst[1:1 + count]]

    def full(self, p):
        """Everything this test writes, for one profile."""
        return {'dpi': self.dpi(p),
                'bright': {r: self.brightness(p, r) for r in models.LED_REGIONS},
                'buttons': {(b, layer): bytes(self.link.ask(0x028c, bytes([p, b, layer]), 10)[3:10])
                            for b in self.buttons for layer in (0, 1)}}

    def full_when_awake(self, p, tries=8):
        """full(), waiting for the mouse to reconnect after a power cycle."""
        for i in range(tries):
            try:
                return self.full(p)
            except (protocol.RazerError, OSError):
                if i == tries - 1:
                    raise
                self.link._sleep(1.0)

    def write(self, p, cfg):
        self.link.ask(CMD_DPI, bytes([p]) + cfg['dpi'][0].to_bytes(2, 'big')
                      + cfg['dpi'][1].to_bytes(2, 'big') + b'\0\0', 7)
        for r, v in cfg['bright'].items():
            self.link.ask(CMD_BRIGHT, bytes([p, r, v]), 3)
        for (b, layer), rec in cfg['buttons'].items():
            self.link.ask(CMD_BUTTON, bytes([p, b, layer]) + rec, 10)

    def run(self):
        results = {}
        slot = self.link.slot
        before = self.profiles()
        self.say(f'profiles in use: {before}; test slot: {slot}')
        if slot in before:
            self.say('the test slot is already in use; stopping without changing anything')
            return {'slot_was_empty': False}
        p1_before = self.full(1)
        live_before = self.full(models.PROFILE_DIRECT)
        target = dict(p1_before)
        target['dpi'] = (1600, 1600)
        target['buttons'] = dict(p1_before['buttons'])
        target['buttons'][(FRONT_SIDE, 0)] = live_test.TYPE_A
        created = False
        try:
            self.say(f'\n--- Step 1: create profile {slot} ---')
            self.link.ask(CMD_NEW, bytes([slot]), 1)
            created = True
            now = self.profiles()
            self.say(f'profiles in use now: {now}')
            results['created'] = slot in now
            fresh = self.full(slot)
            self.say(f'a new profile starts with: DPI {fresh["dpi"]}, brightness {fresh["bright"]}, '
                     f'front side button {fresh["buttons"][(FRONT_SIDE, 0)].hex(" ")}')

            self.say(f'\n--- Step 2: fill profile {slot} (copy of profile 1, DPI 1600, front button types a) ---')
            self.write(slot, target)
            got = self.full(slot)
            results['readback'] = got == target
            self.say('read back: ' + ('matches' if got == target else f'DIFFERS: {got}'))

            self.say('\n--- Step 3: try it ---')
            results['switched_to'] = self.ask_user(
                f'Press the button on the BOTTOM of the mouse until it is on profile {slot} '
                f'(the mouse lights up in that profile\'s colour; {models.PROFILE_NAMES[slot]}). '
                'Is the pointer FASTER now?')
            live = self.full(models.PROFILE_DIRECT)
            follows = live['dpi'] == target['dpi']
            self.say(f'note: live settings now show DPI {live["dpi"]} '
                     f'({"they follow the active profile" if follows else "they did not follow the switch"})')
            results['button_felt'] = self.ask_user(
                'Press the FRONT side button a couple of times. Did it type the letter a here?')

            self.say('\n--- Step 4: is it really saved? ---')
            self.ask_user('Turn the mouse OFF with the switch underneath, wait 5 seconds, turn it back ON '
                          'and move it a little. Done?')
            got = self.full_when_awake(slot)
            results['kept_after_power_off'] = got == target
            self.say('after power-off: ' + ('profile kept its settings' if got == target else f'DIFFERS: {got}'))

            results['back_on_1'] = self.ask_user(
                'Press the BOTTOM button until it is back on profile 1 (white). '
                'Is the pointer back to normal and the front side button back to "forward"?')
        finally:
            if created:
                try:
                    self.link.ask(CMD_DELETE, bytes([slot]), 1)
                    after = self.profiles()
                    results['deleted'] = after == before
                    self.say(f'\ndeleted the test profile: profiles in use now {after}')
                except Exception as e:
                    results['deleted'] = False
                    self.say(f'\ncould not delete test profile {slot} ({e!r}); it is harmless, '
                             'and running this test again will try once more')
        results['profile1_untouched'] = self.full(1) == p1_before
        self.say(f'saved profile 1 untouched: {results["profile1_untouched"]}')
        live_after = self.full(models.PROFILE_DIRECT)
        if live_after != live_before:
            self.say(f'note: live settings differ from the start ({live_after["dpi"]}); '
                     'pressing the bottom button to profile 1 or turning the mouse off and on fixes that')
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
    try:
        reader = protocol.Link(dev, txn=link.txn)
        count = reader.ask(0x0580, size=1)[0]
        used = list(reader.ask(0x0581, size=1 + count)[1:1 + count])
        free = [s for s in (2, 3, 4, 5) if s not in used]
        if not free:
            print(f'All profile slots are in use ({used}); this test needs an empty one. Nothing was changed.')
            return 1
        print(f'This test makes a temporary profile in empty slot {free[0]} and deletes it again at the end.')
        print('Profile 1 and your other profiles are not written.\n')
        SlotSession(SlotOnlyLink(dev, link.txn, free[0]), log).run()
    finally:
        dev.close()
        path = os.path.abspath('razer-slot-test.txt')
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
