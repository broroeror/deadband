"""
Macros on the Glorious Model D Wireless.
========================================
A macro is stored in a numbered slot in the mouse's macro memory and played by
a button whose function record points at that slot. Format as documented by
MausMakro (MIT, https://github.com/dr89mh/MausMakro), checked on a Model D:

  clear slot      class 04 cmd 02  [id_hi id_lo]
  set length      class 04 cmd 01  [id_hi id_lo 00 00 len_hi len_lo]
  data piece      class 04 cmd 03  [id_hi id_lo 00 00 off_hi off_lo 33 <51 bytes>]
  reads           cmd | 0x80, same arguments. An empty slot answers "failed".

  button record   play once 10 03 id_hi id_lo 01 / while held 11 02 id 00 /
                  toggle 12 02 id 00

The data is a list of two-byte events:
  01 mask     mouse buttons held (1 left, 2 right, 4 middle, 8 back, 16 forward)
  02 / 03 u   key down / up (HID usage)
  09 / 0a b   modifier down / up (HID modifier bit: 1 Ctrl, 2 Shift, 4 Alt, 8 Win)
  20 ms       pause 1-255 ms

Like Glorious's own app, two events always have a pause between them (1 ms
if nothing longer), long pauses are cut into pieces of at most 250 ms, and the
held mouse buttons are sent again between pieces.

The editor's steps (shared with the G502 X's Macros tab) are
{'t': 'key', 'combo', 'hold', 'delay'}, {'t': 'click', 'button' 1-5, 'hold',
'delay'} and {'t': 'text', 'text', 'delay'}. This mouse has no scroll or media
events in macros.
"""

import os
import sys

_VENDORS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.dirname(_VENDORS), os.path.join(_VENDORS, 'logitech')):
    if _p not in sys.path:                     # the repo (run as a script), and logitech/
        sys.path.append(_p)                    # macros.py's siblings it imports by name
from vendors.logitech import macros as keymap  # noqa: E402  (key names, combos, US text layout)

MOUSE, KEY_DOWN, KEY_UP, MOD_DOWN, MOD_UP, PAUSE = 0x01, 0x02, 0x03, 0x09, 0x0a, 0x20
MAX_PAUSE = 250
MIN_TAP = 10                   # ms a key or click is held at least
MAX_BYTES = 1000               # longest macro checked on the mouse
PIECE = 51                     # data bytes per write/read piece
MODES = ('once', 'hold', 'toggle')
_MODE_CODES = {'once': (0x10, 0x03, 0x01), 'hold': (0x11, 0x02, 0x00), 'toggle': (0x12, 0x02, 0x00)}
_MODE_BY_CODE = {v[0]: k for k, v in _MODE_CODES.items()}
_MOD_BITS = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80)


def slot_for(profile, button):
    """Deadband's own slot for a profile's button. Other apps (MausMakro uses
    1-4, shared by every profile) are never written or cleared by Deadband."""
    return 32 * int(profile) + int(button)


def is_ours(slot):
    return slot >= 32 and slot % 32 != 0


def button_record(mode, slot):
    """The 7-byte function record that plays `slot` in `mode`."""
    a, b, c = _MODE_CODES[mode]
    return bytes([a, b, slot >> 8, slot & 0xff, c, 0, 0])


def record_macro(rec):
    """A function record -> (mode, slot) if it plays a macro, else None."""
    rec = bytes(rec)
    if len(rec) >= 4 and rec[0] in _MODE_BY_CODE:
        return _MODE_BY_CODE[rec[0]], rec[2] << 8 | rec[3]
    return None


def _speed(mdef):
    sp = mdef.get('speed') if isinstance(mdef, dict) else None
    if sp in (None, ''):
        return 1.0
    try:
        sp = float(sp)
    except (TypeError, ValueError):
        raise ValueError('macro "speed" must be a number')
    if not 0.25 <= sp <= 4.0:
        raise ValueError(f'macro speed {sp}x is out of range (0.25x-4x)')
    return sp


def _ms(v, speed):
    ms = max(0, min(60000, int(v or 0)))
    return max(1, round(ms / speed)) if ms else 0


class _Builder:
    def __init__(self):
        self.out = bytearray()
        self.mask = 0
        self.after_event = False

    def event(self, op, value):
        if self.after_event:
            self.out += bytes([PAUSE, 1])
        self.out += bytes([op, value & 0xff])
        self.after_event = True

    def wait(self, ms):
        while ms > 0:
            chunk = min(MAX_PAUSE, ms)
            self.out += bytes([PAUSE, chunk])
            ms -= chunk
            self.after_event = False
            if ms > 0 and self.mask:
                self.out += bytes([MOUSE, self.mask])
                self.after_event = True

    def mods(self, op, mods):
        for bit in _MOD_BITS:
            if mods & bit:
                self.event(op, bit)

    def tap(self, usage, mods, hold):
        self.mods(MOD_DOWN, mods)
        self.event(KEY_DOWN, usage)
        self.wait(max(MIN_TAP, hold))
        self.event(KEY_UP, usage)
        self.mods(MOD_UP, mods)


def build(mdef):
    """The editor's macro {'steps', 'mode', 'speed'} -> event bytes. Raises
    ValueError for something this mouse can't play or a macro that's too long."""
    steps = mdef.get('steps', []) if isinstance(mdef, dict) else []
    mode = mdef.get('mode', 'once') if isinstance(mdef, dict) else 'once'
    if mode not in MODES:
        raise ValueError('this mouse plays a macro once, while held, or on/off')
    sp = _speed(mdef)
    b = _Builder()
    n = 0
    for s in steps:
        if not isinstance(s, dict):
            raise ValueError(f'bad macro step: {s!r}')
        t = s.get('t')
        try:
            if t == 'key':
                combo = s.get('combo')
                if not isinstance(combo, str) or not combo:
                    raise ValueError('key step needs a key')
                parts = [p.strip().lower() for p in combo.split('+') if p.strip()]
                if parts and all(p in keymap.MOD for p in parts):   # modifiers on their own
                    mods, usage = 0, None
                    for p in parts:
                        mods |= keymap.MOD[p]
                else:
                    mods, usage = keymap.parse_combo(combo)
                    if 0xE0 <= usage <= 0xE7:                 # a modifier given as the key
                        mods, usage = mods | (1 << (usage - 0xE0)), None
                if usage is None:
                    b.mods(MOD_DOWN, mods)
                    b.wait(max(MIN_TAP, _ms(s.get('hold'), sp)))
                    b.mods(MOD_UP, mods)
                else:
                    b.tap(usage, mods, _ms(s.get('hold'), sp))
            elif t == 'click':
                button = int(s.get('button', 1) or 1)
                if not 1 <= button <= 5:
                    raise ValueError(f'mouse button {button}')
                b.mask = 1 << (button - 1)
                b.event(MOUSE, b.mask)
                b.wait(max(MIN_TAP, _ms(s.get('hold'), sp)))
                b.mask = 0
                b.event(MOUSE, 0)
            elif t == 'text':
                text = s.get('text')
                if not text:
                    continue
                if not isinstance(text, str):
                    raise ValueError('text step needs text')
                for ch in text:
                    usage, shift = keymap.char_to_key(ch)
                    b.tap(usage, 0x02 if shift else 0, MIN_TAP)
            elif t in ('scroll', 'media'):
                raise ValueError(f'this mouse can\'t {"scroll" if t == "scroll" else "send media keys"} in a macro')
            else:
                raise ValueError(f'unknown macro step: {t!r}')
        except (KeyError, TypeError, AttributeError) as e:
            raise ValueError(f'bad macro step {t!r}: {e}')
        b.wait(_ms(s.get('delay'), sp))
        n += 1
    if n == 0:
        raise ValueError('macro has no steps')
    data = bytes(b.out)
    if len(data) > MAX_BYTES:
        raise ValueError(f'macro too long ({len(data)} bytes; this mouse takes up to {MAX_BYTES})')
    return data


_MOD_NAMES = {0x01: 'ctrl', 0x02: 'shift', 0x04: 'alt', 0x08: 'meta',
              0x10: 'ctrl', 0x20: 'shift', 0x40: 'alt', 0x80: 'meta'}
_USAGE_NAMES = {}
for _name, _u in getattr(keymap, '_NAMED', {}).items():
    _USAGE_NAMES.setdefault(_u, _name)
for _i in range(26):
    _USAGE_NAMES[0x04 + _i] = chr(ord('a') + _i)
for _i in range(9):
    _USAGE_NAMES[0x1E + _i] = str(_i + 1)
_USAGE_NAMES[0x27] = '0'


def _combo(mods, usage):
    name = _USAGE_NAMES.get(usage)
    if name is None:
        return None
    parts = []
    for bit in (0x01, 0x02, 0x04, 0x08):
        if mods & (bit | bit << 4):
            parts.append(_MOD_NAMES[bit])
    return '+'.join(parts + [name])


def decode(data, mode='once'):
    """Event bytes -> the editor's {'steps', 'mode'}, or None when they don't
    fit its step list (made by another app, say). Only returns steps that
    build() turns back into exactly the same bytes."""
    data = bytes(data)
    if len(data) % 2 or not data:
        return None
    ev = [(data[i], data[i + 1]) for i in range(0, len(data), 2)]
    n = len(ev)

    def pauses(j):
        total = 0
        while j < n and ev[j][0] == PAUSE:
            total += ev[j][1]
            j += 1
        return total, j

    def gap(j):
        """Step over the 1 ms pause build() puts between two events."""
        return j + 1 if j + 1 < n and ev[j] == (PAUSE, 1) and ev[j + 1][0] != PAUSE else j

    steps, i = [], 0
    while i < n:
        op, val = ev[i]
        if op in (MOD_DOWN, KEY_DOWN):
            mods = 0
            while i < n and ev[i][0] == MOD_DOWN:
                mods |= ev[i][1]
                i = gap(i + 1)
            if i < n and ev[i][0] == KEY_DOWN:
                usage = ev[i][1]
                hold, i = pauses(i + 1)
                if i >= n or ev[i] != (KEY_UP, usage):
                    return None
                i += 1
                combo = _combo(mods, usage)
            else:                                   # modifiers held on their own
                hold, i = pauses(i)
                combo = '+'.join(_MOD_NAMES[b] for b in (1, 2, 4, 8) if mods & b)
            ups = 0
            while i < n:
                j = gap(i)
                if j < n and ev[j][0] == MOD_UP:
                    ups |= ev[j][1]
                    i = j + 1
                else:
                    break
            if not combo or ups != mods:
                return None
            delay, i = pauses(i)
            steps.append({'t': 'key', 'combo': combo, 'hold': hold, 'delay': delay})
        elif op == MOUSE and val and not val & (val - 1) and val < 32:
            hold, j = 0, i + 1
            while j < n and (ev[j][0] == PAUSE or (ev[j] == (MOUSE, val) and hold)):
                if ev[j][0] == PAUSE:
                    hold += ev[j][1]
                j += 1
            if j >= n or ev[j] != (MOUSE, 0):
                return None
            delay, i = pauses(j + 1)
            steps.append({'t': 'click', 'button': val.bit_length(), 'hold': hold, 'delay': delay})
        else:
            return None                             # something the editor has no step for
    # a 1 ms delay is usually just the gap build() puts between events
    plain = [dict(s, delay=0 if s['delay'] == 1 else s['delay']) for s in steps]
    for candidate in (plain, steps):
        out = {'steps': candidate, 'mode': mode}
        try:
            if build(out) == data:
                return out
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- the mouse
def _id(slot):
    return bytes([slot >> 8, slot & 0xff])


def write_commands(slot, data):
    """(class, cmd, args) to store `data` in `slot`: clear, length, pieces."""
    data = bytes(data)
    out = [(0x04, 0x02, _id(slot)),
           (0x04, 0x01, _id(slot) + bytes([0, 0, len(data) >> 8, len(data) & 0xff]))]
    for off in range(0, len(data), PIECE):
        out.append((0x04, 0x03, _id(slot) + bytes([0, 0, off >> 8, off & 0xff, PIECE])
                    + data[off:off + PIECE].ljust(PIECE, b'\0')))
    return out


def clear_command(slot):
    return (0x04, 0x02, _id(slot))


def read_slot(link, slot):
    """The bytes stored in `slot`, or None for an empty slot (the mouse
    answers "failed" for those)."""
    try:
        ln = bytes(link.ask(0x04, 0x81, _id(slot) + bytes(4), size=6))
    except Exception as e:
        # by name: run as a script, protocol may be loaded under two module names
        names = [c.__name__ for c in type(e).__mro__]
        if 'GloriousError' in names and 'NoMouse' not in names:
            return None
        raise
    n = ln[4] << 8 | ln[5]
    out = b''
    for off in range(0, n, PIECE):
        d = bytes(link.ask(0x04, 0x83, _id(slot) + bytes([0, 0, off >> 8, off & 0xff, PIECE]), size=0x3a))
        out += d[7:7 + PIECE]
    return out[:n]
