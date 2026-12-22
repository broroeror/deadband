"""Glorious (Sinowealth-based) feature-report protocol and a guarded transport.

Every request is one 65-byte HID feature report on the mouse's vendor
interface (interface 2, usage page 0xFFFF), report id 0:

  0      report id       0
  1      status          filled in by the mouse (see STATUS_*)
  2      reserved        0
  3      target          2 = the mouse, 0 = the wireless receiver itself
  4      data size       how many argument bytes the command uses
  5      command class   0 general, 1 performance, 2 lighting, 3 buttons, 4 macros
  6      command id      top bit set = read, clear = write
  7..64  arguments       58 bytes

The host sends a request with SET_REPORT, waits a moment, then reads the
answer with GET_REPORT. The answer echoes target, class and id; byte 1 says
how it went, and a read's data starts at byte 7.
"""

import time

try:
    from . import models
except ImportError:                       # run as a script
    import models

REPORT_LEN = 65
ARGS_LEN = 58
TARGET_MOUSE = 0x02
TARGET_RECEIVER = 0x00

STATUS_BUSY = 0xa0
STATUS_OK = 0xa1
STATUS_FAILED = 0xa2
STATUS_UNSUPPORTED = 0xa3
STATUS_NO_MOUSE = 0xa4
STATUS_NAMES = {STATUS_BUSY: 'busy', STATUS_OK: 'ok', STATUS_FAILED: 'failed',
                STATUS_UNSUPPORTED: 'not supported',
                STATUS_NO_MOUSE: 'the receiver cannot find the mouse (off, asleep, or on its cable)'}


class GloriousError(Exception):
    """The mouse answered, but not with "ok"."""

    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


class NoMouse(GloriousError):
    """The wireless receiver answered for a mouse it cannot reach."""


class ReplyMismatch(GloriousError):
    """The answer was for a different command (another program is using the mouse)."""


class WriteRefused(PermissionError):
    """A write command on a link opened read-only."""


def is_read(cmd):
    return bool(cmd & 0x80)


def build(cls, cmd, args=b'', size=None, target=TARGET_MOUSE):
    """One 65-byte request, report id byte included."""
    args = bytes(args)
    if len(args) > ARGS_LEN:
        raise ValueError(f'arguments too long ({len(args)} > {ARGS_LEN})')
    if not (0 <= cls <= 0xff and 0 <= cmd <= 0xff):
        raise ValueError(f'bad command {cls!r}/{cmd!r}')
    size = len(args) if size is None else size
    if not 0 <= size <= ARGS_LEN:
        raise ValueError(f'bad data size {size}')
    f = bytearray(REPORT_LEN)
    f[3] = target
    f[4] = size
    f[5] = cls
    f[6] = cmd
    f[7:7 + len(args)] = args
    return bytes(f)


def parse(raw):
    """An answer as a dict. Accepts the 65-byte report (with report id) or the
    64-byte one without it."""
    raw = bytes(raw)
    if len(raw) == REPORT_LEN - 1:
        raw = b'\x00' + raw
    if len(raw) < REPORT_LEN:
        raise GloriousError(f'short reply ({len(raw)} bytes)')
    return {'status': raw[1], 'target': raw[3], 'size': raw[4],
            'cls': raw[5], 'cmd': raw[6], 'data': raw[7:7 + ARGS_LEN]}


class Link:
    """Talks to the vendor interface of a Glorious mouse or its receiver.

    Read-only unless opened with allow_writes=True: a write command (top bit
    of the id clear) raises WriteRefused before anything is sent."""

    def __init__(self, dev, allow_writes=False, sleep=None, wait=0.06):
        self.dev = dev
        self.allow_writes = allow_writes
        self.wait = wait
        self._sleep = sleep or (lambda s: time.sleep(s))

    def ask(self, cls, cmd, args=b'', size=None, target=TARGET_MOUSE, tries=8):
        """Send one command and return the answer's data bytes (58 of them).

        Like Glorious's own software: "busy" means ask again, "failed" means
        send the request again. Raises GloriousError for "not supported",
        NoMouse when the receiver cannot reach the mouse."""
        if not is_read(cmd) and not self.allow_writes:
            raise WriteRefused(f'command {cls:02x}/{cmd:02x} writes; this link is read-only')
        frame = build(cls, cmd, args, size, target)
        self.dev.send_feature_report(frame)
        reply = mismatched = None
        for i in range(tries):
            self._sleep(self.wait if i == 0 else 0.04)
            reply = parse(self.dev.get_feature_report(0, REPORT_LEN))
            st = reply['status']
            if st == STATUS_BUSY:
                continue
            if (reply['cls'], reply['cmd']) != (cls, cmd):
                # Over the receiver the mouse also sends things on its own
                # (battery updates), which can take the answer's place: ask again.
                mismatched = reply
                self.dev.send_feature_report(frame)
                continue
            if st == STATUS_OK:
                return reply['data']
            if st == STATUS_FAILED:
                self.dev.send_feature_report(frame)
                continue
            if st == STATUS_NO_MOUSE:
                raise NoMouse(f'{cls:02x}/{cmd:02x}: {STATUS_NAMES[st]}', st)
            raise GloriousError(f'{cls:02x}/{cmd:02x}: {STATUS_NAMES.get(st, f"status 0x{st:02x}")}', st)
        if mismatched is not None and (reply['cls'], reply['cmd']) != (cls, cmd):
            raise ReplyMismatch(
                f'answers kept coming for {reply["cls"]:02x}/{reply["cmd"]:02x}, not {cls:02x}/{cmd:02x} '
                '(is another program using the mouse?)', reply['status'])
        raise GloriousError(f'{cls:02x}/{cmd:02x}: no "ok" after {tries} tries',
                            reply['status'] if reply else None)

    def read(self, setting, *args, target=TARGET_MOUSE):
        """Read one setting from models.SETTINGS by name."""
        if setting in models.WRITE_ONLY:
            raise GloriousError(f'{setting} cannot be read back from this mouse')
        cls, cmd = models.SETTINGS[setting][:2]
        return self.ask(cls, cmd | 0x80, bytes(args), size=ARGS_LEN, target=target)

    def write(self, setting, data, target=TARGET_MOUSE):
        """Write one setting from models.SETTINGS by name; `data` is laid out
        exactly like that setting's read answer (profile byte first where
        there is one), trimmed to the setting's size."""
        cls, cmd = models.SETTINGS[setting][:2]
        data = bytes(data)[:models.write_size(setting, data)]
        return self.ask(cls, cmd, data, size=len(data), target=target)
