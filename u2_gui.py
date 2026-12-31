"""QML bridge for the 8BitDo Ultimate 2 Wireless (receiver 2dc8:310b).

The pad keeps everything in one config record with three profile slots
(vendors/eightbitdo/ultimate2). The pages edit one slot at a time and save it
as a whole: the bridge reads the record fresh, changes that slot, writes only
the bytes that differ, has the pad read them back before it stores them in
flash, and compares the slot it reads afterwards with what was asked for.

Device I/O runs on one worker thread, like the Tarantula Pro bridge. The first
time a pad shows up, its whole record is kept in the backup folder.
"""
import glob
import os
import queue
import threading
import time

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot

from vendors.eightbitdo.ultimate2 import config as c
from vendors.eightbitdo.ultimate2 import protocol as p

THEMES = [(2, 'Dynamic'), (3, 'Wheel'), (4, 'Custom'), (5, 'Off')]
OUTPUT_ORDER = ['A', 'B', 'X', 'Y', 'LB', 'RB', 'LT', 'RT', 'L3', 'R3', 'Select', 'Start', 'Home',
                'Menu', 'Screenshot', 'Up', 'Down', 'Left', 'Right', 'TurboSingle', 'TurboAuto',
                'LS_Up', 'LS_Down', 'LS_Left', 'LS_Right', 'RS_Up', 'RS_Down', 'RS_Left', 'RS_Right', 'None']
STATUS_EVERY = 60.0


def tr(text):
    return QCoreApplication.translate('UI', text)


def backup_dir():
    base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    return os.path.join(base, 'deadband', 'ultimate2')


def slot_matches(want, got):
    """Whether every value of `want` (a partial slot) is in `got`, compared as
    the pad stores it (combos in a fixed order, rumble as a float)."""
    for k, v in want.items():
        g = got.get(k)
        if isinstance(v, dict):
            if not isinstance(g, dict) or not slot_matches(v, g):
                return False
        elif isinstance(v, str) and ('+' in v or '+' in str(g)):
            if c.output_code(v) != c.output_code(g):
                return False
        elif isinstance(v, float) or isinstance(g, float):
            if g is None or abs(float(v) - float(g)) > 0.01:
                return False
        elif isinstance(v, str) and v.startswith('#'):
            if str(g).lower() != v.lower():
                return False
        elif isinstance(v, list):
            if [str(x).lower() for x in v] != [str(x).lower() for x in g or []]:
                return False
        elif v != g:
            return False
    return True


def usb_port(node):
    """Sort key: the hidraw node's place in the USB tree, stable across replugs."""
    return os.path.realpath('/sys/class/hidraw/' + os.path.basename(node) + '/device')


class Ultimate2Bridge(QObject):
    presenceChanged = Signal()
    stateChanged = Signal()
    devicesChanged = Signal()            # how many pads of this model, which one is shown
    busyChanged = Signal()
    message = Signal(str, bool)          # text, is_error
    _done = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._present = False
        self._nodes = ()
        self._chosen = None              # node picked when there are several, else the first that answers
        self._path = None                # node of the pad shown
        self._identifying = False
        self._busy = False
        self._pending = 0
        self._info = {}
        self._record = None              # config.Record of the last read
        self._theme = 0
        self._edit = 0                   # slot the pages edit
        self._last_status = 0.0
        self._jobs = queue.Queue()
        self._done.connect(self._on_done)
        threading.Thread(target=self._worker, daemon=True).start()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(2000)
        QTimer.singleShot(0, self._poll)

    # ---------------------------------------------------------------- worker
    def _worker(self):
        while True:
            fn, ok_msg, identify, nodes, chosen = self._jobs.get()
            result = {'ok_msg': ok_msg, 'identify': identify, 'nodes': nodes}
            try:
                with p.open_pad(chosen, timeout=0.5) as u:
                    result['path'] = u.path
                    result['info'] = dict(u.info)
                    result.update(fn(u) or {})
            except (p.ProtocolError, c.RecordError, OSError) as e:
                result['error'] = str(e)
            except Exception as e:              # a bug must not end the worker for good
                result['error'] = f'{type(e).__name__}: {e}'
            self._done.emit(result)

    def _submit(self, fn, ok_msg='', identify=False):
        self._pending += 1
        self._set_busy(True)
        self._jobs.put((fn, ok_msg, identify, self._nodes, self._chosen))

    def _set_busy(self, b):
        if b != self._busy:
            self._busy = b
            self.busyChanged.emit()

    @Slot(object)
    def _on_done(self, r):
        self._pending = max(0, self._pending - 1)
        self._set_busy(self._pending > 0)
        same = r['nodes'] == self._nodes
        if r.get('identify'):
            self._identifying = False
            if 'error' not in r and same:
                self._path = r.get('path')
                self._set_present(True)
                self.devicesChanged.emit()
        changed = False
        if 'info' in r and r['info'] != self._info:
            self._info = r['info']
            changed = True
        if 'record' in r:
            self._record = c.Record(r['record'])
            if not self._record.enabled(self._edit):
                self._edit = self._default_edit()
            changed = True
        if 'theme' in r:
            self._theme = r['theme']
            changed = True
        if changed:
            self.stateChanged.emit()
        if 'error' in r:
            if not r.get('identify'):
                self.message.emit(r['error'], True)
        elif r.get('mismatch'):
            self.message.emit(r['mismatch'], True)
        elif r.get('ok_msg'):
            self.message.emit(tr(r['ok_msg']), False)
        if r.get('backup'):
            self.message.emit(tr('Saved a backup of the controller settings to %1').replace('%1', r['backup']), False)

    def _default_edit(self):
        rec = self._record
        if rec is None:
            return 0
        if rec.cur_slot in range(c.SLOTS) and rec.enabled(rec.cur_slot):
            return rec.cur_slot
        return next((n for n in range(c.SLOTS) if rec.enabled(n)), 0)

    # ---------------------------------------------------------------- reads
    def _read_all(self, u):
        rec = u.read_record()
        out = {'record': rec, 'theme': u.get_theme()}
        os.makedirs(backup_dir(), exist_ok=True)
        if not glob.glob(os.path.join(backup_dir(), 'backup-*.bin')):
            path = os.path.join(backup_dir(), time.strftime('backup-%Y%m%d-%H%M%S-first.bin'))
            with open(path, 'wb') as f:
                f.write(rec)
            out['backup'] = path
        return out

    def _set_present(self, present):
        if present != self._present:
            self._present = present
            if not present:
                self._info, self._record = {}, None
            self.presenceChanged.emit()
            self.stateChanged.emit()

    @staticmethod
    def _current_nodes():
        out = []
        for path, _ in sorted(p.find_nodes(), key=lambda n: usb_port(n[0])):
            try:
                out.append((path, os.stat(path).st_ctime_ns))
            except OSError:
                pass
        return tuple(out)

    def _poll(self):
        nodes = self._current_nodes()
        if nodes != self._nodes:
            self._nodes = nodes
            if self._chosen not in [n for n, _ in nodes]:
                self._chosen = None
            self._set_present(False)
            self.devicesChanged.emit()
        if nodes and not self._present and not self._identifying:
            self._identifying = True
            self._submit(self._read_all, identify=True)
        elif self._present and not self._busy and time.monotonic() - self._last_status > STATUS_EVERY:
            self._last_status = time.monotonic()
            self._submit(lambda u: {})        # identify() refreshes battery and firmware

    # ---------------------------------------------------------------- several pads
    @Property(int, notify=devicesChanged)
    def deviceCount(self):
        return len(self._nodes)

    @Property(int, notify=devicesChanged)
    def deviceIndex(self):
        paths = [n for n, _ in self._nodes]
        cur = self._chosen or (self._path if self._present else None)
        return paths.index(cur) if cur in paths else -1

    @Slot(int)
    def selectDevice(self, i):
        """Show the pad behind the i-th receiver (USB port order)."""
        if not 0 <= i < len(self._nodes) or self._nodes[i][0] == self._chosen:
            return
        self._chosen = self._nodes[i][0]
        if self._present and self._path == self._chosen:     # already the one shown
            self.devicesChanged.emit()
            return
        self._set_present(False)
        self.devicesChanged.emit()
        self._poll()

    # ---------------------------------------------------------------- properties
    @Property(bool, notify=presenceChanged)
    def present(self):
        return self._present

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(int, notify=stateChanged)
    def battery(self):
        b = self._info.get('battery')
        return -1 if b is None else b

    @Property(str, notify=stateChanged)
    def firmware(self):
        return self._info.get('firmware', '')

    @Property(str, notify=stateChanged)
    def receiverFirmware(self):
        return self._info.get('receiver_firmware', '')

    @Property(int, notify=stateChanged)
    def theme(self):
        return self._theme

    @Property(list, constant=True)
    def themes(self):
        return [[t, tr(name)] for t, name in THEMES]

    @Property(int, notify=stateChanged)
    def curSlot(self):
        return self._record.cur_slot if self._record else c.DEFAULT_SLOT

    @Property(int, notify=stateChanged)
    def editSlot(self):
        return self._edit

    @Property(bool, notify=stateChanged)
    def hasProfiles(self):
        return bool(self._record) and any(self._record.enabled(n) for n in range(c.SLOTS))

    @Property(list, notify=stateChanged)
    def profiles(self):
        if not self._record:
            return []
        return [{'slot': n, 'enabled': self._record.enabled(n), 'name': self._record.slot(n)['name'],
                 'active': self._record.cur_slot == n} for n in range(c.SLOTS)]

    @Property('QVariantMap', notify=stateChanged)
    def slotData(self):
        if not self._record or not self._record.enabled(self._edit):
            return {}
        return self._record.slot(self._edit)

    @Property(list, constant=True)
    def buttons(self):
        return list(c.BUTTONS)

    @Property(list, constant=True)
    def extraButtons(self):
        return list(c.EXTRA_BUTTONS)

    @Property(list, constant=True)
    def outputs(self):
        return list(OUTPUT_ORDER)

    @Property(list, constant=True)
    def combinable(self):
        return list(c.COMBINABLE)

    @Property(list, constant=True)
    def gyroKeys(self):
        return list(c.GYRO_KEYS)

    @Property(str, constant=True)
    def backupFolder(self):
        return backup_dir()

    # ---------------------------------------------------------------- writes
    @staticmethod
    def _relight(u):
        """The pad shows new colours only when a theme is applied: apply the
        current one again (checked on a real pad: the wheel took its new
        colours right away)."""
        u.set_theme(u.get_theme())

    def _change(self, edit, ok_msg, check=None, relight=None):
        """Read the record, apply edit(Record), write the difference, then
        check(Record read back) -> mismatch text or ''. relight(Record read
        back) -> True re-applies the light theme, so new colours show."""
        def job(u):
            old = u.read_record()
            rec = c.Record(old)
            edit(rec)
            got = u.write_record(bytes(rec), old)
            if relight and relight(c.Record(got)):
                self._relight(u)
            r = {'record': got}
            bad = check(c.Record(got)) if check else ''
            if bad:
                r['mismatch'] = bad
            return r
        self._submit(job, ok_msg)

    @Slot()
    def refresh(self):
        self._submit(self._read_all)

    @Slot(int)
    def setEditSlot(self, n):
        if n in range(c.SLOTS) and n != self._edit:
            self._edit = n
            self.stateChanged.emit()

    @Slot(int, str)
    def createProfile(self, n, name):
        name = name.strip()[:16] or tr('Profile %1').replace('%1', str(n + 1))

        def edit(rec):
            rec.create_slot(n, name)
        self._edit = n
        self._change(edit, 'Profile created',
                     lambda rec: '' if rec.enabled(n) else tr('The controller did not keep the new profile'))

    @Slot(int)
    def deleteProfile(self, n):
        self._change(lambda rec: rec.delete_slot(n), 'Profile deleted',
                     lambda rec: tr('The controller kept the profile') if rec.enabled(n) else '')

    @Slot(int)
    def activateProfile(self, n):
        def edit(rec):
            rec.cur_slot = n
        self._change(edit, 'Profile activated',
                     lambda rec: '' if rec.cur_slot == n else tr('The controller kept another active profile'),
                     relight=lambda rec: True)

    @Slot(int, str)
    def renameProfile(self, n, name):
        name = name.strip()[:16]
        self._change(lambda rec: rec.set_slot(n, {'name': name}), 'Profile renamed',
                     lambda rec: '' if rec.slot(n)['name'] == name else tr('The controller kept another name'))

    @Slot('QVariantMap')
    def saveSlot(self, d):
        """d: any subset of slotData (sections are saved whole)."""
        n, want = self._edit, dict(d)
        try:
            probe = c.Record(bytes(self._record)) if self._record else None
            if probe is not None and probe.enabled(n):
                probe.set_slot(n, want)       # catch bad values before going to the pad
        except c.RecordError as e:
            self.message.emit(str(e), True)
            return
        self._change(lambda rec: rec.set_slot(n, want), 'Profile saved',
                     lambda rec: '' if slot_matches(want, rec.slot(n))
                     else tr('The controller kept different settings'),
                     relight=lambda rec: 'lights' in want and rec.cur_slot == n)

    @Slot(int)
    def setTheme(self, theme):
        def job(u):
            u.set_theme(theme)
            got = u.get_theme()
            r = {'theme': got}
            if got != theme:
                r['mismatch'] = tr('The controller kept another light theme')
            return r
        self._theme = theme
        self.stateChanged.emit()
        self._submit(job, 'Light theme set')

    @Slot()
    def backup(self):
        def job(u):
            rec = u.read_record()
            os.makedirs(backup_dir(), exist_ok=True)
            path = os.path.join(backup_dir(), time.strftime('backup-%Y%m%d-%H%M%S.bin'))
            with open(path, 'wb') as f:
                f.write(rec)
            return {'record': rec, 'backup': path}
        self._submit(job)

    @Property(list, notify=stateChanged)
    def backups(self):
        return sorted(glob.glob(os.path.join(backup_dir(), 'backup-*.bin')), reverse=True)

    @Slot(str)
    def restoreBackup(self, path):
        try:
            with open(path, 'rb') as f:
                want = f.read()
            c.Record(want)
        except (OSError, c.RecordError) as e:
            self.message.emit(str(e), True)
            return

        def job(u):
            got = u.write_record(want, u.read_record())
            self._relight(u)
            r = {'record': got}
            if got != want:
                r['mismatch'] = tr('The controller kept different settings')
            return r
        self._submit(job, 'Backup restored')
