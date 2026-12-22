"""Write a backup from probe.py back to a Glorious mouse.

Lighting is not in a backup (the mouse cannot report it). Sends each
setting exactly as it was read, then reads everything back and
returns the settings that still differ (empty when the restore took).

On its own:   python3 vendors/glorious/restore.py BACKUP_FILE
"""

import json
import os
import sys

try:
    from . import macros, models, probe, protocol
except ImportError:                       # run as a script
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import macros
    import models
    import probe
    import protocol

SKIP = {'firmware', 'battery'}


def writes(data):
    """(setting, bytes) in the order they are sent; the active profile last."""
    g = data['global']
    out = [(name, bytes.fromhex(g[name])) for name in ('sleep', 'poll', 'lift_off')]
    for p in sorted(data['profiles']):
        prof = data['profiles'][p]
        for name in ('dpi_stages', 'dpi_colors', 'active_dpi', 'debounce'):
            out.append((name, bytes.fromhex(prof[name])))
        for b in sorted(prof['buttons']):
            out.append(('button', bytes.fromhex(prof['buttons'][b])))
    out.append(('profile', bytes.fromhex(g['profile'])))
    return out


def differences(want, got):
    diff = []
    for k, v in want['global'].items():
        if k not in SKIP and got['global'].get(k) != v:
            diff.append(f'{k}: {got["global"].get(k)} (backup {v})')
    for p, prof in want['profiles'].items():
        gp = got['profiles'].get(p, {})
        for k, v in prof.items():
            if k == 'buttons':
                for b, rec in v.items():
                    if gp.get('buttons', {}).get(b) != rec:
                        diff.append(f'profile {p} button {b}: {gp.get("buttons", {}).get(b)} (backup {rec})')
            elif gp.get(k) != v:
                diff.append(f'profile {p} {k}: {gp.get(k)} (backup {v})')
    for slot, raw in want.get('macros', {}).items():
        if got.get('macros', {}).get(slot) != raw:
            diff.append(f'macro slot {slot} differs')
    return diff


def restore(link, data):
    if data.get('format') != probe.BACKUP_FORMAT:
        raise ValueError('not a Deadband Glorious backup')
    # macros first, so the buttons that play them never point at an empty slot
    for slot, raw in sorted(data.get('macros', {}).items(), key=lambda kv: int(kv[0])):
        for cls, cmd, args in macros.write_commands(int(slot), bytes.fromhex(raw)):
            link.ask(cls, cmd, args, size=len(args))
    for name, value in writes(data):
        link.write(name, value)
    return differences(data, probe.read_all(link))


def main(argv):
    with open(argv[0]) as f:
        data = json.load(f)
    for info in probe.find_interfaces():
        if f'{info["product_id"]:04x}' not in (data['product'], ) and \
                models.MICE.get(info['product_id'], ('',))[0] != data.get('model'):
            continue
        dev, link = probe.open_link(info, allow_writes=True)
        try:
            diff = restore(link, data)
        except protocol.NoMouse:
            continue
        finally:
            dev.close()
        print('restored, and every setting reads back the same' if not diff
              else 'restored, but these still differ:\n  ' + '\n  '.join(diff))
        return 0 if not diff else 1
    print('no matching Glorious mouse answered')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
