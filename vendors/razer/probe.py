"""Read-only probe for Razer Basilisk V3 Pro mice.

Asks the mouse what it is and how each onboard profile is set up, and prints
it as report lines for a bug report or a remote test session. It only sends
READ commands: the Link below is opened read-only, so a write command would
raise before reaching the mouse. The serial number is never read.

Run with Deadband closed:   deadband --doctor --probe
or on its own:              python3 vendors/razer/probe.py
"""

import os
import sys

try:
    from . import models, protocol
except ImportError:                       # run as a script
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import models
    import protocol

try:
    import hidcompat as hid
except ImportError:
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))))
        import hidcompat as hid
    except ImportError:
        import hid

TXN_CANDIDATES = (0x1f, 0xff, 0x3f)        # 0x1f is the V3 family's; the others are common on older Razers


def find_interfaces():
    """Every HID interface of a known Razer mouse, the usual control
    interface first."""
    found = []
    for d in hid.enumerate(models.VENDOR_ID, 0):
        if d.get('product_id') in models.MICE:
            found.append(d)
    found.sort(key=lambda d: (d.get('interface_number') != models.control_interface(d.get('product_id')),
                              d.get('product_id'), d.get('interface_number', -1)))
    return found


def other_drivers():
    """OpenRazer's kernel driver or daemon can talk to the mouse at the same time."""
    notes = []
    if os.path.isdir('/sys/bus/hid/drivers/razermouse'):
        notes.append('OpenRazer kernel driver (razermouse) is loaded')
    try:
        for pid in os.listdir('/proc'):
            if pid.isdigit():
                try:
                    with open(f'/proc/{pid}/comm') as f:
                        if f.read().strip() in ('openrazer-daemo', 'openrazer-daemon'):
                            notes.append('the OpenRazer daemon is running')
                            break
                except OSError:
                    pass
    except OSError:
        pass
    return notes


def _open(path):
    dev = hid.device()
    dev.open_path(path)
    return dev


def _connect(info):
    """(device, link, firmware bytes) on the first transaction id that answers, else (None, None, error)."""
    path = info['path']
    try:
        dev = _open(path)
    except OSError as e:
        return None, None, f'could not open ({e}); permission? see the Razer access rule in the README'
    last = None
    for txn in TXN_CANDIDATES:
        link = protocol.Link(dev, txn=txn)
        try:
            fw = link.ask(0x0081, size=4)
            return dev, link, fw
        except (protocol.RazerError, OSError) as e:
            last = e
    dev.close()
    return None, None, f'no answer ({last})'


def _try(link, cmd, args=b'', size=None):
    try:
        return link.ask(cmd, args, size), None
    except (protocol.RazerError, OSError) as e:
        return None, str(e)


def _profile_lines(link, p, buttons):
    out = [f'- {models.PROFILE_NAMES.get(p, f"profile {p}")}:']
    b = bytes([p])
    r, err = _try(link, 0x008e, b, 2)
    if r is not None:
        out.append(f'    poll rate: {models.POLL_DELAY_HZ.get(r[1], f"delay code {r[1]}")}'
                   + (' Hz' if r[1] in models.POLL_DELAY_HZ else ''))
    else:
        out.append(f'    poll rate: {err}')
    r, err = _try(link, 0x0485, b, 7)
    out.append(f'    DPI now: {int.from_bytes(r[1:3], "big")} x {int.from_bytes(r[3:5], "big")}'
               if r is not None else f'    DPI now: {err}')
    r, err = _try(link, 0x0486, b, 38)
    if r is not None:
        active, count = r[1], r[2]
        stages = []
        for i in range(min(count, 5)):
            s = r[3 + 7 * i: 10 + 7 * i]
            stages.append(f'#{s[0]} {int.from_bytes(s[1:3], "big")}x{int.from_bytes(s[3:5], "big")}')
        out.append(f'    DPI stages ({count}, active #{active}): {", ".join(stages)}')
    else:
        out.append(f'    DPI stages: {err}')
    wheel = []
    for cmd, name in ((0x0294, 'free-spin'), (0x0296, 'acceleration'), (0x0297, 'smart reel')):
        r, err = _try(link, cmd, b, 2)
        wheel.append(f'{name} {r[1]}' if r is not None else f'{name} ?')
    out.append('    wheel: ' + ', '.join(wheel))
    for region, rname in models.LED_REGIONS.items():
        r, err = _try(link, 0x0f82, bytes([p, region]), 12)
        r2, _ = _try(link, 0x0f84, bytes([p, region]), 3)
        if r is not None:
            out.append(f'    light {rname}: effect {r[2:].hex(" ")}'
                       + (f', brightness {r2[2]}' if r2 is not None else ''))
        else:
            out.append(f'    light {rname}: {err}')
    for layer in (0, 1):
        for btn in buttons:
            r, err = _try(link, 0x028c, bytes([p, btn, layer]), 10)
            name = models.BUTTONS.get(btn, f'button 0x{btn:02x}')
            tag = 'Hypershift ' if layer else ''
            if r is not None:
                rec = r[3:10]
                out.append(f'    {tag}{name}: {models.describe_function(rec)}  ({rec.hex(" ")})')
            else:
                out.append(f'    {tag}{name}: {err}')
    return out


def probe_lines():
    out = ['### Probe: Razer mouse']
    for note in other_drivers():
        out.append(f'- note: {note}; it may talk to the mouse at the same time')
    try:
        infos = find_interfaces()
    except Exception as e:
        return out + [f'- HID lookup failed: {e!r}']
    if not infos:
        return out + ['- no supported Razer mouse found']
    seen = sorted({(d['product_id'], d.get('interface_number', -1)) for d in infos})
    out.append('- interfaces: ' + ', '.join(f'1532:{p:04x} if{i}' for p, i in seen))
    dev = link = None
    for info in infos:
        dev, link, fw = _connect(info)
        tag = f'1532:{info["product_id"]:04x} if{info.get("interface_number", -1)}'
        if dev is None:
            out.append(f'- {tag}: {fw}')
            continue
        out.append(f'- {tag} answered: {models.describe(info["product_id"])}, '
                   f'transaction id 0x{link.txn:02x}, firmware {fw.hex(" ")}')
        break
    if link is None:
        return out
    try:
        r, err = _try(link, 0x0084, size=2)
        out.append(f'- device mode: {r.hex(" ")}' if r is not None else f'- device mode: {err}')
        r, err = _try(link, 0x0780, size=2)
        r2, _ = _try(link, 0x0784, size=2)
        if r is not None:
            out.append(f'- battery: {round(r[1] * 100 / 255)}%'
                       + (f', charging {r2[1]}' if r2 is not None else ''))
        else:
            out.append(f'- battery: {err}')
        r, err = _try(link, 0x068e, size=14)
        out.append(f'- flash usage: {r.hex(" ")}' if r is not None else f'- flash usage: {err}')
        r, err = _try(link, 0x0680, size=2)
        out.append(f'- macros stored: {int.from_bytes(r, "big")}' if r is not None else f'- macros: {err}')

        total, err = _try(link, 0x058a, size=1)
        count, _ = _try(link, 0x0580, size=1)
        profiles = []
        if count is not None:
            lst, _ = _try(link, 0x0581, size=1 + count[0])
            if lst is not None:
                profiles = [x for x in lst[1:] if 1 <= x <= 5]
        out.append(f'- profiles: total {total[0] if total else "?"}, '
                   f'enabled {count[0] if count else "?"}, list {profiles or "?"}')

        # which button numbers exist (normal layer, profile 1): reads only
        found = []
        for btn in range(0x01, 0x71):
            r, _ = _try(link, 0x028c, bytes([1, btn, 0]), 10)
            if r is not None:
                found.append(btn)
        extra = [b for b in found if b not in models.BUTTONS]
        missing = [b for b in models.BUTTONS if b not in found]
        out.append(f'- buttons answering: {" ".join(f"{b:02x}" for b in found) or "none"}'
                   + (f'; not in our table: {" ".join(f"{b:02x}" for b in extra)}' if extra else '')
                   + (f'; in our table but silent: {" ".join(f"{b:02x}" for b in missing)}' if missing else ''))
        buttons = found or list(models.BUTTONS)
        for p in [models.PROFILE_DIRECT] + (profiles or [1]):
            out += _profile_lines(link, p, buttons)
    finally:
        dev.close()
    return out


if __name__ == '__main__':
    print('\n'.join(probe_lines()))
