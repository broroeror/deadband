"""
MouseHub -- which mouse the mouse pages are showing.
=====================================================
Every mouse backend (MouseBridge for the G502 X, GloriousBridge for the
Model D Wireless) offers the same properties and slots, plus capability flags
(kind, hasShiftLayer, hasLights, ...) the pages use to show or hide parts.
The hub picks one of them as `current`; deadband.py hands that object to QML
as `mouse` and swaps it when the current mouse changes.

The current mouse is the one the user picked in the device menu, if it is
connected, else the first connected one. Game profiles talk to the hub, so
they always switch the mouse that is currently shown.
"""

from PySide6.QtCore import QObject, Signal, Property, Slot, QSettings

PICK_KEY = 'mouse/current'


class MouseHub(QObject):
    currentChanged = Signal()
    miceChanged = Signal()

    def __init__(self, backends, parent=None, settings=None):
        """backends: list of bridge objects, each with a `kind` property."""
        super().__init__(parent)
        self._backends = list(backends)
        self._settings = settings if settings is not None else QSettings()
        self._picked = str(self._settings.value(PICK_KEY, '') or '')
        self._current = self._backends[0]
        for b in self._backends:
            b.presenceChanged.connect(self._update)
        self._update()

    def _by_kind(self, kind):
        return next((b for b in self._backends if b.kind == kind), None)

    def _update(self):
        picked = self._by_kind(self._picked)
        if picked is not None and picked.present:
            want = picked
        elif self._current.present:
            want = self._current
        else:
            want = next((b for b in self._backends if b.present), self._current)
        changed = want is not self._current
        self._current = want
        self.miceChanged.emit()
        if changed:
            self.currentChanged.emit()

    # ---- for QML
    @Property('QVariantList', notify=miceChanged)
    def mice(self):
        return [{'kind': b.kind, 'name': b.modelName} for b in self._backends if b.present]

    @Property(str, notify=currentChanged)
    def currentKind(self):
        return self._current.kind

    @Slot(str)
    def pick(self, kind):
        if self._by_kind(kind) is None:
            return
        self._picked = kind
        self._settings.setValue(PICK_KEY, kind)
        self._update()

    @property
    def current(self):
        return self._current

    @property
    def backends(self):
        return list(self._backends)

    # ---- what Game profiles use, forwarded to the current mouse
    @property
    def present(self):
        return self._current.present

    @property
    def busy(self):
        return self._current.busy

    @property
    def activeProfile(self):
        return self._current.activeProfile

    def makeActive(self, sector):
        self._current.makeActive(sector)
