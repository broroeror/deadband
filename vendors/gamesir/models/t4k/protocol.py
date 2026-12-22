"""GameSir T4 Kaleid (T4K) protocol — XInput <-> HID config mode & Bank 1 map.

Reverse-engineered from 52 Windows USBPcap captures of the GameSir T4K app
(v0.3.3) and verified on real Linux hardware (firmware 1.44, bcdDevice 0x0144):
  * 3537:1004  PC / XInput mode ('Xbox360 Controller for Windows', iface 0 ff/5d/01)
  * 3537:9129  Config / App mode ('Controller', iface 3 03/00/00 hidraw)
  * 3537:1005  Android / HID mode ('GameSir-T4K Controller', input-only)

Note: 3537:1004 is shared with the G7 Pro White Trimode charging dock. T4K is
only claimed when the product string matches T4K/Xbox 360 (never G7 Pro, never
empty/None) and interface 0 is XInput (ff/5d/01) before opening for transition.
"""

from __future__ import annotations

import os
import time

from vendors.gamesir.usb_transport import InterruptHandle

VID = 0x3537
PID_XINPUT = 0x1004
PID_CONFIG = 0x9129
PID_HID = 0x1005

CONFIG_PIDS = (PID_CONFIG,)
TRANSITION_PIDS = (PID_XINPUT,)
WIRED_PIDS = (PID_XINPUT, PID_CONFIG)
OTHER_MODE_PIDS = (PID_HID,)
ALL_PIDS = (PID_XINPUT, PID_CONFIG, PID_HID)

IFACE = 0
EP_OUT = 0x02
EP_IN = 0x82

HIDRAW_IFACE = 3
REPORT_SIZE = 64
READ_CHUNK = 0x37       # 55 bytes max register payload per 0f/10 0x3c packet
BANK = 1
BANK_SIZE = 932         # 0x03a4 bytes

VENDOR_CHANNEL = 0x3C
HEARTBEAT_INTERVAL = 1.0
HEARTBEAT_PACKET = b'\x0fT4K'
EXIT_CONFIG_PACKET = bytes((0x0F, 0x00, 0x00, 0x3C, 0x02))
FIRMWARE_QUERY_PACKET = bytes((0x0F, 0x00, 0x00, 0x3C, 0x07))
PLAYBACK_PLAY_PACKET = bytes((0x0F, 0x00, 0x00, 0x3C, 0xE0, 0x01, 0x01))
PLAYBACK_PAUSE_PACKET = bytes((0x0F, 0x00, 0x00, 0x3C, 0xE0, 0x00, 0x01))

# --- Register addresses (all in Bank 1) -------------------------------------
PICKUP_WAKE = 0x0020
POLL_RATE = 0x0021
VIB_L = 0x0022
VIB_R = 0x0023

DPAD_SWAP = 0x0033      # 2 bytes: [0, 0] off, [1, 1] on
LT_HAIR = 0x0035        # 1 byte: 0 off, 1 on
RT_HAIR = 0x0036        # 1 byte: 0 off, 1 on
DPAD_LOCK = 0x0037      # 1 byte: 0 off, 1 on
ABXY_LAYOUT = 0x0038    # 1 byte: 0 PC, 1 Switch
SLEEP_TIMEOUT = 0x0039  # 1 byte: 0x00=Off, 0x01=1m, 0x05=5m, 0x0a=10m, 0x14=20m

# Triggers (11-byte records: [01, mode(02/06), flags, dz_min, dz_max, target, ...])
LT_MODE = 0x0175
LT_DZ_MIN = 0x0177
LT_DZ_MAX = 0x0178
LT_TARGET = 0x0179
RT_OFFSET = 0x0B
RT_MODE = LT_MODE + RT_OFFSET      # 0x0180
RT_DZ_MIN = LT_DZ_MIN + RT_OFFSET  # 0x0182
RT_DZ_MAX = LT_DZ_MAX + RT_OFFSET  # 0x0183
RT_TARGET = LT_TARGET + RT_OFFSET  # 0x0184

# Sticks (LS @ 0x018a..0x0199, RS @ 0x019a..0x01a9, stride 0x10)
# Outer deadzone and Raw mode share one byte: (raw << 7) | outer_dz
ST_DZ_MIN = 0x018C
ST_TRAJ_DZ_MAX = 0x0194
RS_OFFSET = 0x10
RS_DZ_MIN = ST_DZ_MIN + RS_OFFSET            # 0x019C
RS_TRAJ_DZ_MAX = ST_TRAJ_DZ_MAX + RS_OFFSET  # 0x01A4

# Inline Cyclone-format lighting (Bank 1)
LIGHT_BANK = 1
LIGHT_SELECTORS = (0x01AA, 0x039C)
LIGHT_RECORDS_START = 0x01AB
LIGHT_SLOTS = 4
AUDIO_REACTIVE = 0x039B

POLL_RATES = ('250 Hz', '500 Hz', '1000 Hz')
HAIR_MODES = (('Off', (0x00,)), ('On', (0x01,)))

# Shared target codes (note 0x11 = R4 precedes 0x12 = L4, swapped vs G7/Cyclone)
GAMEPAD_TARGETS = (
    ('Dpad Up', 0x01), ('Dpad Down', 0x02), ('Dpad Left', 0x03), ('Dpad Right', 0x04),
    ('LB', 0x05), ('RB', 0x06), ('LS', 0x07), ('RS', 0x08),
    ('A', 0x09), ('B', 0x0A), ('X', 0x0B), ('Y', 0x0C),
    ('Share', 0x0D), ('View', 0x0E), ('Menu', 0x0F), ('Home', 0x10),
    ('R4', 0x11), ('L4', 0x12), ('LT', 0x13), ('RT', 0x14),
)

# 4-byte front/system button records: [01, mode(00/04), flags(0c/6f), target]
FRONT_REMAP_SLOTS = (
    ('Dpad Up', 0x003A), ('Dpad Down', 0x003E),
    ('Dpad Left', 0x0042), ('Dpad Right', 0x0046),
    ('LB', 0x004A), ('RB', 0x004E), ('LS', 0x0052), ('RS', 0x0056),
    ('A', 0x005A), ('B', 0x005E), ('X', 0x0062), ('Y', 0x0066),
    ('Share', 0x006A), ('View', 0x006E), ('Menu', 0x0072),
)
# 125-byte rear-button records (4-byte header: [type(01/02), 04, 0c, target])
REAR_REMAP_SLOTS = (
    ('R4', 0x007A),
    ('L4', 0x00F7),
)
# Trigger target bytes (paired with mode byte at LT_MODE / RT_MODE)
TRIGGER_REMAP_SLOTS = (
    ('LT', LT_TARGET),
    ('RT', RT_TARGET),
)
REMAP_SLOTS = FRONT_REMAP_SLOTS + REAR_REMAP_SLOTS + TRIGGER_REMAP_SLOTS

FRONT_REMAP_ADDRS = frozenset(addr for _name, addr in FRONT_REMAP_SLOTS)
REAR_REMAP_ADDRS = frozenset(addr for _name, addr in REAR_REMAP_SLOTS)
TRIGGER_MODE_FOR_TARGET = {LT_TARGET: LT_MODE, RT_TARGET: RT_MODE}

_NAME_TO_CODE = {name: code for name, code in GAMEPAD_TARGETS}
REMAP_SELF = {addr: _NAME_TO_CODE[name] for name, addr in REMAP_SLOTS}

DPAD_HAT = {
    0: 'up', 1: 'up-right', 2: 'right', 3: 'down-right',
    4: 'down', 5: 'down-left', 6: 'left', 7: 'up-left',
    8: 'neutral', 15: 'neutral',
}


def is_t4k_xinput_product(product: str | None) -> bool:
    """True when a 3537:1004 product string identifies a T4 Kaleid (not G7 Pro/empty)."""
    if not product:
        return False
    norm = ' '.join(product.lower().replace('-', ' ').split())
    if 'g7 pro' in norm:
        return False
    return (
        norm in ('xbox360 controller for windows', 'xbox 360 controller for windows')
        or 't4 kaleid' in norm
        or 't4k' in norm
    )


def is_xinput_interface(sysfs: str | None) -> bool:
    """Verify USB interface 0 is Xbox 360 XInput (ff/5d/01) before claiming 1004."""
    if not sysfs:
        return False
    real = os.path.realpath(sysfs)
    intf = os.path.join(real, f'{os.path.basename(real)}:1.0')
    try:
        vals = []
        for f in ('bInterfaceClass', 'bInterfaceSubClass', 'bInterfaceProtocol'):
            with open(os.path.join(intf, f), encoding='ascii') as fh:
                vals.append(fh.read().strip().lower())
        return tuple(vals) == ('ff', '5d', '01')
    except OSError:
        return False


def open_transition_device(bus: int, address: int, sysfs: str):
    """Open 3537:1004 only after verifying interface 0 is XInput (ff/5d/01)."""
    if not is_xinput_interface(sysfs):
        raise RuntimeError('Refusing 3537:1004 transition: interface 0 is not XInput (ff/5d/01)')
    return InterruptHandle.open(VID, TRANSITION_PIDS, bus, address, sysfs,
                                IFACE, EP_OUT, EP_IN)


def t4kapp_packets() -> list[bytes]:
    """12-packet 00 08 'T4KAPP' knock on EP 0x02 to enter 3537:9129."""
    pkts = []
    for ch in b'T4KAPP':
        pkts.append(bytes((0x00, 0x08, 0x00, ch, ch, 0x00, 0x00, 0x00)))
        pkts.append(bytes((0x00, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)))
    return pkts


def send_handshake(handle, interval: float = 0.02, hold: float = 1.2, sleep=time.sleep):
    """Send the 12-packet 'T4KAPP' knock and hold claimed briefly so xpad cannot
    reattach and send an Xbox LED packet mid-switch."""
    for pkt in t4kapp_packets():
        handle.write(pkt)
        sleep(interval)
    if hold > 0:
        sleep(hold)


def pick_config_node(nodes):
    """Pick the hidraw node for 3537:9129 interface 3 (falling back to first node)."""
    if not nodes:
        return None
    for node in nodes:
        name = os.path.basename(node)
        intf_dir = os.path.realpath(os.path.join('/sys/class/hidraw', name, 'device', '..'))
        try:
            with open(os.path.join(intf_dir, 'bInterfaceNumber'), encoding='ascii') as fh:
                num = fh.read().strip()
            if int(num, 16) == HIDRAW_IFACE:
                return node
        except (OSError, ValueError):
            continue
    return nodes[0]


def exit_config_nodes(nodes) -> bool:
    """Best-effort send of 0f 00 00 3c 02 over hidraw to leave 3537:9129."""
    node = pick_config_node(nodes)
    if not node:
        return False
    pkt = EXIT_CONFIG_PACKET + bytes(REPORT_SIZE - len(EXIT_CONFIG_PACKET))
    try:
        fd = os.open(node, os.O_RDWR | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        os.write(fd, pkt)
        return True
    except OSError:
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def read_packet(bank: int, addr: int, length: int) -> bytes:
    """Build a 0f 00 00 3c 04 register-read request (64 B zero-padded)."""
    pkt = bytes((0x0F, 0x00, 0x00, VENDOR_CHANNEL, 0x04, bank,
                 (addr >> 8) & 0xFF, addr & 0xFF, length))
    return pkt + bytes(REPORT_SIZE - len(pkt))


def write_packets(bank: int, addr: int, data) -> list[bytes]:
    """Split a write into <=0x37-byte 0f 00 00 3c 03 packets (64 B zero-padded)."""
    raw = bytes(data)
    out = []
    pos = 0
    while pos < len(raw):
        chunk = raw[pos:pos + READ_CHUNK]
        cur = addr + pos
        hdr = bytes((0x0F, 0x00, 0x00, VENDOR_CHANNEL, 0x03, bank,
                     (cur >> 8) & 0xFF, cur & 0xFF, len(chunk)))
        pkt = hdr + chunk
        out.append(pkt + bytes(REPORT_SIZE - len(pkt)))
        pos += len(chunk)
    return out


def rumble_packet(left: int, right: int) -> bytes:
    """Report 0x05 motor test (32 B): byte 4 = Right grip, byte 5 = Left grip."""
    r = max(0, min(255, int(right)))
    l = max(0, min(255, int(left)))
    return bytes((0x05, 0x01, 0x00, 0x00, r, l)) + bytes(26)


def pack_traj_dz_max(raw_mode: int, outer_dz: int) -> int:
    """Encode shared (Raw << 7) | outer_dz byte for 0x0194 / 0x01a4."""
    return ((1 if raw_mode else 0) << 7) | max(0, min(100, int(outer_dz)))


def unpack_traj_dz_max(val: int) -> tuple[int, int]:
    """Decode shared 0x0194 / 0x01a4 byte into (traj_idx, outer_dz)."""
    return ((val >> 7) & 1, min(100, val & 0x7F))


def decode_remap_record(rec, addr: int, mode_byte: int | None = None) -> int:
    """Decode a T4K remap record into target code (or -1 for native/Default)."""
    if not rec:
        return -1
    self_code = REMAP_SELF.get(addr)
    if addr in FRONT_REMAP_ADDRS:
        if len(rec) < 4:
            return -1
        mode, target = rec[1], rec[3]
        if mode == 0x00 or target == 0 or target == self_code:
            return -1
        return target
    if addr in REAR_REMAP_ADDRS:
        if len(rec) < 4 or rec[0] != 0x01:
            return -1
        target = rec[3]
        if target == 0 or target == self_code:
            return -1
        return target
    if addr in TRIGGER_MODE_FOR_TARGET:
        target = rec[0]
        if mode_byte == 0x02 or target == 0 or target == self_code:
            return -1
        return target
    return -1


def is_rear_macro(rec) -> bool:
    """True if a rear paddle record holds an on-pad macro (byte +0 != 0x01)."""
    return bool(rec) and rec[0] != 0x01


def encode_remap_writes(addr: int, code: int, existing_rec=None) -> list[tuple[int, list[int]]]:
    """Return [(addr, bytes), ...] for setting remap slot `addr` to target `code` (-1 = Default)."""
    self_code = REMAP_SELF[addr]
    target = self_code if code < 0 else (code & 0xFF)
    is_default = code < 0 or target == self_code
    final_target = self_code if is_default else target

    if addr in FRONT_REMAP_ADDRS:
        b0 = existing_rec[0] if existing_rec and len(existing_rec) >= 1 else 0x01
        flags = existing_rec[2] if existing_rec and len(existing_rec) >= 3 else 0x0C
        mode = 0x00 if is_default else 0x04
        return [(addr, [b0, mode, flags, final_target])]

    if addr in REAR_REMAP_ADDRS:
        if is_rear_macro(existing_rec):
            raise ValueError('An on-pad macro is recorded on this paddle; '
                             'clear it on the controller before remapping')
        b1 = existing_rec[1] if existing_rec and len(existing_rec) >= 2 else 0x04
        b2 = existing_rec[2] if existing_rec and len(existing_rec) >= 3 else 0x0C
        return [(addr, [0x01, b1, b2, final_target])]

    if addr in TRIGGER_MODE_FOR_TARGET:
        mode_addr = TRIGGER_MODE_FOR_TARGET[addr]
        mode = 0x02 if is_default else 0x06
        return [(mode_addr, [mode]), (addr, [final_target])]

    raise ValueError(f'Unknown T4K remap address 0x{addr:04x}')


def firmware_from_payload(payload: bytes) -> str | None:
    """Decode UTF-16LE firmware reply ('0144' -> '1.44')."""
    text = bytes(payload[:len(payload) & ~1]).decode('utf-16-le', 'replace').split('\0')[0]
    first = text[:4]
    if len(first) == 4 and first.isascii() and first.isdigit():
        return f'{int(first[:2])}.{first[2:4]}'
    return None


def parse_input(report) -> dict | None:
    """Decode Report 0x01 (64 B IN at ~240 Hz in 3537:9129) into `state` fields."""
    if not report or len(report) < 10 or report[0] != 0x01:
        return None
    b5, b6, b7 = report[5], report[6], report[7]
    return {
        'lx': report[1],
        'ly': report[2],
        'rx': report[3],
        'ry': report[4],
        'lt': report[8],
        'rt': report[9],
        'dpad': DPAD_HAT.get(b5 & 0x0F, 'neutral'),
        'x': bool(b5 & 0x10),
        'a': bool(b5 & 0x20),
        'b': bool(b5 & 0x40),
        'y': bool(b5 & 0x80),
        'lb': bool(b6 & 0x01),
        'rb': bool(b6 & 0x02),
        'lt_d': bool(b6 & 0x04),
        'rt_d': bool(b6 & 0x08),
        'view': bool(b6 & 0x10),
        'menu': bool(b6 & 0x20),
        'ls': bool(b6 & 0x40),
        'rs': bool(b6 & 0x80),
        'home': bool(b7 & 0x01),
        'share': bool(b7 & 0x02),
        'l4': bool(b7 & 0x10),
        'r4': bool(b7 & 0x08),
        'm': bool(b7 & 0x20),
    }


def register_reply(report):
    """Decode a 0x10 0x00 0x00 0x3c 0x05 register read reply -> (bank, addr, data)."""
    if (not report or len(report) < 9 or report[0] != 0x10
            or report[3] != VENDOR_CHANNEL or report[4] != 0x05):
        return None
    bank = report[5]
    addr = (report[6] << 8) | report[7]
    ln = report[8]
    return bank, addr, list(report[9:9 + ln])
