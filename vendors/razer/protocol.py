"""Razer feature-report protocol: framing, checksum, and a guarded transport.

Report layout (90 bytes, sent as HID feature report 0):

  0      status          0 new / 1 busy / 2 ok / 3 failed / 4 timeout / 5 not supported
  1      transaction id  0x1f for the Basilisk V3 family
  2-3    remaining packets (big endian, 0 for single reports)
  4      protocol type   0
  5      data size       how many argument bytes the command uses (in and out)
  6      command class
  7      command id      top bit set = read, clear = write
  8-87   arguments       80 bytes
  88     checksum        XOR of bytes 2..87
  89     reserved        0

A command is written here as one 16-bit number, class << 8 | id, so
0x0485 is class 0x04 (sensor), id 0x85 (read DPI).

The host sends a report with SET_REPORT, then polls GET_REPORT until the
status says ok (or failed). The reply echoes class and id; a reply for some
other command means another program is talking to the mouse at the same time.
"""

import time

REPORT_LEN = 90
ARGS_LEN = 80
DEFAULT_TXN = 0x1f

STATUS_NEW, STATUS_BUSY, STATUS_OK, STATUS_FAILED, STATUS_TIMEOUT, STATUS_UNSUPPORTED = range(6)
STATUS_NAMES = {0: 'new', 1: 'busy', 2: 'ok', 3: 'failed', 4: 'timeout', 5: 'not supported'}


class RazerError(Exception):
    """The mouse answered, but not with "ok"."""

    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


class ReplyMismatch(RazerError):
    """The reply was for a different command (another program is using the mouse)."""


class WriteRefused(PermissionError):
    """A write command on a link opened read-only."""


def is_read(cmd):
    return bool(cmd & 0x80)


def checksum(frame):
    x = 0
    for b in frame[2:88]:
        x ^= b
    return x


def build(cmd, args=b'', size=None, txn=DEFAULT_TXN):
    """One 90-byte request. `size` is the command's full data size (the
    arguments sent plus the bytes the mouse fills in); it defaults to len(args)."""
    args = bytes(args)
    if len(args) > ARGS_LEN:
        raise ValueError(f'arguments too long ({len(args)} > {ARGS_LEN})')
    if not 0 <= cmd <= 0xffff:
        raise ValueError(f'bad command {cmd!r}')
    size = len(args) if size is None else size
    if not len(args) <= size <= ARGS_LEN:
        raise ValueError(f'bad data size {size}')
    f = bytearray(REPORT_LEN)
    f[1] = txn
    f[5] = size
    f[6] = cmd >> 8
    f[7] = cmd & 0xff
    f[8:8 + len(args)] = args
    f[88] = checksum(f)
    return bytes(f)


def parse(raw):
    """A reply as a dict. Accepts the 90-byte report with or without the
    leading report-id byte that hidapi includes."""
    raw = bytes(raw)
    if len(raw) == REPORT_LEN + 1:
        raw = raw[1:]
    if len(raw) < REPORT_LEN:
        raise RazerError(f'short reply ({len(raw)} bytes)')
    return {
        'status': raw[0],
        'txn': raw[1],
        'size': raw[5],
        'cmd': raw[6] << 8 | raw[7],
        'args': raw[8:8 + ARGS_LEN],
        'crc_ok': checksum(raw) == raw[88],
    }


class Link:
    """Talks to one HID interface of a Razer mouse.

    Read-only unless opened with allow_writes=True: a write command (top bit
    of the id clear) raises WriteRefused before anything is sent."""

    def __init__(self, dev, txn=DEFAULT_TXN, allow_writes=False, sleep=None):
        self.dev = dev
        self.txn = txn
        self.allow_writes = allow_writes
        self._sleep = sleep or (lambda s: time.sleep(s))

    def ask(self, cmd, args=b'', size=None, polls=15):
        """Send one command and return its argument bytes (the first `size`
        of them). Raises RazerError when the mouse answers failed /
        not supported / timeout, or never stops being busy."""
        if not is_read(cmd) and not self.allow_writes:
            raise WriteRefused(f'command {cmd:04x} writes; this link is read-only')
        frame = build(cmd, args, size, self.txn)
        n = frame[5]
        self.dev.send_feature_report(b'\x00' + frame)
        reply = None
        for i in range(polls):
            self._sleep(0.01 * (i + 1))
            reply = parse(self.dev.get_feature_report(0, REPORT_LEN + 1))
            if reply['cmd'] != cmd:
                raise ReplyMismatch(
                    f'reply was for {reply["cmd"]:04x}, not {cmd:04x} '
                    '(is another program using the mouse?)', reply['status'])
            if reply['status'] == STATUS_OK:
                return reply['args'][:n]
            if reply['status'] in (STATUS_BUSY, STATUS_NEW):
                continue
            raise RazerError(f'{cmd:04x}: {STATUS_NAMES.get(reply["status"], reply["status"])}',
                             reply['status'])
        raise RazerError(f'{cmd:04x}: still busy after {polls} polls',
                         reply['status'] if reply else None)
