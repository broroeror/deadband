"""What we know about Glorious wireless mice: IDs, settings, value meanings.

Facts only, written from the two MIT-licensed projects credited in
__init__.py and from reading a Model D Wireless back.
"""

VENDOR_ID = 0x258a
CONTROL_INTERFACE = 2

# product id -> (model, connection). Only the Model D Wireless is tested; the
# others are the same family in the projects above and are recognised read-only.
MICE = {
    0x2012: ('Model D Wireless', 'cable'),
    0x2023: ('Model D Wireless', 'receiver'),
    0x2014: ('Model D- Wireless', 'cable'),
    0x2025: ('Model D- Wireless', 'receiver'),
    0x2011: ('Model O Wireless', 'cable'),
    0x2022: ('Model O Wireless', 'receiver'),
    0x2013: ('Model O- Wireless', 'cable'),
    0x2024: ('Model O- Wireless', 'receiver'),
}
TESTED = {0x2012, 0x2023}
PROFILES = (1, 2, 3)

# name -> (class, write command id, per profile?). The read is the same id
# with the top bit set, and its answer has the same layout as the write's
# arguments (profile byte first where there is one).
SETTINGS = {
    'profile':    (0x00, 0x05, False),   # [active profile 1..3]
    'sleep':      (0x00, 0x07, False),   # [seconds, big endian] ffff = never
    'debounce':   (0x00, 0x08, True),    # [p, ms]
    'poll':       (0x01, 0x00, False),   # [rate code] see POLL_CODES
    'dpi_stages': (0x01, 0x01, True),    # [p, count, (x hi, x lo, y hi, y lo) * count]
    'active_dpi': (0x01, 0x02, True),    # [p, stage 1..count]
    'lift_off':   (0x01, 0x08, False),   # [0 low / 1 high]
    'led_effect': (0x02, 0x00, True),    # [p, ff, effect, direction, speed, (r, g, b) * n]
    'dpi_colors': (0x02, 0x01, True),    # [p, (r, g, b) * 6]
    'brightness': (0x02, 0x02, False),   # [1 cable / 0 wireless, 0..255]
    'button':     (0x03, 0x00, True),    # [p, button, 0, function record (7)]
}
# The mouse takes these but cannot report them: their "reads" answer ok
# with the same fixed block whatever is set (checked by eye: the light went
# solid red, the read still said off). Like Glorious's own software, Deadband
# has to remember what it last sent.
WRITE_ONLY = {'led_effect', 'brightness'}

FIRMWARE = (0x00, 0x81)                  # [?, major, minor, patch, build, pid hi, pid lo]
BATTERY = (0x00, 0x83)                   # [charging, percent]

LED_COLOURS = 7                          # colour slots sent with an effect


def write_size(setting, data):
    """How many argument bytes a write of `setting` carries."""
    if setting == 'dpi_stages':
        return 2 + 4 * data[1]
    return {'profile': 1, 'sleep': 2, 'debounce': 2, 'poll': 1, 'active_dpi': 2,
            'lift_off': 1, 'led_effect': 5 + 3 * LED_COLOURS, 'dpi_colors': 1 + 3 * 6,
            'brightness': 2, 'button': 10}[setting]


POLL_CODES = {8: 125, 4: 250, 2: 500, 1: 1000}
LIFT_OFF = {0: 'low', 1: 'high'}
BUTTONS = {0x01: 'left', 0x02: 'right', 0x03: 'wheel click', 0x04: 'back',
           0x05: 'forward', 0x10: 'wheel up', 0x11: 'wheel down', 0x14: 'DPI button'}
LED_EFFECTS = {0: 'off', 1: 'Glorious mode', 2: 'seamless breathing', 3: 'breathing',
               4: 'single colour', 5: 'breathing single colour', 6: 'tail', 7: 'rave', 8: 'wave'}

MOUSE_FUNCS = {1: 'left click', 2: 'right click', 3: 'middle click', 4: 'back', 5: 'forward',
               0x10: 'scroll up', 0x11: 'scroll down'}
DPI_FUNCS = {1: 'DPI stage up', 2: 'DPI stage down', 6: 'DPI cycle up', 7: 'DPI cycle down'}
MEDIA_USAGES = {0x00cd: 'play/pause', 0x00b5: 'next track', 0x00b6: 'previous track',
                0x00b7: 'stop', 0x00e2: 'mute', 0x00e9: 'volume up', 0x00ea: 'volume down',
                0x0183: 'media player'}
MACRO_MODES = {0x10: 'play once', 0x11: 'repeat while held', 0x12: 'toggle'}


def describe(pid):
    model, conn = MICE.get(pid, (f'unknown Glorious mouse {pid:04x}', '?'))
    return f'{model} ({conn})' + ('' if pid in TESTED else ', untested')


def describe_function(rec):
    """A button's function record (the 7 bytes after [profile, button, 0])."""
    rec = bytes(rec)
    kind = rec[0]
    if kind == 0x00:
        return 'disabled'
    if kind == 0x01:
        return MOUSE_FUNCS.get(rec[2], f'mouse function {rec[2]}')
    if kind == 0x04:
        mods = rec[2]
        return f'key 0x{rec[3]:02x}' + (f' (modifiers 0x{mods:02x})' if mods else '')
    if kind == 0x05:
        usage = rec[2] << 8 | rec[3]
        return MEDIA_USAGES.get(usage, f'media 0x{usage:04x}')
    if kind == 0x07:
        return DPI_FUNCS.get(rec[2], f'DPI function {rec[2]}')
    if kind == 0x08:
        return {3: 'profile cycle down', 4: 'profile cycle up'}.get(rec[2], f'profile function {rec[2]}')
    if kind == 0x0c:
        return 'show battery level'
    if kind in MACRO_MODES:
        return f'macro {rec[2] << 8 | rec[3]} ({MACRO_MODES[kind]})'
    return f'function {rec.hex(" ")}'


def decode(setting, data):
    """A setting's read answer as plain words."""
    d = bytes(data)
    if setting == 'profile':
        return f'profile {d[0]}'
    if setting == 'sleep':
        s = d[0] << 8 | d[1]
        return 'never' if s == 0xffff else (f'{s // 60} min' + (f' {s % 60} s' if s % 60 else ''))
    if setting == 'debounce':
        return f'{d[1]} ms'
    if setting == 'poll':
        return f'{POLL_CODES[d[0]]} Hz' if d[0] in POLL_CODES else f'rate code {d[0]}'
    if setting == 'dpi_stages':
        st = [f'{d[2 + 4 * i] << 8 | d[3 + 4 * i]}'
              + ('' if d[2 + 4 * i:4 + 4 * i] == d[4 + 4 * i:6 + 4 * i]
                 else f'x{d[4 + 4 * i] << 8 | d[5 + 4 * i]}')
              for i in range(min(d[1], 14))]
        return ' / '.join(st)
    if setting == 'active_dpi':
        return f'stage {d[1]}'
    if setting == 'lift_off':
        return LIFT_OFF.get(d[0], f'value {d[0]}')
    if setting == 'led_effect':
        return f'{LED_EFFECTS.get(d[2], f"effect {d[2]}")}, speed {d[4]}, direction {d[3]}'
    if setting == 'dpi_colors':
        return ' '.join('#' + d[1 + 3 * i:4 + 3 * i].hex() for i in range(6))
    if setting == 'brightness':
        return f'{round(d[1] * 100 / 255)}%'
    if setting == 'button':
        return describe_function(d[3:10])
    return d.hex(' ')
