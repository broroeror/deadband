"""
GloriousBridge -- the Glorious Model D Wireless for the mouse pages.
=====================================================================
Offers the same properties and slots as MouseBridge (the G502 X), so the
Buttons / DPI pages, the profile bar, the pending bar and Game profiles work
unchanged through MouseHub, plus what this mouse has and the G502 X doesn't:
lift-off, debounce, sleep timer, 1-6 DPI stages, and lighting.

Everything but lighting is read from the mouse (vendors/glorious). Lighting
is write-only on this mouse -- it takes new settings but cannot report them --
so the Lights page shows what Deadband last sent, kept per profile in
QSettings and labelled as such.

Device I/O runs on a worker thread (a full read is about a second over the
cable, three over the receiver); results come back through private signals.
Edits are staged and written together by apply(), then read back.
"""

import json
import os
import threading

from PySide6.QtCore import QObject, Signal, Property, Slot, QTimer, QUrl, QSettings

import sys

_LOGI = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendors', 'logitech')
if _LOGI not in sys.path:                      # macros.py imports its siblings by bare name
    sys.path.insert(0, _LOGI)

from vendors.glorious import models, probe, protocol, restore   # noqa: E402
from vendors.glorious import macros as gmacros                  # noqa: E402
from vendors.logitech import macros as keymap                   # noqa: E402

BUTTON_NAMES = {1: 'Left Click', 2: 'Right Click', 3: 'Wheel Click', 4: 'Back',
                5: 'Forward', 0x10: 'Wheel Up', 0x11: 'Wheel Down', 0x14: 'DPI Button'}
BUTTON_GROUPS = [('Clicks', [1, 2, 3]), ('Wheel', [0x10, 0x11]), ('DPI', [0x14]), ('Thumb', [5, 4])]
REPORT_RATES = [125, 250, 500, 1000]
RATE_CODES = {hz: code for code, hz in models.POLL_CODES.items()}
DPI_MIN, DPI_MAX, DPI_STEP = 100, 19000, 50
MAX_STAGES = 6
SLEEP_CHOICES = [1, 2, 3, 5, 10, 15, 30, 0]          # minutes; 0 = never
DEBOUNCE_RANGE = (0, 16)

# Lighting effects: firmware code, name, colour slots, whether speed applies.
EFFECTS = [
    {'code': 0, 'name': 'Off', 'colors': 0, 'speed': False},
    {'code': 1, 'name': 'Glorious mode', 'colors': 0, 'speed': True},
    {'code': 2, 'name': 'Seamless breathing', 'colors': 0, 'speed': True},     # + an ff byte, see led_message
    {'code': 3, 'name': 'Breathing', 'colors': 1, 'speed': True},
    {'code': 4, 'name': 'Single colour', 'colors': 1, 'speed': False},
    {'code': 5, 'name': 'Breathing single colour', 'colors': 1, 'speed': True},
    {'code': 6, 'name': 'Tail', 'colors': 0, 'speed': True},
    {'code': 7, 'name': 'Rave', 'colors': 2, 'speed': True},
    {'code': 8, 'name': 'Wave', 'colors': 0, 'speed': True},
]
EFFECT_BY_CODE = {e['code']: e for e in EFFECTS}
LIGHTS_KEY = 'glorious/lights/{model}/{profile}'
BRIGHTNESS_KEY = 'glorious/lights/{model}/brightness'

_USAGE_NAMES = {}
for _n, _u in getattr(keymap, '_NAMED', {}).items():
    _USAGE_NAMES.setdefault(_u, _n.capitalize() if len(_n) > 1 else _n.upper())
for _i in range(26):
    _USAGE_NAMES[0x04 + _i] = chr(ord('A') + _i)
for _i in range(9):
    _USAGE_NAMES[0x1E + _i] = str(_i + 1)
_USAGE_NAMES[0x27] = '0'
_MODS = [(0x01, 'Ctrl'), (0x02, 'Shift'), (0x04, 'Alt'), (0x08, 'Meta')]


def speed_to_fw(effect, speed):
    """UI speed 0..100 (100 fastest) -> the firmware's value, as Glorious computes it."""
    speed = max(0, min(100, int(speed)))
    return int((105 - speed) * 2) if effect in (7, 8) else int((105 - speed) / 5)


def led_message(profile, lights):
    """(args, size) for the lighting effect command (class 2, cmd 0) from
    {'effect', 'speed', 'color', 'color2'}. Layout as mxw (MIT) sends it:
    [profile, ff, effect, 0, speed, colours...], size 5 + 3 per colour.
    Seamless breathing also needs an ff after the speed (not counted in the
    size); without it the effect doesn't run."""
    eff = EFFECT_BY_CODE[int(lights['effect'])]
    cols = [lights.get('color') or '#ff0000', lights.get('color2') or '#0000ff'][:eff['colors']]
    data = bytes([profile, 0xff, eff['code'], 0, speed_to_fw(eff['code'], lights.get('speed', 50))])
    data += b''.join(bytes.fromhex(c[1:7]) for c in cols)
    size = len(data)
    if eff['code'] == 2:
        data += b'\xff'
    return data, size


def record_for_spec(spec):
    """A Deadband binding spec -> the 7-byte Glorious function record.
    Raises ValueError for one this mouse can't do."""
    def rec(*b):
        return bytes(b) + bytes(7 - len(b))
    if spec == 'disabled':
        return rec(0x00)
    if spec.startswith('mouse:'):
        n = int(spec[6:])
        if not 1 <= n <= 5:
            raise ValueError(f'mouse button {n}')
        return rec(0x01, 0x01, n)
    if spec == 'scroll-up':
        return rec(0x01, 0x01, 0x10)
    if spec == 'scroll-down':
        return rec(0x01, 0x01, 0x11)
    if spec == 'dpi-up':
        return rec(0x07, 0x01, 0x01)
    if spec == 'dpi-down':
        return rec(0x07, 0x01, 0x02)
    if spec == 'dpi-cycle':
        return rec(0x07, 0x01, 0x06)
    if spec == 'profile-cycle':
        return rec(0x08, 0x01, 0x04)
    if spec == 'battery':
        return rec(0x0c, 0x01, 0x01)
    if spec.startswith('media:'):
        code = int(spec[6:], 0)
        return rec(0x05, 0x02, code >> 8, code & 0xff)
    if spec.startswith('key:'):
        combo = spec[4:]
        if '+' in combo:
            mods, usage = keymap.parse_combo(combo)
        else:
            mods, usage = 0, keymap.key_usage(combo)
        return rec(0x04, 0x02, mods & 0xff, usage & 0xff)
    raise ValueError(f'"{spec}" is not something this mouse can do')


def label_for_record(rec):
    """A function record -> the label the pages show."""
    rec = bytes(rec)
    if rec[0] == 0x01:
        return {1: 'Left Click', 2: 'Right Click', 3: 'Middle Click', 4: 'Back', 5: 'Forward',
                0x10: 'Scroll Up', 0x11: 'Scroll Down'}.get(rec[2], f'Mouse {rec[2]}')
    if rec[0] == 0x04:
        name = _USAGE_NAMES.get(rec[3], 'key 0x%02x' % rec[3])
        return ''.join(m + '+' for bit, m in _MODS if rec[2] & bit) + name
    if rec[0] == 0x07:
        return {1: 'DPI Up', 2: 'DPI Down', 6: 'DPI Cycle', 7: 'DPI Cycle Down'}.get(rec[2], 'DPI')
    if rec[0] == 0x08:
        return 'Profile Cycle'
    if rec[0] == 0x0c:
        return 'Battery Level'
    if rec[0] == 0x00:
        return 'Disabled'
    if gmacros.record_macro(rec):
        return 'Macro'
    return models.describe_function(rec)


class GloriousBridge(QObject):
    presenceChanged = Signal()
    profilesChanged = Signal()
    bindingsChanged = Signal()
    sensorChanged = Signal()
    statusChanged = Signal()
    applyStatusChanged = Signal()
    busyChanged = Signal()
    pendingChanged = Signal()
    lightsChanged = Signal()
    backupStatus = Signal(bool, str)
    pcTogglesChanged = Signal()          # never emitted; keeps the MouseBridge shape

    _readDone = Signal(bool, str, 'QVariant')            # present, permission/message, state
    _writeDone = Signal(bool, str, 'QVariant', 'QVariant')  # ok, message, state, what was written

    def __init__(self, parent=None, settings=None, opener=None, enumerate_fn=None, autostart=True):
        super().__init__(parent)
        self._settings = settings if settings is not None else QSettings()
        self._opener = opener or self._open_default        # () -> (dev, link, pid) | raises
        self._enumerate = enumerate_fn or probe.find_interfaces
        self._present = False
        self._permission = 'unknown'
        self._wireless = False
        self._pid = 0
        self._battery = -1
        self._active = 0
        self._selected = 0
        self._state = {}
        self._status = ''
        self._apply_status = ''
        self._busy = False
        self._refreshing = False
        self._pending = {}           # 'default:<id>' -> spec
        self._pending_sensor = {}    # 'dpi:<i>' / 'dpi_default' / 'dpi_count' / 'report_rate' / 'lift_off' / 'debounce' / 'sleep'
        self._pending_lights = None  # {'effect', 'speed', 'color', 'brightness'}
        self._pending_macros = {}    # button -> the editor's macro {'steps', 'mode', 'speed'}
        self._applying = ({}, {}, None, {})
        self._io = threading.Lock()
        self._readDone.connect(self._on_read)
        self._writeDone.connect(self._on_write)
        if autostart:
            self._timer = QTimer(self)
            self._timer.setInterval(3000)
            self._timer.timeout.connect(self._poll)
            self._timer.start()
            self.refresh()

    # ------------------------------------------------------------ device access
    def _open_default(self, allow_writes=False):
        infos = self._enumerate()
        if not infos:
            raise LookupError('absent')
        last = None
        for info in infos:
            if not os.access(info['path'] if isinstance(info['path'], str) else info['path'].decode(),
                             os.R_OK | os.W_OK):
                last = PermissionError('no-access')
                continue
            dev, link = probe.open_link(info, allow_writes=allow_writes)
            try:
                link.ask(*models.FIRMWARE, size=3)
                if info['product_id'] in (0x2023, 0x2022, 0x2024, 0x2025):
                    link.read('profile')            # the receiver: is the mouse there?
                return dev, link, info['product_id']
            except protocol.NoMouse as e:
                dev.close()
                last = e
        raise last or LookupError('absent')

    def _poll(self):
        if self._busy:
            return
        try:
            node = bool(self._enumerate())
        except Exception:
            node = False
        if node and not self._present:
            self.refresh()
        elif not node and self._present:
            self._present = False
            self._permission = 'absent'
            self.presenceChanged.emit()

    def _read_state(self, link, profile):
        g = link
        st = {'battery': bytes(g.ask(*models.BATTERY, size=2))[1],
              'active': bytes(g.read('profile'))[0]}
        p = profile or st['active']
        st['profile'] = p
        st['poll'] = models.POLL_CODES.get(bytes(g.read('poll'))[0], 0)
        st['lift_off'] = bytes(g.read('lift_off'))[0]
        s = bytes(g.read('sleep'))
        st['sleep'] = 0 if s[:2] == b'\xff\xff' else (s[0] << 8 | s[1]) // 60
        d = bytes(g.read('dpi_stages', p))
        n = min(d[1], MAX_STAGES)
        st['dpi'] = [d[2 + 4 * i] << 8 | d[3 + 4 * i] for i in range(n)]
        st['dpi_active'] = max(0, bytes(g.read('active_dpi', p))[1] - 1)
        c = bytes(g.read('dpi_colors', p))
        st['dpi_colors'] = ['#' + c[1 + 3 * i:4 + 3 * i].hex() for i in range(MAX_STAGES)]
        st['debounce'] = bytes(g.read('debounce', p))[1]
        st['buttons'] = {str(b): bytes(g.read('button', p, b))[3:10].hex() for b in BUTTON_NAMES}
        st['macros'] = {}
        for b, rec in st['buttons'].items():
            m = gmacros.record_macro(bytes.fromhex(rec))
            if m:
                data = gmacros.read_slot(g, m[1])
                st['macros'][b] = {'mode': m[0], 'slot': m[1], 'data': data.hex() if data is not None else None}
        return st

    def _read_worker(self, profile):
        try:
            with self._io:
                try:
                    dev, link, pid = self._opener()
                except PermissionError:
                    self._readDone.emit(False, 'no-access', None)
                    return
                except (LookupError, protocol.NoMouse):
                    self._readDone.emit(False, 'absent', None)
                    return
                try:
                    st = self._read_state(link, profile)
                    st['pid'] = pid
                finally:
                    dev.close()
            self._readDone.emit(True, 'ok', st)
        except Exception as e:
            self._readDone.emit(False, f'read error: {e}', None)

    def _on_read(self, present, perm, st):
        self._refreshing = False
        if not present and perm.startswith('read error'):
            self._set_apply(f"⚠ couldn't read the mouse ({perm[len('read error: '):]}) — try again")
            if self._present:
                return
        self._present, self._permission = present, perm
        if present:
            self._state = dict(st)
            self._pid = st['pid']
            self._wireless = st['pid'] != 0x2012
            self._battery = st['battery']
            self._active = st['active']
            if not self._selected:
                self._selected = self._active
        elif self._has_pending():
            self._pending, self._pending_sensor, self._pending_lights = {}, {}, None
            self._pending_macros = {}
            self.pendingChanged.emit()
        if self._apply_status == 'Reading profile…':
            self._set_apply('')
        self.profilesChanged.emit()
        self.bindingsChanged.emit()
        self.sensorChanged.emit()
        self.lightsChanged.emit()
        self.presenceChanged.emit()

    # ------------------------------------------------------------ small helpers
    def _set_apply(self, msg):
        self._apply_status = msg
        self.applyStatusChanged.emit()

    def _set_status(self, msg):
        self._status = msg
        self.statusChanged.emit()

    def _model(self):
        return models.MICE.get(self._pid, ('Model D Wireless', ''))[0]

    def _busy_on(self, msg):
        self._busy = True
        self.busyChanged.emit()
        self._set_apply(msg)

    def _has_pending(self):
        return bool(self._pending or self._pending_sensor or self._pending_lights or self._pending_macros)

    # ------------------------------------------------------------ capabilities
    @Property(str, constant=True)
    def kind(self):
        return 'glorious'

    @Property(str, notify=presenceChanged)
    def modelName(self):
        return self._model()

    @Property(bool, constant=True)
    def hasShiftLayer(self):
        return False

    @Property(bool, constant=True)
    def hasSniper(self):
        return False

    @Property(bool, constant=True)
    def hasMacros(self):
        return True

    @Property('QVariantList', constant=True)
    def macroModes(self):
        return list(gmacros.MODES)

    @Property('QVariantList', constant=True)
    def macroStepTypes(self):
        return ['key', 'click', 'text']

    @Property(bool, constant=True)
    def macroToggleNeedsStop(self):
        return False

    @Property('QVariantList', constant=True)
    def macroButtonGroups(self):
        # not the left button: a macro there would leave nothing to click with
        groups = [('Thumb', [5, 4]), ('Clicks', [3, 2]), ('DPI', [0x14])]
        return [{'group': g, 'buttons': [{'index': i, 'name': BUTTON_NAMES[i]} for i in ids]}
                for g, ids in groups]

    @Property(bool, constant=True)
    def canRename(self):
        return False

    @Property(bool, constant=True)
    def hasLights(self):
        return True

    @Property(bool, constant=True)
    def hasExtraPerformance(self):
        return True

    @Property(int, constant=True)
    def dpiStageMax(self):
        return MAX_STAGES

    @Property(bool, constant=True)
    def canChangeStageCount(self):
        return True

    # ------------------------------------------------------- MouseBridge shape
    @Property(bool, notify=presenceChanged)
    def present(self):
        return self._present

    @Property(str, notify=presenceChanged)
    def permission(self):
        return self._permission

    @Property(int, notify=presenceChanged)
    def activeProfile(self):
        return self._active

    @Property('QVariantList', notify=profilesChanged)
    def profiles(self):
        if not self._present:
            return []
        return [{'index': p, 'sector': p, 'name': '', 'label': f'Profile {p}',
                 'enabled': True, 'factory': 0} for p in models.PROFILES]

    @Property(int, notify=profilesChanged)
    def selectedProfile(self):
        return self._selected

    @Slot(int)
    def selectProfile(self, sector):
        sector = int(sector)
        if sector == self._selected or sector not in models.PROFILES:
            return
        if self._busy:
            self._set_apply('⚠ wait for the current operation to finish')
            return
        if self._has_pending():
            self._set_apply('⚠ apply or discard your staged changes first')
            return
        self._selected = sector
        self.profilesChanged.emit()
        self._set_apply('Reading profile…')
        self.refresh()

    @Slot(int)
    def makeActive(self, sector):
        sector = int(sector)
        if self._busy or sector not in models.PROFILES:
            return
        self._busy_on('Switching profile…')
        threading.Thread(target=self._write_worker,
                         args=([('profile', bytes([sector]))], {'profile': sector},
                               self._selected or sector, sector),
                         daemon=True).start()

    @Property(bool, constant=True)
    def resetSupported(self):
        return False

    @Slot()
    def resetProfile(self):
        pass

    @Property(bool, constant=True)
    def needsProfileSetup(self):
        return False

    @Slot()
    def setupProfiles(self):
        pass

    @Slot(int, str)
    def renameProfile(self, sector, name):
        pass

    @Property(int, constant=True)
    def buttonCount(self):
        return len(BUTTON_NAMES)

    @Property(int, notify=presenceChanged)
    def battery(self):
        return self._battery

    @Property(bool, notify=presenceChanged)
    def wireless(self):
        return self._wireless

    @Property('QVariantMap', notify=bindingsChanged)
    def bindings(self):
        return {b: label_for_record(bytes.fromhex(r)) for b, r in self._state.get('buttons', {}).items()}

    @Property('QVariantMap', constant=True)
    def gbindings(self):
        return {}

    @Property('QVariantList', notify=sensorChanged)
    def dpiStages(self):
        return list(self._state.get('dpi', []))

    @Property(int, notify=sensorChanged)
    def dpiDefault(self):
        return self._state.get('dpi_active', 0)

    @Property(int, constant=True)
    def dpiShift(self):
        return -1

    @Property('QVariantList', notify=sensorChanged)
    def dpiColors(self):
        return list(self._state.get('dpi_colors', []))

    @Property(int, notify=sensorChanged)
    def reportRate(self):
        return self._state.get('poll', 0)

    @Property(int, constant=True)
    def dpiMin(self):
        return DPI_MIN

    @Property(int, constant=True)
    def dpiMax(self):
        return DPI_MAX

    @Property(int, constant=True)
    def dpiStep(self):
        return DPI_STEP

    @Property('QVariantList', constant=True)
    def reportRates(self):
        return list(REPORT_RATES)

    @Property(int, notify=sensorChanged)
    def liftOff(self):
        return self._state.get('lift_off', 0)

    @Property(int, notify=sensorChanged)
    def debounceMs(self):
        return self._state.get('debounce', 0)

    @Property(int, notify=sensorChanged)
    def sleepMinutes(self):
        return self._state.get('sleep', 0)

    @Property('QVariantList', constant=True)
    def sleepChoices(self):
        return list(SLEEP_CHOICES)

    @Property(str, notify=statusChanged)
    def status(self):
        return self._status

    @Property(str, notify=applyStatusChanged)
    def applyStatus(self):
        return self._apply_status

    @Slot()
    def clearApplyStatus(self):
        if self._apply_status:
            self._set_apply('')

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(int, notify=pendingChanged)
    def pendingCount(self):
        return (len(self._pending) + len(self._pending_sensor) + len(self._pending_macros)
                + (1 if self._pending_lights else 0))

    @Property('QVariantMap', notify=pendingChanged)
    def pending(self):
        out = {}
        for key, spec in self._pending.items():
            try:
                out[key] = label_for_record(record_for_spec(spec))
            except ValueError:
                out[key] = spec
        for b, mdef in self._pending_macros.items():
            out[f'default:{b}'] = 'Macro: ' + self._macro_summary(mdef)
        return out

    @staticmethod
    def _macro_summary(mdef):
        steps = mdef.get('steps', [])
        first = steps[0] if steps else {}
        what = (first.get('combo') or first.get('text') or
                {1: 'Left Click', 2: 'Right Click', 3: 'Middle Click', 4: 'Back', 5: 'Forward'}.get(first.get('button'), ''))
        more = f' +{len(steps) - 1}' if len(steps) > 1 else ''
        return f'{what}{more}'.strip() or 'macro'

    @Property('QVariantMap', notify=pendingChanged)
    def pendingSensor(self):
        return dict(self._pending_sensor)

    @Property('QVariantList', notify=pendingChanged)
    def pendingList(self):
        out = []
        for key, label in self.pending.items():
            out.append({'group': 'button', 'key': key,
                        'name': BUTTON_NAMES.get(int(key.partition(':')[2]), key), 'label': label})
        names = {'dpi_default': ('Active DPI', lambda v: f'Stage {int(v) + 1}'),
                 'dpi_count': ('DPI stages', lambda v: f'{int(v)}'),
                 'report_rate': ('Report rate', lambda v: f'{int(v)} Hz'),
                 'lift_off': ('Lift-off', lambda v: 'High' if int(v) else 'Low'),
                 'debounce': ('Debounce', lambda v: f'{int(v)} ms'),
                 'sleep': ('Sleep', lambda v: 'Never' if int(v) == 0 else f'{int(v)} min')}
        for key, value in self._pending_sensor.items():
            if key.startswith('dpi:'):
                name, label = f'DPI {int(key[4:]) + 1}', f'{int(value)}'
            else:
                name, fmt = names.get(key, (key, str))
                label = fmt(value)
            out.append({'group': 'sensor', 'key': key, 'name': name, 'label': label})
        for b, mdef in self._pending_macros.items():
            out.append({'group': 'macro', 'key': f'macro:{b}', 'name': BUTTON_NAMES.get(b, str(b)),
                        'label': 'Macro: ' + self._macro_summary(mdef)})
        if self._pending_lights:
            eff = EFFECT_BY_CODE.get(self._pending_lights.get('effect'), {}).get('name', 'Lighting')
            out.append({'group': 'lights', 'key': 'lights', 'name': 'Lighting', 'label': eff})
        return out

    @Property(int, constant=True)
    def macroSlotsFree(self):
        return -1

    @Property('QVariantList', constant=True)
    def buttonList(self):
        return [{'index': i, 'name': BUTTON_NAMES[i]} for _, ids in BUTTON_GROUPS for i in ids]

    @Property('QVariantList', constant=True)
    def buttonGroups(self):
        return [{'group': g, 'buttons': [{'index': i, 'name': BUTTON_NAMES[i]} for i in ids]}
                for g, ids in BUTTON_GROUPS]

    @Property('QVariantList', constant=True)
    def mediaActions(self):
        return [{'code': c, 'name': n} for c, n in keymap.CONSUMER.items()]

    @Slot(result=str)
    def pcToggleProblem(self):
        return 'toggle-unsupported'

    @Slot(int, result='QVariantMap')
    def stagedMacro(self, button):
        return dict(self._pending_macros.get(int(button), {}))

    @Slot(int, result='QVariantMap')
    def savedMacro(self, button):
        m = self._state.get('macros', {}).get(str(int(button)))
        if not m:
            return {}
        if m['data'] is None:
            return {'unreadable': True}
        out = gmacros.decode(bytes.fromhex(m['data']), m['mode'])
        return out if out else {'unreadable': True}

    @Slot(int, str)
    def stageMacro(self, button, macro_json):
        button = int(button)
        if button not in BUTTON_NAMES or button == 1:
            return
        try:
            mdef = json.loads(macro_json)
            gmacros.build(mdef)                      # checks it (raises ValueError)
        except (ValueError, TypeError) as e:
            self._set_status(f'bad macro: {e}')
            return
        self._pending_macros[button] = {'steps': mdef.get('steps', []), 'mode': mdef.get('mode', 'once'),
                                        'speed': mdef.get('speed', 1.0)}
        self._pending.pop(f'default:{button}', None)
        self.pendingChanged.emit()

    @Slot()
    def probeMacroSlots(self):
        pass

    @Slot()
    def reclaimSlots(self):
        pass

    # ------------------------------------------------------------- lighting
    @Property('QVariantList', constant=True)
    def lightEffects(self):
        return [dict(e) for e in EFFECTS]

    def _remembered(self):
        model = self._model()
        raw = self._settings.value(LIGHTS_KEY.format(model=model, profile=self._selected or 1), '')
        try:
            out = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            out = {}
        b = self._settings.value(BRIGHTNESS_KEY.format(model=model), None)
        if b is not None:
            out['brightness'] = int(b)
        return out

    @Property('QVariantMap', notify=lightsChanged)
    def lights(self):
        """What the Lights page shows: staged edits over what Deadband last sent.
        'known' is False until Deadband has set this profile's lighting once."""
        rem = self._remembered()
        shown = {'effect': rem.get('effect', -1), 'speed': rem.get('speed', 50),
                 'color': rem.get('color', '#ff0000'), 'color2': rem.get('color2', '#0000ff'),
                 'brightness': rem.get('brightness', -1),
                 'known': 'effect' in rem}
        if self._pending_lights:
            shown.update(self._pending_lights)
            shown['staged'] = True
        return shown

    @Slot(int, int, str, str, int)
    def stageLights(self, effect, speed, color, color2, brightness):
        if effect not in EFFECT_BY_CODE:
            return
        self._pending_lights = {'effect': int(effect), 'speed': max(0, min(100, int(speed))),
                                'color': color if str(color).startswith('#') else '#ff0000',
                                'color2': color2 if str(color2).startswith('#') else '#0000ff',
                                'brightness': max(0, min(100, int(brightness)))}
        self.pendingChanged.emit()
        self.lightsChanged.emit()

    # -------------------------------------------------------------- staging
    @Slot(str, int, str)
    def stage(self, layer, button, spec):
        if layer != 'default' or int(button) not in BUTTON_NAMES:
            return
        try:
            record_for_spec(spec)
        except (ValueError, KeyError) as e:
            self._set_status(f'unsupported target: {e}')
            return
        self._pending[f'default:{int(button)}'] = spec
        self._pending_macros.pop(int(button), None)
        self.pendingChanged.emit()

    @Slot(int, str)
    def remap(self, button, spec):
        self.stage('default', button, spec)
        self.apply()

    @Slot(str, int)
    def unstage(self, layer, button):
        if self._pending.pop(f'{layer}:{int(button)}', None) is not None:
            self.pendingChanged.emit()

    @Slot(str)
    def unstageItem(self, key):
        if key.startswith('macro:'):
            if self._pending_macros.pop(int(key[6:]), None) is not None:
                self.pendingChanged.emit()
        elif key == 'lights':
            if self._pending_lights:
                self._pending_lights = None
                self.pendingChanged.emit()
                self.lightsChanged.emit()
        elif self._pending.pop(key, None) is not None or self._pending_sensor.pop(key, None) is not None:
            self.pendingChanged.emit()

    @Slot()
    def discard(self):
        if self._has_pending():
            self._pending, self._pending_sensor, self._pending_macros = {}, {}, {}
            had_lights, self._pending_lights = self._pending_lights, None
            self.pendingChanged.emit()
            if had_lights:
                self.lightsChanged.emit()

    def _stage_count(self):
        return int(self._pending_sensor.get('dpi_count', len(self._state.get('dpi', []))))

    @Slot(int, int)
    def stageDpi(self, index, value):
        if not 0 <= index < self._stage_count():
            return
        v = max(DPI_MIN, min(DPI_MAX, int(value)))
        v = int(round((v - DPI_MIN) / DPI_STEP)) * DPI_STEP + DPI_MIN
        self._pending_sensor[f'dpi:{index}'] = max(DPI_MIN, min(DPI_MAX, v))
        self.pendingChanged.emit()

    @Slot(int)
    def stageDpiDefault(self, index):
        if 0 <= index < self._stage_count():
            self._pending_sensor['dpi_default'] = int(index)
            self.pendingChanged.emit()

    @Slot(int)
    def stageDpiShift(self, index):
        pass

    @Slot(int)
    def stageDpiCount(self, count):
        count = int(count)
        if not 1 <= count <= MAX_STAGES:
            return
        current = len(self._state.get('dpi', []))
        if count == current:
            self._pending_sensor.pop('dpi_count', None)
        else:
            self._pending_sensor['dpi_count'] = count
        for k in [k for k in self._pending_sensor if k.startswith('dpi:') and int(k[4:]) >= count]:
            del self._pending_sensor[k]
        read = self._state.get('dpi', [])
        for i in range(len(read), count):          # a new stage starts at double the one before
            if f'dpi:{i}' not in self._pending_sensor:
                prev = self._pending_sensor.get(f'dpi:{i - 1}', read[i - 1] if 0 < i <= len(read) else 400)
                self._pending_sensor[f'dpi:{i}'] = min(DPI_MAX, int(prev) * 2) if i else 800
        active = int(self._pending_sensor.get('dpi_default', self._state.get('dpi_active', 0)))
        if active >= count:
            self._pending_sensor['dpi_default'] = count - 1
        self.pendingChanged.emit()

    @Slot(int)
    def stageReportRate(self, hz):
        if hz in REPORT_RATES:
            self._pending_sensor['report_rate'] = int(hz)
            self.pendingChanged.emit()

    @Slot(int)
    def stageLiftOff(self, value):
        if value in (0, 1):
            self._pending_sensor['lift_off'] = int(value)
            self.pendingChanged.emit()

    @Slot(int)
    def stageDebounce(self, ms):
        if DEBOUNCE_RANGE[0] <= ms <= DEBOUNCE_RANGE[1]:
            self._pending_sensor['debounce'] = int(ms)
            self.pendingChanged.emit()

    @Slot(int)
    def stageSleep(self, minutes):
        if minutes in SLEEP_CHOICES:
            self._pending_sensor['sleep'] = int(minutes)
            self.pendingChanged.emit()

    # -------------------------------------------------------------- writing
    def _plan(self, buttons, sensor, lights, profile, macro_defs=None):
        """The (setting, bytes) writes for a staged change set, plus what the
        read-back should show."""
        st, p = self._state, profile
        writes, expect = [], {}
        stages = list(st.get('dpi', []))
        count = int(sensor.get('dpi_count', len(stages)))
        while len(stages) < count:
            stages.append(min(DPI_MAX, (stages[-1] * 2) if stages else 800))
        stages = stages[:count]
        for k, v in sensor.items():
            if k.startswith('dpi:'):
                stages[int(k[4:])] = int(v)
        if 'dpi_count' in sensor or any(k.startswith('dpi:') for k in sensor):
            rec = bytes([p, count]) + b''.join(bytes([v >> 8, v & 0xff] * 2) for v in stages)
            writes.append(('dpi_stages', rec))
            expect['dpi'] = stages
        if 'dpi_default' in sensor or 'dpi_count' in sensor:
            idx = min(int(sensor.get('dpi_default', st.get('dpi_active', 0))), count - 1)
            writes.append(('active_dpi', bytes([p, idx + 1])))
            expect['dpi_active'] = idx
        if 'debounce' in sensor:
            writes.append(('debounce', bytes([p, int(sensor['debounce'])])))
            expect['debounce'] = int(sensor['debounce'])
        if 'report_rate' in sensor:
            writes.append(('poll', bytes([RATE_CODES[int(sensor['report_rate'])]])))
            expect['poll'] = int(sensor['report_rate'])
        if 'lift_off' in sensor:
            writes.append(('lift_off', bytes([int(sensor['lift_off'])])))
            expect['lift_off'] = int(sensor['lift_off'])
        if 'sleep' in sensor:
            m = int(sensor['sleep'])
            s = 0xffff if m == 0 else m * 60
            writes.append(('sleep', bytes([s >> 8, s & 0xff])))
            expect['sleep'] = m
        saved = st.get('macros', {})
        for b, mdef in (macro_defs or {}).items():
            # the macro first, then the button that plays it: the button never
            # points at a half-written slot
            data = gmacros.build(mdef)
            slot = gmacros.slot_for(p, b)
            for cls, cmd, args in gmacros.write_commands(slot, data):
                writes.append(('raw', cls, cmd, args))
            rec = gmacros.button_record(mdef.get('mode', 'once'), slot)
            writes.append(('button', bytes([p, b, 0]) + rec))
            expect.setdefault('buttons', {})[str(b)] = rec.hex()
            expect.setdefault('macros', {})[str(b)] = data.hex()
        for key, spec in buttons.items():
            b = int(key.partition(':')[2])
            rec = record_for_spec(spec)
            writes.append(('button', bytes([p, b, 0]) + rec))
            expect.setdefault('buttons', {})[str(b)] = rec.hex()
            old = saved.get(str(b))
            if old and gmacros.is_ours(old['slot']):
                # the button no longer plays its macro: free Deadband's slot
                writes.append(('raw',) + gmacros.clear_command(old['slot']))
        if lights:
            data, size = led_message(p, lights)
            writes.append(('raw', 2, 0x00, data, size))
            level = round(int(lights['brightness']) * 255 / 100)
            writes.append(('brightness', bytes([1, level])))
            writes.append(('brightness', bytes([0, level])))
        return writes, expect

    def _write_worker(self, writes, expect, profile, what=None):
        try:
            with self._io:
                dev, link, pid = self._opener(allow_writes=True)
                try:
                    for w in writes:
                        if w[0] == 'raw':
                            cls, cmd, data = w[1:4]
                            size = w[4] if len(w) > 4 else len(data)
                        else:
                            name, data = w
                            cls, cmd = models.SETTINGS[name][:2]
                            size = len(data)
                        link.ask(cls, cmd, data, size=size)
                    st = self._read_state(link, profile)
                    st['pid'] = pid
                finally:
                    dev.close()
            wrong = []
            for k, v in expect.items():
                if k == 'buttons':
                    wrong += [BUTTON_NAMES.get(int(b), b) for b, r in v.items() if st['buttons'].get(b) != r]
                elif k == 'macros':
                    wrong += [f'{BUTTON_NAMES.get(int(b), b)} macro' for b, d in v.items()
                              if (st['macros'].get(b) or {}).get('data') != d]
                elif k == 'profile':
                    if st['active'] != v:
                        wrong.append('active profile')
                elif st.get(k) != v:
                    wrong.append(k.replace('_', ' '))
            if wrong:
                self._writeDone.emit(False, 'saved, but these read back differently: ' + ', '.join(wrong), st, what)
            else:
                self._writeDone.emit(True, 'saved to the mouse', st, what)
        except (LookupError, protocol.NoMouse):
            self._writeDone.emit(False, 'mouse not reachable — is it on and connected?', None, what)
        except PermissionError:
            self._writeDone.emit(False, 'no permission to write to the mouse', None, what)
        except Exception as e:
            self._writeDone.emit(False, f'error: {e}', None, what)

    @Slot()
    def apply(self):
        if self._busy or not self._has_pending():
            return
        if not self._present:
            self._set_apply('⚠ the mouse is not connected')
            return
        try:
            writes, expect = self._plan(self._pending, self._pending_sensor,
                                        self._pending_lights, self._selected or self._active,
                                        self._pending_macros)
        except (ValueError, KeyError) as e:
            self._set_apply(f'⚠ {e}')
            return
        self._applying = (dict(self._pending), dict(self._pending_sensor),
                          dict(self._pending_lights) if self._pending_lights else None,
                          {b: dict(m) for b, m in self._pending_macros.items()})
        self._busy_on('Applying…')
        threading.Thread(target=self._write_worker,
                         args=(writes, expect, self._selected or self._active, 'apply'),
                         daemon=True).start()

    def _on_write(self, ok, message, st, what):
        self._busy = False
        self.busyChanged.emit()
        if isinstance(what, (tuple, list)):              # a backup or restore
            if what[0] == 'restored':
                model = self._model()
                lights = what[1] or {}
                for p in models.PROFILES:
                    if lights.get(str(p)):
                        self._settings.setValue(LIGHTS_KEY.format(model=model, profile=p), lights[str(p)])
                if lights.get('brightness') is not None:
                    self._settings.setValue(BRIGHTNESS_KEY.format(model=model), int(lights['brightness']))
                self._pending, self._pending_sensor, self._pending_lights = {}, {}, None
                self._pending_macros = {}
                self.pendingChanged.emit()
            self._set_apply(('✓ ' if ok else '⚠ ') + message)
            self.backupStatus.emit(ok, message)
            self.refresh()
            return
        if st:
            self._state = dict(st)
            self._active = st['active']
            self._battery = st['battery']
        if what == 'apply':
            buttons, sensor, lights, macro_defs = self._applying
            if ok or st:
                if lights:
                    # the light changed even if something else read back wrong
                    model = self._model()
                    p = self._selected or self._active
                    self._settings.setValue(LIGHTS_KEY.format(model=model, profile=p), json.dumps(
                        {k: lights[k] for k in ('effect', 'speed', 'color', 'color2') if k in lights}))
                    self._settings.setValue(BRIGHTNESS_KEY.format(model=model), int(lights['brightness']))
                    if self._pending_lights == lights:
                        self._pending_lights = None
            if ok:
                for queue, done in ((self._pending, buttons), (self._pending_sensor, sensor),
                                    (self._pending_macros, macro_defs)):
                    for k, v in done.items():
                        if queue.get(k) == v:
                            del queue[k]
            self.pendingChanged.emit()
        self._status = message
        self.statusChanged.emit()
        if isinstance(what, int):
            message = (f'switched to Profile {what}' if ok else message)
        self._set_apply(('✓ ' if ok else '⚠ ') + message)
        for sig in (self.profilesChanged, self.bindingsChanged, self.sensorChanged,
                    self.lightsChanged, self.presenceChanged):
            sig.emit()

    # -------------------------------------------------------------- backups
    @Slot(str)
    def exportBackup(self, url):
        self._backup(url, False)

    @Slot(str)
    def importBackup(self, url):
        self._backup(url, True)

    def _backup(self, url, restoring):
        if self._busy:
            return
        u = QUrl(url)
        path = u.toLocalFile() if u.isLocalFile() else url
        model = self._model()
        remembered = {str(p): self._settings.value(LIGHTS_KEY.format(model=model, profile=p), '')
                      for p in models.PROFILES}
        remembered['brightness'] = self._settings.value(BRIGHTNESS_KEY.format(model=model), None)
        self._busy_on('Restoring the mouse…' if restoring else 'Backing up the mouse…')
        threading.Thread(target=self._backup_worker, args=(path, restoring, remembered),
                         daemon=True).start()

    def _backup_worker(self, path, restoring, remembered):
        try:
            with self._io:
                dev, link, pid = self._opener(allow_writes=restoring)
                try:
                    if restoring:
                        with open(path) as f:
                            data = json.load(f)
                        diff = restore.restore(link, data)
                        lights = data.get('remembered_lighting') or {}
                        for p in models.PROFILES:
                            raw = lights.get(str(p))
                            if raw:
                                l = json.loads(raw)
                                if l.get('effect') in EFFECT_BY_CODE:
                                    data, size = led_message(p, l)
                                    link.ask(2, 0x00, data, size=size)
                        if lights.get('brightness') is not None:
                            level = round(int(lights['brightness']) * 255 / 100)
                            for mode in (1, 0):
                                link.ask(2, 0x02, bytes([mode, level]), size=2)
                        ok = not diff
                        msg = 'mouse restored' if ok else 'restored, but some settings differ: ' + '; '.join(diff)
                        result = ('restored', lights)
                    else:
                        data = probe.backup(link, pid)
                        data['remembered_lighting'] = remembered
                        with open(path, 'w') as f:
                            json.dump(data, f, indent=1)
                        ok, msg, result = True, f'mouse backed up to {path}', ('saved', None)
                finally:
                    dev.close()
            self._writeDone.emit(ok, msg, None, result)
        except (LookupError, protocol.NoMouse):
            self._writeDone.emit(False, 'mouse not reachable — is it on and connected?', None, ('backup', None))
        except (OSError, ValueError, KeyError) as e:
            self._writeDone.emit(False, f'{"restore" if restoring else "backup"} failed: {e}', None, ('backup', None))

    # -------------------------------------------------------------- refresh
    @Slot()
    def refresh(self):
        if self._busy or self._refreshing:
            return
        self._refreshing = True
        threading.Thread(target=self._read_worker, args=(self._selected,), daemon=True).start()
