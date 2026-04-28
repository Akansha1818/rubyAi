
from PySide6.QtCore import QObject, Signal

class SignalBus(QObject):
    routine_saved = Signal(str)
    routine_deleted = Signal(str)
    routine_renamed = Signal(str, str)
    routines_changed = Signal()

    ask_rename_routine = Signal(str)

    status_changed = Signal(str)

    clipboard_result = Signal(str, str, str)

_bus: SignalBus | None = None

def get_bus() -> SignalBus:
    global _bus
    if _bus is None:
        _bus = SignalBus()
    return _bus
