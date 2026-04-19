"""Routine row — full-width list item inside the routines card.

Matches Wispr Flow's activity list: one row per routine, clean layout,
actions appear on hover. NOT a grid of small cards."""

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QMessageBox,
    QFrame,
)

from gui.signals import get_bus


class RoutineRow(QWidget):
    """Single routine as a full-width row. Replaces the old RoutineCard grid tile."""

    def __init__(self, routine: dict, parent=None):
        super().__init__(parent)
        self.routine = routine
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(56)
        self.setMaximumHeight(64)
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet(
            "RoutineRow { background: transparent; border: none; }"
            "RoutineRow:hover { background: #FAF7F2; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(28, 14, 28, 14)
        layout.setSpacing(16)

        # Name
        name = self.routine.get("display_name") or self.routine.get("name") or "Untitled"
        name_lbl = QLabel(name)
        name_lbl.setStyleSheet(
            "font-family: 'Inter'; font-size: 15px; font-weight: 400; "
            "color: #1C1A17; background: transparent;"
        )
        layout.addWidget(name_lbl, 3)

        # App
        app_name = self.routine.get("app_name") or "Desktop"
        app_lbl = QLabel(app_name)
        app_lbl.setStyleSheet(
            "font-family: 'Inter'; font-size: 13px; font-weight: 400; "
            "color: #9A9389; background: transparent;"
        )
        layout.addWidget(app_lbl, 2)

        # Plays
        plays = self.routine.get("times_replayed", 0)
        plays_lbl = QLabel(f"{plays} play{'s' if plays != 1 else ''}")
        plays_lbl.setStyleSheet(
            "font-family: 'Inter'; font-size: 13px; font-weight: 400; "
            "color: #9A9389; background: transparent;"
        )
        plays_lbl.setMinimumWidth(70)
        layout.addWidget(plays_lbl)

        # Action buttons — inline style so they don't inherit card styles
        btn_style_play = (
            "QPushButton { background: #7C3AED; color: white; border: none; "
            "border-radius: 16px; font-size: 12px; padding: 0; }"
            "QPushButton:hover { background: #6D28D9; }"
        )
        btn_style_outline = (
            "QPushButton { background: transparent; border: 1px solid #E0DAD0; "
            "border-radius: 16px; font-size: 12px; color: #9A9389; padding: 0; }"
            "QPushButton:hover { border-color: #7C3AED; color: #7C3AED; background: #F3EEFF; }"
        )
        btn_style_danger = (
            "QPushButton { background: transparent; border: 1px solid #E0DAD0; "
            "border-radius: 16px; font-size: 12px; color: #9A9389; padding: 0; }"
            "QPushButton:hover { border-color: #DC2626; color: #DC2626; background: #FEF2F2; }"
        )

        play_btn = QPushButton("▶")
        play_btn.setToolTip("Play this routine")
        play_btn.setFixedSize(32, 32)
        play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        play_btn.setStyleSheet(btn_style_play)
        play_btn.clicked.connect(self._play)
        layout.addWidget(play_btn)

        rename_btn = QPushButton("✏")
        rename_btn.setToolTip("Rename")
        rename_btn.setFixedSize(32, 32)
        rename_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rename_btn.setStyleSheet(btn_style_outline)
        rename_btn.clicked.connect(self._rename)
        layout.addWidget(rename_btn)

        delete_btn = QPushButton("✕")
        delete_btn.setToolTip("Delete")
        delete_btn.setFixedSize(32, 32)
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.setStyleSheet(btn_style_danger)
        delete_btn.clicked.connect(self._delete)
        layout.addWidget(delete_btn)

    # ── Handlers ──────────────────────────────────────────────────

    def _play(self):
        from gui.main_window import get_app_module
        app = get_app_module()
        if app is None:
            return
        name = self.routine.get("name") or self.routine.get("display_name") or ""
        if name:
            threading.Thread(target=app.run_routine, args=(name,), daemon=True).start()

    def _rename(self):
        from gui.name_dialog import NameDialog
        from gui.main_window import get_app_module
        app = get_app_module()
        if app is None:
            return
        current = self.routine.get("display_name") or self.routine.get("name") or ""
        dlg = NameDialog(self, title="Rename routine", initial=current)
        if dlg.exec() and dlg.result_name:
            new_name = dlg.result_name.strip()
            if new_name and new_name != current:
                ok, err = app.memory.rename_routine(current, new_name)
                if not ok:
                    QMessageBox.warning(self, "Couldn't rename", err)
                else:
                    get_bus().routines_changed.emit()

    def _delete(self):
        from gui.main_window import get_app_module
        app = get_app_module()
        if app is None:
            return
        name = self.routine.get("display_name") or self.routine.get("name") or "this routine"
        reply = QMessageBox.question(
            self, "Delete routine?",
            f"Delete '{name}'? This can't be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        key = self.routine.get("name") or name
        if app.memory.delete_routine(key):
            # Also delete from cloud so it doesn't come back on next launch
            sync = getattr(app, "_sync_client", None) or getattr(app, "sync_client", None)
            if sync is not None:
                try:
                    sync.delete_remote(key)
                except Exception as e:
                    print(f"[gui] cloud delete failed: {e}", flush=True)
            get_bus().routines_changed.emit()


# Keep RoutineCard as an alias so any old imports don't break
RoutineCard = RoutineRow
