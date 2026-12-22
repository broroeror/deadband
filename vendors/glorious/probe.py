"""Read-only probe and backup for Glorious wireless mice.

Reads what the mouse is and every setting of its three onboard profiles
(except lighting, which the mouse cannot report),
and prints it as report lines (deadband --doctor --probe), or saves it as a
backup file that restore.py can write back. Only READ commands are sent:
the Link is opened read-only, so a write would raise before reaching the
mouse.

On its own:   python3 vendors/glorious/probe.py [--backup FILE]
"""

import datetime
import json
import os
import sys

try:
    from . import macros, models, protocol
except ImportError:                       # run as a script
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import macros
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

BACKUP_FORMAT = 'deadband-glorious-backup-1'


def find_interfaces():
    """The vendor interface of every known Glorious mouse or receiver, cable first."""
    found = [d for d in hid.enumerate(models.VENDOR_ID, 0)
             if d.get('product_id') in models.MICE
             and d.get('interface_number') == models.CONTROL_INTERFACE]
    found.sort(key=lambda d: (models.MICE[d['product_id']][1] != 'cable', d['product_id']))
    return found


def open_link(info, allow_writes=False):
    dev = hid.device()
    dev.open_path(info['path'])
    return dev, protocol.Link(dev, allow_writes=allow_writes)


def read_all(link):
    """Every setting as {name: hex} (global) and {profile: {name: hex}}.
    Raises protocol.NoMouse when a receiver cannot reach its mouse."""
    def h(b):
        return bytes(b).hex()
    out = {'global': {}, 'profiles': {}}
    out['global']['firmware'] = h(link.ask(*models.FIRMWARE, size=3)[:7])
    out['global']['battery'] = h(link.ask(*models.BATTERY, size=2)[:2])
    for name in ('profile', 'sleep', 'poll', 'lift_off'):
        out['global'][name] = h(link.read(name)[:models.write_size(name, b'\0\0')])
    for p in models.PROFILES:
        prof = {}
        for name in ('dpi_stages', 'active_dpi', 'dpi_colors', 'debounce'):
            d = link.read(name, p)
            prof[name] = h(d[:models.write_size(name, d)])
        prof['buttons'] = {f'{b:02x}': h(link.read('button', p, b)[:10]) for b in models.BUTTONS}
        out['profiles'][str(p)] = prof
    # macros the buttons play, by slot (several buttons may share one)
    out['macros'] = {}
    for prof in out['profiles'].values():
        for rec in prof['buttons'].values():
            m = macros.record_macro(bytes.fromhex(rec)[3:10])
            if m and str(m[1]) not in out['macros']:
                data = macros.read_slot(link, m[1])
                if data is not None:
                    out['macros'][str(m[1])] = data.hex()
    return out


def backup(link, pid):
    data = read_all(link)
    data.update({'format': BACKUP_FORMAT, 'vendor': f'{models.VENDOR_ID:04x}', 'product': f'{pid:04x}',
                 'model': models.MICE.get(pid, ('?', '?'))[0],
                 'saved': datetime.datetime.now().isoformat(timespec='seconds')})
    return data


def describe_lines(data):
    g = data['global']
    fw = bytes.fromhex(g['firmware'])
    bat = bytes.fromhex(g['battery'])
    out = [f'- firmware {".".join(str(x) for x in fw[0:4])}',
           f'- battery {bat[1]}%' + (' (charging)' if bat[0] else ''),
           f'- active {models.decode("profile", bytes.fromhex(g["profile"]))}, '
           f'poll rate {models.decode("poll", bytes.fromhex(g["poll"]))}, '
           f'lift-off {models.decode("lift_off", bytes.fromhex(g["lift_off"]))}, '
           f'sleep {models.decode("sleep", bytes.fromhex(g["sleep"]))}',
           '- lighting: the mouse cannot report it (it only accepts new settings)']
    for p, prof in data['profiles'].items():
        def dec(name):
            return models.decode(name, bytes.fromhex(prof[name]))
        out.append(f'- profile {p}:')
        out.append(f'    DPI stages: {dec("dpi_stages")} (active {dec("active_dpi")})')
        out.append(f'    DPI colours: {dec("dpi_colors")}')
        out.append(f'    debounce {dec("debounce")}')
        for b, rec in prof['buttons'].items():
            name = models.BUTTONS.get(int(b, 16), f'button {b}')
            out.append(f'    {name}: {models.decode("button", bytes.fromhex(rec))}')
    return out


def probe_lines():
    out = ['### Probe: Glorious mouse']
    try:
        infos = find_interfaces()
    except Exception as e:
        return out + [f'- HID lookup failed: {e!r}']
    if not infos:
        return out + ['- no supported Glorious mouse found']
    for info in infos:
        pid = info['product_id']
        tag = f'258a:{pid:04x}'
        try:
            dev, link = open_link(info)
        except OSError as e:
            out.append(f'- {tag}: could not open ({e}); permission? see the Glorious access rule in the README')
            continue
        try:
            out.append(f'- {tag}: {models.describe(pid)}')
            out += describe_lines(read_all(link))
            return out
        except protocol.NoMouse:
            out.append(f'- {tag}: receiver found, but it cannot reach the mouse (off, asleep, or on its cable)')
        except (protocol.GloriousError, OSError) as e:
            out.append(f'- {tag}: {e}')
        finally:
            dev.close()
    return out


def main(argv):
    if '--backup' in argv:
        path = argv[argv.index('--backup') + 1]
        for info in find_interfaces():
            dev, link = open_link(info)
            try:
                data = backup(link, info['product_id'])
            except protocol.NoMouse:
                continue
            finally:
                dev.close()
            with open(path, 'w') as f:
                json.dump(data, f, indent=1)
            print(f'saved {path}')
            return 0
        print('no Glorious mouse answered')
        return 1
    print('\n'.join(probe_lines()))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
