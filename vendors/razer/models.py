"""Razer mice Deadband knows about, and their button numbers.

Product IDs are public USB facts (they also appear in OpenRazer's device
list). Button numbers come from razerqdhid's Basilisk V3 docs; the V3 Pro is
expected to match, which the read-only probe checks on a real mouse.
"""

VENDOR_ID = 0x1532
CONTROL_INTERFACE = 3          # the interface that takes feature reports on the V3 family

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


def describe(pid):
    m = MICE.get(pid)
    return f'{m[0]} ({m[1]})' if m else None


def describe_function(rec):
    """A 7-byte button function record in words (raw bytes kept alongside)."""
    rec = bytes(rec)
    kind = FUNCTION_KINDS.get(rec[0], f'kind 0x{rec[0]:02x}')
    value = rec[2:2 + min(rec[1], 5)]
    return f'{kind}' + (f' [{value.hex(" ")}]' if value else '')
