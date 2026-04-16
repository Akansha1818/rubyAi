"""Central Qt signal bus so the GUI and app.py can communicate.

Subsystems fire signals (e.g. `routine_saved` after a recording ends)
and the GUI subscribes to refresh itself. Using Qt signals keeps all
cross-thread calls automatically marshalled onto the UI thread."""

from PySide6.QtCore import QObject, Signal


class SignalBus(QObject):
    # Routines
    routine_saved = Signal(str)       # routine name
    routine_deleted = Signal(str)
    routine_renamed = Signal(str, str)  # old_name, new_name
    routines_changed = Signal()        # catch-all: grid should refresh

    # Rename prompt (fired after a new recording or video-learned routine)
    ask_rename_routine = Signal(str)   # routine name to prompt for

    # Status
    status_changed = Signal(str)       # short text for the sidebar status row


_bus: SignalBus | None = None


def get_bus() -> SignalBus:
    global _bus
    if _bus is None:
        _bus = SignalBus()
    return _bus
