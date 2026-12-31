"""
8BitDo Ultimate 2 Wireless -- vendor HID configuration channel
==============================================================
The wire format was worked out by the 8bitdo-ultimate2-linux project
(github.com/MiguelSanzBr/8bitdo-ultimate2-linux, MIT, Copyright (c) 2026
Miguel Sanz); this is a fresh implementation of it, checked on a real pad
(firmware 1.02) behind its 2.4 GHz receiver (firmware 1.01). See
docs/8BITDO.md.

Transport
---------
2dc8:310b  "8BitDo Ultimate 2 Wireless Controller for PC": the receiver (or the
  pad on a cable) in XInput mode. iface 0 = XInput (xpad), iface 1 = keyboard +
  mouse, iface 2 = vendor collection on usage page 0xFF7A: report 0x81 OUT and
  report 0x02 IN, 64 bytes with the report id.

The firmware only answers the vendor channel while the host drains the XInput
reports, and xpad polls only while someone has the joystick open, so the
joystick node of the same USB device is held open around every exchange.

Framing (little endian)
-----------------------
request: 81 04 | u16 cmd | u16 sub | u16 len | u16 crc | u32 total | u32 offset | data
answer : 02 04 | u16 4   | u16 cmd | u16 len | u16 crc | u32 total | u32 offset | data
crc = CRC-16/MODBUS of data (0 for header-only commands). At most CHUNK bytes
of data per report. A few fixed queries (device info, pad status) have their
own short form.

The configuration lives in one RECORD_SIZE-byte record (vendors/eightbitdo/
ultimate2/config.py). Writes go to RAM; COMMIT stores the record in flash.

Safety
------
Only the commands in COMMANDS and the queries in QUERIES are sent; anything
else raises. Nothing is written before the device has answered as an
Ultimate 2 (Ultimate2.identify). Firmware, pairing and macro-flash commands are
deliberately absent.
"""
import glob
import os
import select
import struct
import time

VID = 0x2DC8
PID_XINPUT = 0x310B                  # receiver or cable, XInput mode
CONFIG_DESCRIPTOR = b'\x06\x7a\xff'  # usage page 0xFF7A, the vendor collection
# what the pad reports as its own id in the device-info answer: the receiver
# says 6013 and hands the requests to the pad behind it; a pad on a cable says 6012
DEVICE_RECEIVER, DEVICE_PAD = 0x6013, 0x6012

REPORT_SIZE = 64
CHUNK = 45
RECORD_SIZE = 1592
RETRIES = 30

CMD_WRITE, CMD_READ, CMD_COMMIT, CMD_REPORTS = 1, 2, 6, 7
CMD_SET_THEME, CMD_GET_THEME = 0x40, 0x41
COMMIT_KEY = 0x123                   # sub of CMD_COMMIT that stores the record in flash
COMMANDS = {CMD_WRITE: 'write', CMD_READ: 'read', CMD_COMMIT: 'commit',
            CMD_REPORTS: 'input reports off/on', CMD_SET_THEME: 'set light theme',
            CMD_GET_THEME: 'get light theme'}
WRITES = (CMD_WRITE, CMD_COMMIT, CMD_SET_THEME)

# fixed queries: (request, answer prefix)
Q_INFO = (b'\x81\x04\x00\x01', b'\x02\x04\x04\x00\x00\x01')
Q_PAD = (b'\x81\x04\x21\x01\x00\x00\x06', b'\x02\x04\x04\x00\x21\x01')
QUERIES = (Q_INFO, Q_PAD)

THEMES = {2: 'dynamic', 3: 'hotwheel', 4: 'custom', 5: 'off'}


class ProtocolError(Exception):
    pass


class NoReply(ProtocolError):
    """The pad is off, asleep or out of range of the receiver."""


class NotAnUltimate2(ProtocolError):
    """Something else answered on an 8BitDo vendor channel."""


def crc16(data):
    """CRC-16/MODBUS: reflected 0xA001, init 0xFFFF."""
    c = 0xFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return c


def frame(cmd, sub=0, data=b'', total=0, offset=0, length=None, with_crc=True):
    if cmd not in COMMANDS:
        raise ProtocolError(f'command 0x{cmd:x} is not on the allowlist')
    length = len(data) if length is None else length
    data = bytes(data).ljust(length, b'\0')
    body = b'\x04' + struct.pack('<HHHHII', cmd, sub, length, crc16(data) if with_crc else 0,
                                 total, offset) + data
    if len(body) + 1 > REPORT_SIZE:
        raise ProtocolError('request too long')
    return (b'\x81' + body).ljust(REPORT_SIZE, b'\0')


def parse_answer(report, cmd):
    """(length, data, offset) if `report` answers `cmd`, else None."""
    if len(report) >= 18 and report[0] == 2 and report[1] == 4 \
            and struct.unpack_from('<HH', report, 2) == (4, cmd):
        n = struct.unpack_from('<H', report, 6)[0]
        return n, bytes(report[18:18 + n]), struct.unpack_from('<I', report, 14)[0]
    return None


def _version(v):
    """Firmware versions travel as 100 x the version: 102 -> '1.02'."""
    return f'{v // 100}.{v % 100:02d}'


def _read_file(path, mode='r'):
    try:
        with open(path, mode) as f:
            return f.read()
    except OSError:
        return b'' if 'b' in mode else ''


def find_nodes(sys_root='/sys', dev_root='/dev'):
    """[(hidraw node, joystick node or None)] of every Ultimate 2 vendor channel."""
    out = []
    for d in sorted(glob.glob(sys_root + '/class/hidraw/hidraw*')):
        ue = _read_file(d + '/device/uevent')
        hid_id = next((l.partition('=')[2] for l in ue.splitlines() if l.startswith('HID_ID=')), '')
        try:
            _, vid, pid = (int(x, 16) for x in hid_id.split(':'))
        except ValueError:
            continue
        if vid != VID or pid != PID_XINPUT:
            continue
        if _read_file(d + '/device/report_descriptor', 'rb')[:3] != CONFIG_DESCRIPTOR:
            continue
        usb = os.path.dirname(os.path.dirname(os.path.realpath(d + '/device')))
        js = None
        for pat in ('/class/input/js*', '/class/input/event*'):
            for n in sorted(glob.glob(sys_root + pat)):
                if os.path.realpath(n + '/device').startswith(usb + '/'):
                    js = f'{dev_root}/input/{os.path.basename(n)}'
                    break
            if js:
                break
        out.append((f'{dev_root}/{os.path.basename(d)}', js))
    return out


def open_pad(only=None, **kw):
    """An open Ultimate 2 that has answered as one: the first, or the receiver
    at `only` when one of several is chosen."""
    error = None
    for path, js in find_nodes():
        if only is not None and path != only:
            continue
        pad = None
        try:
            pad = Ultimate2(path, js, **kw)
            pad.identify()
            return pad
        except (ProtocolError, OSError) as e:
            if pad is not None:
                pad.close()
            error = error or e
    raise error or ProtocolError('8BitDo Ultimate 2 not found: plug its 2.4 GHz receiver in '
                                 '(or the pad on a cable) in XInput mode')


class Ultimate2:
    def __init__(self, path, js=None, timeout=0.5, verbose=False):
        self.path, self.timeout, self.verbose = path, timeout, verbose
        self.info = {}
        self._confirmed = False
        self._poll = None
        if js:
            try:
                self._poll = os.open(js, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                pass                     # it may still answer; identify() tells
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self._drain()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        for fd in (self.fd, self._poll):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.fd = self._poll = None

    # ---- raw I/O --------------------------------------------------------
    def _drain(self):
        while select.select([self.fd], [], [], 0.02)[0]:
            os.read(self.fd, REPORT_SIZE)

    def _out(self, pkt):
        if self.verbose:
            print('>>', pkt[:24].hex(' '))
        os.write(self.fd, pkt)

    def _reports(self, timeout):
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            if not select.select([self.fd], [], [], left)[0]:
                return
            r = os.read(self.fd, REPORT_SIZE)
            if self.verbose:
                print('<<', r[:24].hex(' '))
            yield r

    def query(self, q, timeout=None):
        if q not in QUERIES:
            raise ProtocolError('query is not on the allowlist')
        req, want = q
        self._drain()
        self._out(req.ljust(REPORT_SIZE, b'\0'))
        for r in self._reports(self.timeout if timeout is None else timeout):
            if r.startswith(want):
                return r
        return None

    def request(self, cmd, sub=0, data=b'', total=0, offset=0, length=None, with_crc=True,
                timeout=None, check_offset=False):
        """Send one command; (length, data) of its answer, or None."""
        if cmd in WRITES and not self._confirmed:
            raise ProtocolError('refusing to write before the pad has answered as an Ultimate 2')
        self._out(frame(cmd, sub, data, total, offset, length, with_crc))
        for r in self._reports(self.timeout if timeout is None else timeout):
            a = parse_answer(r, cmd)
            if a and (not check_offset or a[2] == offset):
                return a[0], a[1]
        return None

    # ---- identity ---------------------------------------------------------
    def identify(self):
        """Ask who is there; only an Ultimate 2 (behind its receiver, or on a
        cable) is taken. Fills self.info."""
        r = self.query(Q_INFO)
        if r is None:
            raise NoReply('no answer on the 8BitDo vendor channel')
        device = r[22] | r[23] << 8
        info = {'firmware': _version(r[18] | r[19] << 8), 'device': device}
        if device == DEVICE_RECEIVER:
            st = self.pad_status()
            if st is None:
                raise NoReply('the receiver answered, but no Ultimate 2 is connected to it '
                              '(is the pad on?)')
            info.update(receiver_firmware=info.pop('firmware'), **st)
        elif device != DEVICE_PAD:
            raise NotAnUltimate2(f'the device reports id {device:04x}, not an Ultimate 2; '
                                 'refusing to touch it')
        a = self.request(CMD_READ, total=20, offset=0, length=20, check_offset=True)
        if not a or a[0] < 20:
            raise NoReply('the pad did not answer a read of its settings')
        self.info = info
        self._confirmed = True
        return info

    def pad_status(self):
        """Through the receiver: {'battery', 'firmware'} of the pad, or None."""
        r = self.query(Q_PAD, timeout=0.25)
        if r is None:
            return None
        return {'battery': r[18] if r[18] <= 100 else None, 'firmware': _version(r[19] | r[20] << 8)}

    # ---- light theme ------------------------------------------------------
    def get_theme(self):
        a = self.request(CMD_GET_THEME, with_crc=False)
        if not a or not a[0]:
            raise NoReply('the pad did not report its light theme')
        return a[1][0]

    def set_theme(self, theme):
        if theme not in THEMES:
            raise ProtocolError(f'unknown light theme {theme}')
        if self.request(CMD_SET_THEME, sub=theme, with_crc=False) is None:
            raise NoReply('the pad did not confirm the light theme')

    # ---- the record -------------------------------------------------------
    def read_record(self, size=RECORD_SIZE, start=0):
        buf, tries = bytearray(), 0
        while len(buf) < size:
            off = start + len(buf)
            a = self.request(CMD_READ, total=RECORD_SIZE, offset=off,
                             length=min(CHUNK, size - len(buf)), check_offset=True)
            if not a or a[0] == 0:
                tries += 1
                if tries >= RETRIES:
                    raise NoReply(f'read failed at offset {off}')
                continue
            tries = 0
            buf += a[1][:a[0]]
        return bytes(buf[:size])

    def _reports_on(self, on):
        self.request(CMD_REPORTS, sub=1 if on else 0, with_crc=False)

    def write_record(self, new, old):
        """Write the bytes where `new` differs from `old` (both whole records),
        check them by reading back, then store the record in flash.
        Returns the record read back after the save."""
        if len(new) != RECORD_SIZE or len(old) != RECORD_SIZE:
            raise ProtocolError('a record is exactly %d bytes' % RECORD_SIZE)
        diff = [i for i in range(RECORD_SIZE) if new[i] != old[i]]
        if not diff:
            return bytes(old)
        lo, hi = diff[0], diff[-1] + 1
        self._reports_on(False)
        try:
            off, tries = lo, 0
            while off < hi:
                a = self.request(CMD_WRITE, data=new[off:min(off + CHUNK, hi)],
                                 total=RECORD_SIZE, offset=off, check_offset=True)
                if not a or a[0] == 0:
                    tries += 1
                    if tries >= RETRIES:
                        raise NoReply(f'write failed at offset {off}')
                    continue
                tries = 0
                off += a[0]
            if self.read_record(hi - lo, lo) != bytes(new[lo:hi]):
                raise ProtocolError('the pad kept different bytes; nothing was saved to flash')
            time.sleep(0.1)
            if self.request(CMD_COMMIT, sub=COMMIT_KEY, with_crc=False, timeout=3.0) is None:
                raise NoReply('the pad did not confirm the save')
        finally:
            self._reports_on(True)
        return self.read_record()
