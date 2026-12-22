"""Razer mice Deadband knows about, and their button numbers.

Product IDs are public USB facts (they also appear in OpenRazer's device
list). Button numbers come from razerqdhid's Basilisk V3 docs; the V3 Pro is
expected to match, which the read-only probe checks on a real mouse.
"""

VENDOR_ID = 0x1532
# The interface that answers feature reports. razerqdhid documents 3 for the
# wired V3 / V3 Pro; a V3 Pro behind its HyperSpeed dongle (00ab, firmware
# 2.50) answered on 0 and left 3 busy forever (remote probe, 2026-12-21).
CONTROL_INTERFACE = 3
DONGLE_CONTROL_INTERFACE = 0

# product id -> (model, connection)
MICE = {
    0x00AA: ('Basilisk V3 Pro', 'wired'),
    0x00AB: ('Basilisk V3 Pro', 'HyperSpeed dongle'),
    0x00CC: ('Basilisk V3 Pro 35K', 'wired'),
    0x00CD: ('Basilisk V3 Pro 35K', 'HyperSpeed dongle'),
    0x00D6: ('Basilisk V3 Pro 35K Phantom Green Edition', 'wired'),
    0x00D7: ('Basilisk V3 Pro 35K Phantom Green Edition', 'HyperSpeed dongle'),
}

# button number -> name (Basilisk V3 layout)
BUTTONS = {
    0x01: 'Left click',
    0x02: 'Right click',
    0x03: 'Wheel click',
    0x04: 'Back (rear side button)',
    0x05: 'Forward (front side button)',
    0x09: 'Wheel up',
    0x0a: 'Wheel down',
    0x0e: 'Bottom button',
    0x0f: 'Sniper / clutch button',
    0x34: 'Wheel tilt left',
    0x35: 'Wheel tilt right',
    0x60: 'Button below the wheel (rear)',
    0x6a: 'Button below the wheel (front)',
}

# what a button does: first byte of its 7-byte function record
FUNCTION_KINDS = {
    0x00: 'disabled',
    0x01: 'mouse button',
    0x02: 'keyboard key',
    0x03: 'macro (play N times)',
    0x04: 'macro (while held)',
    0x05: 'macro (toggle)',
    0x06: 'DPI switch',
    0x07: 'profile switch',
    0x09: 'system (power/sleep/wake)',
    0x0a: 'media key',
    0x0b: 'double click',
    0x0c: 'Hypershift',
    0x0d: 'keyboard turbo',
    0x0e: 'mouse turbo',
    0x0f: 'macro (sequence)',
    0x12: 'scroll mode toggle',
}

PROFILE_DIRECT = 0             # "live" settings: apply now, lost on power-off
PROFILE_NAMES = {0: 'live (not saved)', 1: 'profile 1 (white)', 2: 'profile 2 (red)',
                 3: 'profile 3 (green)', 4: 'profile 4 (blue)', 5: 'profile 5 (cyan)'}

POLL_DELAY_HZ = {1: 1000, 2: 500, 4: 250, 8: 125}

LED_REGIONS = {0x01: 'scroll wheel', 0x04: 'logo', 0x0a: 'underglow strip'}


def control_interface(pid):
    m = MICE.get(pid)
    return DONGLE_CONTROL_INTERFACE if m and 'dongle' in m[1] else CONTROL_INTERFACE


def describe(pid):
    m = MICE.get(pid)
    return f'{m[0]} ({m[1]})' if m else None


def describe_function(rec):
    """A 7-byte button function record in words.

    Decoded by fixed layout per kind, NOT by the length byte: on a V3 Pro
    (firmware 2.50) the length byte said 1 while the data went on, e.g. a
    tilt "mouse turbo" record 0e 01 68 00 14 (button 0x68, every 20 ms) and a
    sniper record 06 01 05 01 90 01 90 (DPI switch "aim", 400 x 400)."""
    rec = bytes(rec) + bytes(7)
    kind, v = rec[0], rec[2:7]
    name = FUNCTION_KINDS.get(kind, f'kind 0x{kind:02x}')
    be = lambda b: int.from_bytes(b, 'big')
    if kind == 0x01:
        return f'mouse button {MOUSE_FUNCS.get(v[0], f"0x{v[0]:02x}")}'
    if kind == 0x0e:
        return f'repeat {MOUSE_FUNCS.get(v[0], f"0x{v[0]:02x}")} every {be(v[1:3])} ms'
    if kind == 0x0b:
        return f'double click {MOUSE_FUNCS.get(v[0], f"0x{v[0]:02x}")}'
    if kind == 0x02:
        return f'key 0x{v[1]:02x} (modifiers 0x{v[0]:02x})'
    if kind == 0x0d:
        return f'repeat key 0x{v[1]:02x} (modifiers 0x{v[0]:02x}) every {be(v[2:4])} ms'
    if kind == 0x06:
        sub = DPI_SWITCH.get(v[0], f'0x{v[0]:02x}')
        if v[0] == 0x05:
            return f'DPI {sub} {be(v[1:3])} x {be(v[3:5])} while held'
        if v[0] == 0x03:
            return f'DPI {sub} stage {v[1]}'
        return f'DPI {sub}'
    if kind == 0x07:
        return f'profile {PROFILE_SWITCH.get(v[0], f"0x{v[0]:02x}")}'
    if kind == 0x12:
        return 'toggle free-spin scrolling'
    return name


MOUSE_FUNCS = {0x01: 'left', 0x02: 'right', 0x03: 'middle', 0x04: 'back', 0x05: 'forward',
               0x09: 'wheel up', 0x0a: 'wheel down', 0x68: 'wheel left', 0x69: 'wheel right'}
DPI_SWITCH = {0x01: 'next', 0x02: 'previous', 0x03: 'fixed', 0x05: 'sniper',
              0x06: 'cycle up', 0x07: 'cycle down'}
PROFILE_SWITCH = {0x01: 'next', 0x02: 'previous', 0x03: 'fixed', 0x04: 'cycle', 0x05: 'cycle back'}
