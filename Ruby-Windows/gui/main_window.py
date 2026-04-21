"""Ruby main window — Wispr Flow-inspired control panel.

Layout:
  ┌────────┬──────────────────────┐
  │Sidebar │   Main content       │
  │  Home  │   (QStackedWidget)   │
  │  Rout. │                      │
  │  Set.  │                      │
  │  Help  │                      │
  │status  │                      │
  │+Record │                      │
  └────────┴──────────────────────┘
"""

import sys
import threading
import webbrowser


def get_app_module():
    """Return the running app.py module regardless of whether it was
    launched as `python app.py` (→ sys.modules['__main__']) or imported
    elsewhere as `import app`. This avoids the nasty double-import bug
    where `import app` inside the GUI gets a fresh copy of the module
    with all globals reset to None."""
    main = sys.modules.get("__main__")
    # When Ruby launches via `python app.py`, __main__ IS app.py and
    # has `memory`, `voice_output`, `run_routine`, etc. as attributes.
    if main is not None and hasattr(main, "memory"):
        return main
    # Fallback — someone imported us from an external launcher
    try:
        import app as _app
        return _app
    except ImportError:
        return None

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QStackedWidget, QFrame, QScrollArea, QLineEdit, QMessageBox, QSizePolicy,
    QApplication,
)

from gui.theme import get_qss, current_palette
from gui.signals import get_bus
from gui.routine_card import RoutineRow
from gui.name_dialog import NameDialog
from gui.learn_tab import LearnTab
from gui.settings_page import SettingsPage
from gui.settings_modal import SettingsModal
from gui.dialogs.browser_ext_dialog import open_store
from gui.assets import get_app_icon, get_logo_pixmap
from settings import settings


# ─────────────────────────────────────────────────────────────────────
# Sidebar nav item
# ─────────────────────────────────────────────────────────────────────

class _NavItem(QPushButton):
    def __init__(self, label: str, icon: str = ""):
        super().__init__(f"  {icon}   {label}" if icon else f"  {label}")
        self.setObjectName("SidebarNavItem")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(40)

    def set_active(self, active: bool):
        self.setProperty("active", "true" if active else "false")
        self.setChecked(active)
        self.style().unpolish(self)
        self.style().polish(self)


# ─────────────────────────────────────────────────────────────────────
# Home tab
# ─────────────────────────────────────────────────────────────────────

class _HomeTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 32, 40, 32)
        outer.setSpacing(22)

        # ── Greeting headline ──
        hero = QLabel("Hey, get back into the flow")
        hero.setProperty("role", "hero")
        hero.setWordWrap(True)
        outer.addWidget(hero)

        # ── Hero row: dark card on the left, stat card on the right ──
        hero_row = QHBoxLayout()
        hero_row.setSpacing(16)

        # Dark hero card (Wispr-style)
        hero_card = QFrame()
        hero_card.setObjectName("HeroCard")
        hero_card.setMinimumHeight(170)
        hc_layout = QVBoxLayout(hero_card)
        hc_layout.setContentsMargins(32, 28, 32, 28)
        hc_layout.setSpacing(6)

        hc_title = QLabel("Speak. Ruby remembers.")
        hc_title.setProperty("role", "heroTitle")
        hc_layout.addWidget(hc_title)

        hc_sub = QLabel("Record any workflow once, replay it with your voice.")
        hc_sub.setProperty("role", "heroSub")
        hc_sub.setWordWrap(True)
        hc_layout.addWidget(hc_sub)

        hc_layout.addStretch(1)

        get_started = QPushButton("Get started")
        get_started.setCursor(Qt.CursorShape.PointingHandCursor)
        get_started.setFixedHeight(38)
        get_started.setMinimumWidth(140)
        get_started.clicked.connect(self._go_routines)
        hc_layout.addWidget(get_started, alignment=Qt.AlignmentFlag.AlignLeft)

        hero_row.addWidget(hero_card, 3)

        # Stat card on the right
        self._stat_card = QFrame()
        self._stat_card.setObjectName("StatCard")
        self._stat_card.setMinimumWidth(220)
        stat_layout = QVBoxLayout(self._stat_card)
        stat_layout.setContentsMargins(28, 24, 28, 24)
        stat_layout.setSpacing(12)

        self._routine_count_label = QLabel("0")
        self._routine_count_label.setProperty("role", "statNum")
        stat_layout.addWidget(self._routine_count_label)
        lbl1 = QLabel("routines")
        lbl1.setProperty("role", "statLabel")
        stat_layout.addWidget(lbl1)

        self._plays_count_label = QLabel("0")
        self._plays_count_label.setProperty("role", "statNum")
        stat_layout.addWidget(self._plays_count_label)
        lbl2 = QLabel("total plays")
        lbl2.setProperty("role", "statLabel")
        stat_layout.addWidget(lbl2)
        stat_layout.addStretch(1)

        hero_row.addWidget(self._stat_card, 2)
        outer.addLayout(hero_row)

        # ── Today section ──
        section_label = QLabel("TODAY")
        section_label.setProperty("role", "section")
        outer.addWidget(section_label)

        self._today_container = QFrame()
        self._today_container.setObjectName("TodayCard")
        self._today_container.setStyleSheet(
            "QFrame#TodayCard { background: white; border: 1px solid #E0DBD3; border-radius: 16px; }"
        )
        tl = QVBoxLayout(self._today_container)
        tl.setContentsMargins(0, 8, 0, 8)
        tl.setSpacing(0)
        self._today_layout = tl

        self._today_empty = QLabel("No routines yet. Say \"Ruby, record my <name> routine\" to teach Ruby one.")
        self._today_empty.setProperty("role", "muted")
        self._today_empty.setStyleSheet("padding: 14px 28px;")
        self._today_empty.setWordWrap(True)
        tl.addWidget(self._today_empty)

        outer.addWidget(self._today_container)
        outer.addStretch(1)

        # Refresh on routine changes
        get_bus().routines_changed.connect(self._refresh)
        self._refresh()

    def _go_routines(self):
        # Climb to main window + switch tab
        w = self.window()
        if hasattr(w, "_switch_tab"):
            w._switch_tab(1)

    def _refresh(self):
        # Fetch routines
        routines = []
        try:
            app = get_app_module()
            if app is not None and getattr(app, "memory", None) is not None:
                routines = app.memory.list_routines_full()
        except Exception:
            pass

        count = len(routines)
        plays = sum(int(r.get("times_replayed", 0) or 0) for r in routines)
        self._routine_count_label.setText(str(count))
        self._plays_count_label.setText(str(plays))

        # Clear today rows (keep the empty label for reuse)
        while self._today_layout.count():
            item = self._today_layout.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()

        if not routines:
            self._today_empty = QLabel(
                "No routines yet. Say \"Ruby, record my <name> routine\" to teach Ruby one."
            )
            self._today_empty.setProperty("role", "muted")
            self._today_empty.setStyleSheet("padding: 14px 28px;")
            self._today_empty.setWordWrap(True)
            self._today_layout.addWidget(self._today_empty)
            return

        # Show the 5 most recent (by created_at if available)
        sorted_routines = sorted(
            routines,
            key=lambda r: r.get("created_at", 0) or 0,
            reverse=True,
        )[:5]

        for i, r in enumerate(sorted_routines):
            row = QHBoxLayout()
            row.setContentsMargins(28, 14, 28, 14)
            row.setSpacing(16)
            name = r.get("display_name") or r.get("name") or "Untitled"
            name_lbl = QLabel(name)
            name_lbl.setStyleSheet(
                "font-family: 'Inter'; font-size: 15px; font-weight: 400; "
                "color: #1C1A17; background: transparent;"
            )
            app_lbl = QLabel(r.get("app_name") or "Desktop")
            app_lbl.setStyleSheet(
                "font-family: 'Inter'; font-size: 13px; font-weight: 400; "
                "color: #9A9389; background: transparent;"
            )
            plays_lbl = QLabel(f"{r.get('times_replayed', 0)} plays")
            plays_lbl.setStyleSheet(
                "font-family: 'Inter'; font-size: 13px; font-weight: 400; "
                "color: #9A9389; background: transparent;"
            )
            row.addWidget(name_lbl, 3)
            row.addWidget(app_lbl, 2)
            row.addStretch(1)
            row.addWidget(plays_lbl)
            row_wrap = QWidget()
            row_wrap.setStyleSheet("background: transparent;")
            row_wrap.setLayout(row)
            self._today_layout.addWidget(row_wrap)
            # Thin divider (not after last)
            if i < len(sorted_routines) - 1:
                sep = QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: #EDE8E0;")
                self._today_layout.addWidget(sep)


# ─────────────────────────────────────────────────────────────────────
# Routines tab (the main card grid)
# ─────────────────────────────────────────────────────────────────────

class _RoutinesTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 32, 40, 32)
        outer.setSpacing(16)

        header_row = QHBoxLayout()
        heading = QLabel("Your routines")
        heading.setProperty("role", "hero")
        header_row.addWidget(heading)
        header_row.addStretch(1)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search routines")
        self._search.setFixedWidth(260)
        self._search.textChanged.connect(self._refresh)
        header_row.addWidget(self._search)
        outer.addLayout(header_row)

        # Empty-state label
        self._empty = QLabel(
            "No routines yet.\nSay \"Ruby, record my <routine name>\" to teach Ruby one."
        )
        self._empty.setProperty("role", "muted")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setStyleSheet("padding: 48px;")
        outer.addWidget(self._empty)

        # One single white card containing all routine rows with thin
        # internal dividers — matches Wispr Flow Snippets style
        self._list_card = QFrame()
        self._list_card.setStyleSheet(
            "QFrame#RoutineListCard { background: white; "
            "border: 1px solid #E0DBD3; border-radius: 16px; }"
        )
        self._list_card.setObjectName("RoutineListCard")
        self._list_layout = QVBoxLayout(self._list_card)
        self._list_layout.setContentsMargins(0, 8, 0, 8)
        self._list_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._list_card)
        outer.addWidget(scroll, 1)

        get_bus().routines_changed.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        # Clear current rows
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()

        routines = []
        try:
            app = get_app_module()
            if app is not None and getattr(app, "memory", None) is not None:
                routines = app.memory.list_routines_full()
        except Exception as e:
            print(f"[gui] list_routines_full failed: {e}", flush=True)

        # Filter by search
        q = self._search.text().strip().lower() if hasattr(self, "_search") else ""
        if q:
            routines = [
                r for r in routines
                if q in (r.get("display_name") or "").lower()
                or q in (r.get("name") or "").lower()
                or q in (r.get("app_name") or "").lower()
            ]

        if not routines:
            self._empty.show()
            self._list_card.hide()
            return
        self._empty.hide()
        self._list_card.show()

        # Rows inside the single card with thin internal dividers
        for i, routine in enumerate(routines):
            row = RoutineRow(routine)
            self._list_layout.addWidget(row)
            # Thin divider between rows (not after last)
            if i < len(routines) - 1:
                sep = QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: #EDE8E0; margin-left: 24px; margin-right: 24px;")
                self._list_layout.addWidget(sep)

        self._list_layout.addStretch(1)


# ─────────────────────────────────────────────────────────────────────
# Help tab
# ─────────────────────────────────────────────────────────────────────

class _HelpTab(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(48, 32, 48, 32)
        outer.setSpacing(20)

        heading = QLabel("Help")
        heading.setProperty("role", "hero")
        outer.addWidget(heading)

        # Card 1 — Voice commands
        card1 = QFrame()
        card1.setObjectName("HelpCard")
        c1l = QVBoxLayout(card1)
        c1l.setContentsMargins(28, 24, 28, 24)
        c1l.setSpacing(8)
        c1_title = QLabel("Voice commands")
        c1_title.setProperty("role", "h1")
        c1l.addWidget(c1_title)
        commands = [
            ("Ruby, do my <routine>", "Play a routine"),
            ("Ruby, record my <routine> routine", "Start recording"),
            ("stop recording", "Save the recording"),
            ("Ruby, watch this video and save as <name>", "Learn from a tutorial video"),
            ("Ruby, mute", "Pause listening"),
            ("stop", "Cancel anything in progress"),
        ]
        for cmd, desc in commands:
            row = QHBoxLayout()
            c = QLabel(f'"{cmd}"')
            c.setStyleSheet("font-family: Consolas, monospace; font-size: 13px;")
            d = QLabel(desc)
            d.setProperty("role", "muted")
            row.addWidget(c, 2)
            row.addWidget(d, 3)
            c1l.addLayout(row)
        tip = QLabel(
            "Ruby runs alongside your screen. Speak naturally — you don't "
            "need to say \"Ruby\" before every follow-up."
        )
        tip.setProperty("role", "muted")
        tip.setWordWrap(True)
        tip.setStyleSheet("padding-top: 10px;")
        c1l.addWidget(tip)
        outer.addWidget(card1)

        # Card 2 — Browser extension
        card2 = QFrame()
        card2.setObjectName("HelpCard")
        c2l = QVBoxLayout(card2)
        c2l.setContentsMargins(28, 24, 28, 24)
        c2l.setSpacing(10)
        c2_title = QLabel("Browser extension")
        c2_title.setProperty("role", "h1")
        c2l.addWidget(c2_title)
        c2_body = QLabel(
            "For commands that read the page you're on — like \"summarize "
            "this article\" or \"fill this form\" — Ruby needs a tiny "
            "browser extension."
        )
        c2_body.setProperty("role", "muted")
        c2_body.setWordWrap(True)
        c2l.addWidget(c2_body)

        # Install buttons row
        btn_row = QHBoxLayout()
        for kind, label in (("chrome", "Chrome / Edge / Brave / Arc"),
                             ("firefox", "Firefox"),
                             ("safari", "Safari (coming soon)")):
            btn = QPushButton(f"Install for {label}  ↗")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if kind == "safari":
                btn.setEnabled(False)
                btn.setToolTip("Safari support is planned for a future update.")
            else:
                btn.clicked.connect(lambda _, k=kind: open_store(k))
            btn_row.addWidget(btn)
        c2l.addLayout(btn_row)

        # Live status indicator
        self._ext_status = QLabel("○  Checking extension status…")
        self._ext_status.setProperty("role", "muted")
        self._ext_status.setStyleSheet("padding-top: 4px; font-size: 12px;")
        c2l.addWidget(self._ext_status)
        self._ext_timer = QTimer(self)
        self._ext_timer.timeout.connect(self._refresh_ext_status)
        self._ext_timer.start(5000)
        QTimer.singleShot(200, self._refresh_ext_status)

        outer.addWidget(card2)

        outer.addStretch(1)
        self.setWidget(container)

    def _refresh_ext_status(self):
        try:
            from browser_bridge import is_extension_alive
            alive = is_extension_alive()
        except Exception:
            alive = False
        if alive:
            self._ext_status.setText("●  Connected — Ruby can see your browser")
            self._ext_status.setStyleSheet(
                "padding-top: 4px; font-size: 12px; color: #16A34A;"
            )
        else:
            self._ext_status.setText("○  Not detected")
            self._ext_status.setStyleSheet(
                "padding-top: 4px; font-size: 12px; color: #7A7268;"
            )


# ─────────────────────────────────────────────────────────────────────
# Main window
# ─────────────────────────────────────────────────────────────────────

def _load_inter_font():
    """Load bundled Inter font so the UI matches Wispr Flow's typography."""
    import os
    from PySide6.QtGui import QFontDatabase
    fonts_dir = os.path.join(os.path.dirname(__file__), "fonts")
    if not os.path.isdir(fonts_dir):
        return
    for fn in os.listdir(fonts_dir):
        if fn.endswith(".ttf"):
            path = os.path.join(fonts_dir, fn)
            fid = QFontDatabase.addApplicationFont(path)
            if fid < 0:
                print(f"[gui] failed to load font: {fn}", flush=True)


class RubyMainWindow(QMainWindow):
    def __init__(self, auth_client=None, sync_client=None):
        super().__init__()
        self._auth = auth_client
        self._sync = sync_client
        self.setObjectName("AppRoot")
        self.setWindowTitle("Ruby")
        self.setWindowIcon(get_app_icon())
        self.resize(1040, 680)
        self.setMinimumSize(860, 580)

        # Load Inter font before applying theme
        _load_inter_font()

        self._apply_theme()

        # Apply theme on change
        settings.on_change(self._on_setting_changed)

        # Layout: horizontal split — sidebar + stack
        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ── Sidebar ──────────────────────────────────────────────────
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(0, 0, 0, 16)
        side_layout.setSpacing(0)

        # Sidebar wordmark: SVG glyph + "Ruby" text in the same row
        logo_row = QWidget()
        logo_row.setObjectName("SidebarLogo")
        lr = QHBoxLayout(logo_row)
        lr.setContentsMargins(24, 20, 24, 20)
        lr.setSpacing(8)
        logo_glyph = QLabel()
        logo_glyph.setPixmap(get_logo_pixmap(36))
        logo_glyph.setFixedSize(36, 36)
        logo_text = QLabel("Ruby")
        logo_text.setStyleSheet(
            "font-family: 'DM Serif Display', Georgia, serif; "
            "font-size: 26px; font-weight: 600; color: #1C1A17;"
        )
        lr.addWidget(logo_glyph)
        lr.addWidget(logo_text)
        lr.addStretch(1)
        side_layout.addWidget(logo_row)

        # User avatar chip (shown when signed in)
        if self._auth and self._auth.is_signed_in:
            email = self._auth.email or "User"
            initial = email[0].upper() if email else "?"
            avatar_row = QHBoxLayout()
            avatar_row.setContentsMargins(24, 0, 24, 12)
            avatar_row.setSpacing(10)
            avatar_circle = QLabel(initial)
            avatar_circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
            avatar_circle.setFixedSize(32, 32)
            avatar_circle.setStyleSheet(
                "background: #7C3AED; color: white; border-radius: 16px; "
                "font-weight: 600; font-size: 14px;"
            )
            avatar_name = QLabel(email)
            avatar_name.setStyleSheet("color: #7A7268; font-size: 12px;")
            avatar_name.setWordWrap(False)
            avatar_row.addWidget(avatar_circle)
            avatar_row.addWidget(avatar_name, 1)
            side_layout.addLayout(avatar_row)

        self._nav_home = _NavItem("Home")
        self._nav_rout = _NavItem("Routines")
        self._nav_learn = _NavItem("Learn")
        self._nav_set = _NavItem("Settings")
        self._nav_help = _NavItem("Help")
        self._nav_home.clicked.connect(lambda: self._switch_tab(0))
        self._nav_rout.clicked.connect(lambda: self._switch_tab(1))
        self._nav_learn.clicked.connect(lambda: self._switch_tab(2))
        self._nav_set.clicked.connect(self._open_settings_modal)
        self._nav_help.clicked.connect(lambda: self._switch_tab(3))
        side_layout.addWidget(self._nav_home)
        side_layout.addWidget(self._nav_rout)
        side_layout.addWidget(self._nav_learn)
        side_layout.addWidget(self._nav_set)
        side_layout.addWidget(self._nav_help)

        side_layout.addStretch(1)

        # Status row
        self._status_label = QLabel("○  Say \"Ruby\" to start")
        self._status_label.setObjectName("SidebarStatus")
        self._status_label.setWordWrap(True)
        side_layout.addWidget(self._status_label)
        get_bus().status_changed.connect(self._on_status)

        # Start / Stop + Record buttons
        btn_container = QVBoxLayout()
        btn_container.setContentsMargins(16, 8, 16, 0)
        btn_container.setSpacing(8)

        start_stop_row = QHBoxLayout()
        start_stop_row.setSpacing(8)
        self._start_btn = QPushButton("▶  Start")
        self._start_btn.setProperty("variant", "primary")
        self._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_btn.setMinimumHeight(42)
        self._start_btn.setToolTip("Activate Ruby without saying the wake word")
        self._start_btn.clicked.connect(self._start_listening)
        self._stop_btn = QPushButton("■  Stop")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setMinimumHeight(42)
        self._stop_btn.setToolTip("Stop the current session — requires saying Ruby to restart")
        self._stop_btn.clicked.connect(self._stop_listening)
        start_stop_row.addWidget(self._start_btn)
        start_stop_row.addWidget(self._stop_btn)
        btn_container.addLayout(start_stop_row)

        # Mute/unmute row — only visible while a session is active.
        # Toggles the mic stream on voice_input (stop() / start()) so users
        # can silence Ruby mid-task without ending the session.
        self._mute_btn = QPushButton("🎙  Mute mic")
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.setMinimumHeight(42)
        self._mute_btn.setToolTip("Pause the microphone — click again to resume")
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._mute_btn.hide()  # hidden until session starts
        self._mic_muted = False
        btn_container.addWidget(self._mute_btn)

        side_layout.addLayout(btn_container)

        root_layout.addWidget(sidebar)

        # ── Content stack ────────────────────────────────────────────
        # Indices: 0=Home, 1=Routines, 2=Learn, 3=Help (Settings is a modal)
        self._stack = QStackedWidget()
        self._stack.addWidget(_HomeTab())
        self._stack.addWidget(_RoutinesTab())
        self._stack.addWidget(LearnTab())
        self._stack.addWidget(_HelpTab())
        root_layout.addWidget(self._stack, 1)

        self._switch_tab(0)

        # Hook the rename prompt signal (fired post-recording / post-video)
        get_bus().ask_rename_routine.connect(self._prompt_rename)

    def closeEvent(self, event):
        """Closing the window quits the app — tray feature was removed."""
        event.accept()
        QApplication.instance().quit()

    # ── Theme ──────────────────────────────────────────────────────

    def _apply_theme(self):
        palette = current_palette(settings.get("theme"))
        self.setStyleSheet(get_qss(palette))

    def _on_setting_changed(self, key: str, value):
        if key == "theme":
            self._apply_theme()

    # ── Tabs ───────────────────────────────────────────────────────

    def _switch_tab(self, idx: int):
        """idx maps to stack index: 0=Home, 1=Routines, 2=Learn, 3=Help.
        Settings (nav_set) is a modal — not a stack page."""
        self._stack.setCurrentIndex(idx)
        navs = [self._nav_home, self._nav_rout, self._nav_learn, None, self._nav_help]
        # Active mapping: idx 0→home, 1→routines, 2→learn, 3→help (skipping settings at mapping index 3)
        active_map = {0: self._nav_home, 1: self._nav_rout, 2: self._nav_learn, 3: self._nav_help}
        active = active_map.get(idx)
        for nav in (self._nav_home, self._nav_rout, self._nav_learn, self._nav_help):
            nav.set_active(nav is active)
        # Settings nav stays inactive since it's a modal trigger
        self._nav_set.set_active(False)

    # ── Status ─────────────────────────────────────────────────────

    def _on_status(self, text: str):
        self._status_label.setText(text)

    # ── Settings modal ─────────────────────────────────────────────

    def _open_settings_modal(self):
        dlg = SettingsModal(self, auth_client=self._auth)
        dlg.exec()

    # ── Start / Stop listening ─────────────────────────────────────

    def _start_listening(self):
        """Flip Ruby into an active session without saying the wake word."""
        app = get_app_module()
        if app is None:
            QMessageBox.warning(self, "Not ready", "Ruby isn't fully initialized yet.")
            return
        threading.Thread(target=app.start_session_from_gui, daemon=True).start()
        # If the mic was muted from a previous session, bring it back online
        # so "Mute mic" is the honest label when the button reappears.
        if self._mic_muted:
            try:
                if app.voice_input is not None and not app.voice_input._running:
                    app.voice_input.start()
            except Exception:
                pass
            self._mic_muted = False
        self._mute_btn.setText("🎙  Mute mic")
        self._mute_btn.show()

    def _stop_listening(self):
        """Fully shut the session down — restart requires saying Ruby."""
        app = get_app_module()
        if app is None:
            return
        threading.Thread(target=app.shutdown_session, daemon=True).start()
        self._mute_btn.hide()

    def _toggle_mute(self):
        """Flip the mic stream on/off without ending the session."""
        app = get_app_module()
        if app is None or app.voice_input is None:
            return
        if self._mic_muted:
            try:
                app.voice_input.start()
            except Exception as e:
                print(f"[gui] mic resume failed: {e}", flush=True)
                return
            self._mic_muted = False
            self._mute_btn.setText("🎙  Mute mic")
            get_bus().status_changed.emit("● Active — speak any command")
        else:
            try:
                app.voice_input.stop()
            except Exception as e:
                print(f"[gui] mic mute failed: {e}", flush=True)
                return
            self._mic_muted = True
            self._mute_btn.setText("🔇  Unmute mic")
            get_bus().status_changed.emit("○ Mic muted — click Unmute to resume")

    # ── Post-save rename prompt ────────────────────────────────────

    def _prompt_rename(self, routine_name: str):
        """Open the rename dialog. Fired when the user tells Ruby they want
        to rename — app.py already handled the voice-first keep/rename
        decision, so we go straight to the name dialog here."""
        dlg = NameDialog(self, title="Rename routine", initial=routine_name)
        self.raise_()
        self.activateWindow()
        if dlg.exec() and dlg.result_name and dlg.result_name != routine_name:
            app = get_app_module()
            if app is None:
                return
            ok, err = app.memory.rename_routine(routine_name, dlg.result_name)
            if not ok:
                QMessageBox.warning(self, "Couldn't rename", err)
            else:
                get_bus().routines_changed.emit()
                try:
                    app.voice_output.speak(
                        f"Done. You can say 'do my {dlg.result_name}' to replay it."
                    )
                except Exception:
                    pass
