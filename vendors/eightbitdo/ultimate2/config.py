"""
8BitDo Ultimate 2 Wireless -- the configuration record
======================================================
One RECORD_SIZE-byte record holds three profile slots plus a small header.
Offsets follow the 8bitdo-ultimate2-linux project's documentation (MIT,
Copyright (c) 2026 Miguel Sanz). Little endian, every section starts with its
own u32 flag and is only used by the pad while that flag is ENABLED.

Header: slot flags (3 x u32 at 0), crc (u32 at 12), gamepad mode (u16 at 16:
0 Switch, 1 Android, 3 XInput), active slot (u16 at 18; 3 = the built-in
default, no custom profile).

Record edits only touch the fields that change; bytes this module doesn't
know (macro records, feature bits it has no name for) are kept as read. The
crc field is left alone: the pad does not check it on partial writes.
"""
import math
import struct

from .protocol import RECORD_SIZE

ENABLED, DISABLED = 0x20200911, 0x20190000
SLOTS = 3
DEFAULT_SLOT = 3                       # cur_slot of the built-in profile
MODE_SWITCH, MODE_ANDROID, MODE_XINPUT = 0, 1, 3

# physical buttons, in the order of the mapping table. The four extra ones are
# the back paddles (PR, PL) and the small shoulder buttons (L4, R4); in XInput
# mode they have no code of their own and send what they are mapped to.
BUTTONS = ['A', 'B', 'X', 'Y', 'LB', 'RB', 'LT', 'RT', 'L3', 'R3', 'Select', 'Start', 'Star',
           'Home', 'Up', 'Down', 'Left', 'Right', 'PR', 'PL', 'L4', 'R4']
EXTRA_BUTTONS = ('PR', 'PL', 'L4', 'R4')

# what a button can send (one u32 code each)
OUTPUTS = {
    'None': 0, 'Start': 0x1, 'L3': 0x2, 'R3': 0x4, 'Select': 0x8, 'X': 0x10, 'Y': 0x20,
    'Right': 0x40, 'Left': 0x80, 'Down': 0x100, 'Up': 0x200, 'LB': 0x400, 'RB': 0x800,
    'B': 0x1000, 'A': 0x2000, 'LT': 0x4000, 'RT': 0x8000, 'Menu': 0x10000, 'Home': 0x20000,
    'Screenshot': 0x400000, 'TurboSingle': 0x800000, 'TurboAuto': 0x1000000,
    'P5': 0x100000, 'L4': 0x200000, 'PR': 0x2000000, 'PL': 0x4000000, 'R4': 0x40000000,
    'RS_Up': 0x08000001, 'RS_Down': 0x08000002, 'RS_Left': 0x08000004, 'RS_Right': 0x08000008,
    'LS_Up': 0x08000010, 'LS_Down': 0x08000020, 'LS_Left': 0x08000040, 'LS_Right': 0x08000080,
}
OUTPUT_NAMES = {v: k for k, v in OUTPUTS.items()}
# outputs that are single bits, so a button can send several at once ("A+B")
COMBINABLE = ('A', 'B', 'X', 'Y', 'LB', 'RB', 'LT', 'RT', 'L3', 'R3', 'Select', 'Start',
              'Up', 'Down', 'Left', 'Right')
GYRO_KEYS = ('LT', 'RT', 'LB', 'RB', 'L3', 'R3')
GYRO_HOLD, GYRO_TOGGLE = 1, 2
GYRO_OFF, GYRO_RIGHT_STICK, GYRO_LEFT_STICK = 0, 1, 2

FEATURES = {'invert_ls_x': 0x1, 'invert_ls_y': 0x2, 'invert_rs_x': 0x4, 'invert_rs_y': 0x8,
            'swap_sticks': 0x10, 'swap_triggers': 0x80, 'swap_ls_dpad': 0x100,
            'trigger_rumble': 0x8000}
KNOWN_FEATURES = sum(FEATURES.values())
LED_COUNT = 24                         # custom theme: one colour per LED of both stick rings


class RecordError(ValueError):
    pass


def output_code(name):
    """'A' -> 0x2000; 'A+B' -> 0x3000; '0x...' -> as is (codes with no name round-trip)."""
    if name in OUTPUTS:
        return OUTPUTS[name]
    if '+' in name:
        parts = name.split('+')
        if len(parts) > 4 or not all(x in COMBINABLE for x in parts):
            raise RecordError(f'cannot combine {name!r}: only {", ".join(COMBINABLE)} (up to 4)')
        code = 0
        for x in parts:
            code |= OUTPUTS[x]
        return code
    if name.startswith('0x'):
        return int(name, 16)
    raise RecordError(f'unknown output {name!r}')


def output_name(code):
    if code in OUTPUT_NAMES:
        return OUTPUT_NAMES[code]
    parts = [n for n in COMBINABLE if code & OUTPUTS[n]]
    if len(parts) > 1 and sum(OUTPUTS[n] for n in parts) == code:
        return '+'.join(parts)
    return f'0x{code:08x}'


def _color(v):
    return f'#{v & 0xFFFFFF:06x}'


def _color_value(s):
    return int(str(s).lstrip('#'), 16) & 0xFFFFFF


class Record:
    """A config record. `slot(n)` gives a profile as plain data, `set_slot(n, d)`
    writes back whatever keys `d` carries."""

    def __init__(self, raw):
        if len(raw) != RECORD_SIZE:
            raise RecordError(f'a record is {RECORD_SIZE} bytes, got {len(raw)}')
        self.raw = bytearray(raw)

    def __bytes__(self):
        return bytes(self.raw)

    # ---- low level -------------------------------------------------------
    def _u(self, fmt, off):
        return struct.unpack_from('<' + fmt, self.raw, off)[0]

    def _p(self, fmt, off, v):
        struct.pack_into('<' + fmt, self.raw, off, v)

    def _flag(self, off):
        return self._u('I', off) == ENABLED

    def _set_flag(self, off, on=True):
        self._p('I', off, ENABLED if on else DISABLED)

    # ---- header ----------------------------------------------------------
    @property
    def mode(self):
        return self._u('H', 16)

    @property
    def cur_slot(self):
        return self._u('H', 18)

    @cur_slot.setter
    def cur_slot(self, n):
        if n not in (0, 1, 2, DEFAULT_SLOT):
            raise RecordError(f'no profile slot {n}')
        if n != DEFAULT_SLOT and not self.enabled(n):
            raise RecordError(f'profile {n + 1} does not exist')
        self._p('H', 18, n)

    def enabled(self, n):
        return self._flag(4 * n)

    # ---- one slot --------------------------------------------------------
    @staticmethod
    def _offsets(n):
        return {'slot': 4 * n, 'name': 20 + 32 * n, 'rumble': 116 + 12 * n, 'sticks': 152 + 8 * n,
                'triggers': 176 + 8 * n, 'special': 200 + 8 * n, 'mapping': 224 + 92 * n,
                'macros': 500 + 216 * n, 'trigger_rumble': 1148 + 8 * n, 'gyro': 1172 + 12 * n,
                'dynamic': 1208 + 12 * n, 'hotwheel': 1244 + 16 * n, 'custom': 1292 + 100 * n}

    def _name(self, off):
        raw = bytes(self.raw[off:off + 32])
        if b'\xff' in raw:
            return ''
        out = []
        for i in range(0, 32, 2):
            if raw[i:i + 2] == b'\0\0':
                break
            out.append(raw[i:i + 2])
        return b''.join(out).decode('utf-16-be', 'replace')

    def _ranges(self, off):
        b = self.raw[off + 4:off + 8]
        return {'left_start': b[0], 'left_end': b[1], 'right_start': b[2], 'right_end': b[3]}

    def slot(self, n):
        if n not in range(SLOTS):
            raise RecordError(f'no profile slot {n}')
        o = self._offsets(n)
        rumble = []
        for k in (4, 8):
            v = self._u('f', o['rumble'] + k)
            rumble.append(round(v, 3) if math.isfinite(v) else 1.0)
        feats = self._u('I', o['special'] + 4)
        g = o['gyro']
        mapping = {b: output_name(self._u('I', o['mapping'] + 4 + 4 * i)) for i, b in enumerate(BUTTONS)}
        return {
            'enabled': self.enabled(n),
            'name': self._name(o['name']),
            'rumble': {'left': rumble[0], 'right': rumble[1]},
            'sticks': self._ranges(o['sticks']),
            'triggers': self._ranges(o['triggers']),
            'trigger_rumble': self._ranges(o['trigger_rumble']),
            'features': {k: bool(feats & bit) for k, bit in FEATURES.items()} if feats != 0xFFFFFFFF
            else {k: False for k in FEATURES},
            'mapping': mapping,
            'gyro': {'output': self.raw[g + 11] if self._flag(g) and self.raw[g + 11] in (1, 2) else GYRO_OFF,
                     'activation': self.raw[g + 8] if self.raw[g + 8] in (GYRO_HOLD, GYRO_TOGGLE) else GYRO_HOLD,
                     'key': output_name(self._u('I', g + 4)) if output_name(self._u('I', g + 4)) in GYRO_KEYS
                     else 'RT',
                     'sensitivity': min(max(self.raw[g + 9], 1), 10),
                     'deadzone': min(self.raw[g + 10], 100)},
            'lights': {'dynamic': {'color': _color(self._u('I', o['dynamic'] + 4)),
                                   'background': _color(self._u('I', o['dynamic'] + 8))},
                       'hotwheel': {'color': _color(self._u('I', o['hotwheel'] + 4)),
                                    'background': _color(self._u('I', o['hotwheel'] + 8)),
                                    'speed': min(max(self.raw[o['hotwheel'] + 12], 1), 15)},
                       'custom': [_color(self._u('I', o['custom'] + 4 + 4 * i)) for i in range(LED_COUNT)]},
        }

    def set_slot(self, n, d):
        """Write the keys of `d` (any subset of what slot() returns) into slot n.
        Each section written is switched on."""
        if n not in range(SLOTS):
            raise RecordError(f'no profile slot {n}')
        if not self.enabled(n):
            raise RecordError(f'profile {n + 1} does not exist; create it first')
        o = self._offsets(n)
        if 'name' in d:
            self.raw[o['name']:o['name'] + 32] = str(d['name'])[:16].encode('utf-16-be').ljust(32, b'\0')
        if 'rumble' in d:
            self._set_flag(o['rumble'])
            for k, side in ((4, 'left'), (8, 'right')):
                if side in d['rumble']:
                    self._p('f', o['rumble'] + k, max(0.0, min(1.0, float(d['rumble'][side]))))
        for sec, top in (('sticks', 128), ('triggers', 255), ('trigger_rumble', 100)):
            if sec in d:
                self._set_flag(o[sec])
                for i, k in enumerate(('left_start', 'left_end', 'right_start', 'right_end')):
                    if k in d[sec]:
                        self.raw[o[sec] + 4 + i] = max(0, min(top, int(d[sec][k])))
        if 'features' in d:
            self._set_flag(o['special'])
            cur = self._u('I', o['special'] + 4)
            cur = 0 if cur == 0xFFFFFFFF else cur
            for k, on in d['features'].items():
                if k not in FEATURES:
                    raise RecordError(f'unknown feature {k!r}')
                cur = cur | FEATURES[k] if on else cur & ~FEATURES[k]
            self._p('I', o['special'] + 4, cur)
        if 'mapping' in d:
            self._set_flag(o['mapping'])
            for b, out in d['mapping'].items():
                if b not in BUTTONS:
                    raise RecordError(f'unknown button {b!r}')
                self._p('I', o['mapping'] + 4 + 4 * BUTTONS.index(b), output_code(out))
        if 'gyro' in d:
            g, gd = o['gyro'], d['gyro']
            if 'output' in gd:
                if gd['output'] not in (GYRO_OFF, GYRO_RIGHT_STICK, GYRO_LEFT_STICK):
                    raise RecordError('gyro output is 0 (off), 1 (right stick) or 2 (left stick)')
                self._set_flag(g, gd['output'] != GYRO_OFF)
                self.raw[g + 11] = gd['output']
            if 'key' in gd:
                if gd['key'] not in GYRO_KEYS:
                    raise RecordError(f'the gyro is switched by one of {", ".join(GYRO_KEYS)}')
                self._p('I', g + 4, OUTPUTS[gd['key']])
            if 'activation' in gd:
                if gd['activation'] not in (GYRO_HOLD, GYRO_TOGGLE):
                    raise RecordError('gyro activation is 1 (hold) or 2 (toggle)')
                self.raw[g + 8] = gd['activation']
            if 'sensitivity' in gd:
                self.raw[g + 9] = max(1, min(10, int(gd['sensitivity'])))
            if 'deadzone' in gd:
                self.raw[g + 10] = max(0, min(100, int(gd['deadzone'])))
        lights = d.get('lights', {})
        for sec, keys in (('dynamic', ('color', 'background')), ('hotwheel', ('color', 'background'))):
            if sec in lights:
                self._set_flag(o[sec])
                for i, k in enumerate(keys):
                    if k in lights[sec]:
                        self._p('I', o[sec] + 4 + 4 * i, _color_value(lights[sec][k]))
                if sec == 'hotwheel' and 'speed' in lights[sec]:
                    self.raw[o[sec] + 12] = max(1, min(15, int(lights[sec]['speed'])))
        if 'custom' in lights:
            cols = list(lights['custom'])
            if len(cols) != LED_COUNT:
                raise RecordError(f'the custom theme has {LED_COUNT} colours')
            self._set_flag(o['custom'])
            for i, c in enumerate(cols):
                self._p('I', o['custom'] + 4 + 4 * i, _color_value(c))

    # ---- profiles ----------------------------------------------------------
    def create_slot(self, n, name):
        """A new profile in slot n with plain defaults: every button sends
        itself (extras send nothing), full-range sticks and triggers, full
        rumble, gyro off."""
        if n not in range(SLOTS):
            raise RecordError(f'no profile slot {n}')
        o = self._offsets(n)
        self._set_flag(o['slot'])
        switch = self.mode == MODE_SWITCH
        face = ['B', 'A', 'Y', 'X'] if switch else ['A', 'B', 'X', 'Y']
        outs = face + ['LB', 'RB', 'LT', 'RT', 'L3', 'R3', 'Select', 'Start',
                       'Screenshot' if switch else 'Menu', 'Home', 'Up', 'Down', 'Left', 'Right'] + ['None'] * 4
        # keep a gyro setup the slot may already hold, or start from a sensible one
        g = o['gyro']
        if self.raw[g + 8] not in (GYRO_HOLD, GYRO_TOGGLE):
            self.raw[g + 8:g + 11] = bytes([GYRO_HOLD, 10, 40])
            self._p('I', g + 4, OUTPUTS['RT'])
        self._set_flag(g, False)
        self.raw[g + 11] = GYRO_OFF
        # an empty macro table, so leftover flash is never played
        m = o['macros']
        self._set_flag(m)
        self.raw[m + 4:m + 216] = bytes(212)
        for r in range(4):
            self.raw[m + 8 + 52 * r + 32] = self.mode
        self.set_slot(n, {
            'name': name, 'rumble': {'left': 1.0, 'right': 1.0},
            'sticks': {'left_start': 17, 'left_end': 128, 'right_start': 17, 'right_end': 128},
            'triggers': {'left_start': 77 if switch else 0, 'left_end': 255,
                         'right_start': 77 if switch else 0, 'right_end': 255},
            'trigger_rumble': {'left_start': 1, 'left_end': 100, 'right_start': 1, 'right_end': 100},
            'features': {k: False for k in FEATURES},
            'mapping': dict(zip(BUTTONS, outs)),
            'lights': {'dynamic': {'color': '#260032', 'background': '#084e50'},
                       'hotwheel': {'color': '#cc6200', 'background': '#cc0000', 'speed': 7},
                       'custom': ['#7e3200'] * LED_COUNT},
        })

    def delete_slot(self, n):
        if n not in range(SLOTS):
            raise RecordError(f'no profile slot {n}')
        self._p('I', 4 * n, 0)
        if self.cur_slot == n:
            self._p('H', 18, DEFAULT_SLOT)

    def summary(self):
        return {'mode': self.mode, 'cur_slot': self.cur_slot,
                'slots': [{'enabled': self.enabled(n), 'name': self._name(20 + 32 * n)} for n in range(SLOTS)]}
