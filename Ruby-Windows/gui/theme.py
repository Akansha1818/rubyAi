"""Color and typography tokens for Ruby's Wispr Flow-inspired theme.

Single source of truth for all visual constants. Both light and dark
palettes live here; `get_qss()` builds the stylesheet at runtime so
theme switching is just a re-apply."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    bg: str
    surface: str
    surface_hover: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_bg: str
    accent_hover: str
    danger: str
    success: str


LIGHT = Palette(
    bg="#F6F2EC",
    surface="#FFFFFF",
    surface_hover="#FAF7F0",
    border="#E8E2D8",
    text="#1C1A17",
    text_muted="#7A7268",
    accent="#7C3AED",
    accent_bg="#F3EEFF",
    accent_hover="#6D28D9",
    danger="#DC2626",
    success="#16A34A",
)

DARK = Palette(
    bg="#1C1A17",
    surface="#26231F",
    surface_hover="#2E2A25",
    border="#3A352E",
    text="#F5F1EA",
    text_muted="#8B8378",
    accent="#A78BFA",
    accent_bg="#2A1F3D",
    accent_hover="#C4B5FD",
    danger="#F87171",
    success="#4ADE80",
)


FONT_SERIF = '"DM Serif Display", "Playfair Display", Georgia, serif'
FONT_SANS = '"Inter", "Segoe UI", -apple-system, sans-serif'
# Inter is now bundled — the font-family: "Inter" will resolve to the
# loaded .ttf files rather than falling back to Segoe UI.


def get_qss(palette: Palette) -> str:
    p = palette
    return f"""
    /* ── Base ─────────────────────────────────────────────────────── */
    QMainWindow, QDialog, #AppRoot {{
        background: {p.bg};
        color: {p.text};
        font-family: {FONT_SANS};
        font-size: 14px;
    }}

    QWidget {{
        color: {p.text};
        font-family: {FONT_SANS};
    }}

    QLabel {{
        background: transparent;
        color: {p.text};
    }}

    QLabel[role="muted"] {{
        color: {p.text_muted};
    }}

    QLabel[role="hero"] {{
        font-family: {FONT_SERIF};
        font-size: 28px;
        color: {p.text};
    }}

    QLabel[role="h1"] {{
        font-family: {FONT_SERIF};
        font-size: 22px;
        color: {p.text};
    }}

    QLabel[role="h2"] {{
        font-size: 18px;
        font-weight: 600;
        color: {p.text};
    }}

    QLabel[role="section"] {{
        font-size: 11px;
        font-weight: 600;
        color: {p.text_muted};
        letter-spacing: 1px;
        text-transform: uppercase;
    }}

    /* ── Sidebar ──────────────────────────────────────────────────── */
    #Sidebar {{
        background: {p.bg};
        border-right: 1px solid {p.border};
    }}

    #SidebarLogo {{
        font-family: {FONT_SERIF};
        font-size: 22px;
        color: {p.text};
        padding: 24px 24px 32px 24px;
    }}

    #SidebarNavItem {{
        background: transparent;
        border: none;
        color: {p.text_muted};
        text-align: left;
        padding: 10px 24px;
        font-size: 14px;
        font-weight: 500;
    }}

    #SidebarNavItem:hover {{
        color: {p.text};
    }}

    #SidebarNavItem[active="true"] {{
        color: {p.accent};
        font-weight: 600;
    }}

    #SidebarStatus {{
        color: {p.text_muted};
        padding: 8px 24px;
        font-size: 12px;
    }}

    /* ── Cards ────────────────────────────────────────────────────── */
    #Card, #RoutineCard, #SettingsCard, #HelpCard, #StatCard {{
        background: {p.surface};
        border: 1px solid {p.border};
        border-radius: 18px;
    }}

    #RoutineCard:hover {{
        background: {p.surface_hover};
    }}

    #HeroCard {{
        background: #1C1A17;
        border-radius: 20px;
        border: none;
    }}

    #HeroCard QLabel[role="heroTitle"] {{
        font-family: {FONT_SERIF};
        font-size: 30px;
        color: #F5F1EA;
        background: transparent;
    }}

    #HeroCard QLabel[role="heroSub"] {{
        color: #B8B0A3;
        font-size: 13px;
        background: transparent;
    }}

    #HeroCard QPushButton {{
        background: #F5F1EA;
        color: #1C1A17;
        border: none;
        border-radius: 10px;
        padding: 10px 22px;
        font-size: 14px;
        font-weight: 600;
    }}

    #HeroCard QPushButton:hover {{
        background: #FFFFFF;
    }}

    #StatCard QLabel[role="statNum"] {{
        font-family: {FONT_SERIF};
        font-size: 34px;
        color: {p.text};
    }}

    #StatCard QLabel[role="statLabel"] {{
        color: {p.text_muted};
        font-size: 13px;
    }}

    /* ── Buttons ──────────────────────────────────────────────────── */
    QPushButton {{
        background: {p.surface};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 8px 14px;
        color: {p.text};
        font-size: 13px;
    }}

    QPushButton:hover {{
        background: {p.surface_hover};
        border: 1px solid {p.accent};
    }}

    QPushButton[variant="primary"] {{
        background: {p.accent};
        border: 1px solid {p.accent};
        color: white;
        font-weight: 600;
        font-size: 14px;
    }}

    QPushButton[variant="primary"]:hover {{
        background: {p.accent_hover};
        border: 1px solid {p.accent_hover};
    }}

    QPushButton[variant="ghost"] {{
        background: transparent;
        border: none;
        color: {p.text_muted};
    }}

    QPushButton[variant="ghost"]:hover {{
        color: {p.text};
    }}

    QPushButton[variant="danger"] {{
        background: {p.surface};
        border: 1px solid {p.border};
        color: {p.danger};
        font-weight: 500;
    }}

    QPushButton[variant="danger"]:hover {{
        background: {p.danger};
        color: white;
        border: 1px solid {p.danger};
    }}

    /* ── Inputs ───────────────────────────────────────────────────── */
    QLineEdit {{
        background: {p.surface};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 10px 14px;
        color: {p.text};
        font-size: 14px;
        selection-background-color: {p.accent_bg};
    }}

    QLineEdit:focus {{
        border: 1px solid {p.accent};
    }}

    /* ── Sliders ──────────────────────────────────────────────────── */
    QSlider::groove:horizontal {{
        height: 4px;
        background: {p.border};
        border-radius: 2px;
    }}

    QSlider::handle:horizontal {{
        background: {p.accent};
        width: 18px;
        height: 18px;
        margin: -7px 0;
        border-radius: 9px;
    }}

    QSlider::sub-page:horizontal {{
        background: {p.accent};
        border-radius: 2px;
    }}

    /* ── ScrollArea ───────────────────────────────────────────────── */
    QScrollArea {{
        background: transparent;
        border: none;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 0;
    }}

    QScrollBar::handle:vertical {{
        background: {p.border};
        border-radius: 5px;
        min-height: 30px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: {p.text_muted};
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}

    /* ── ComboBox ─────────────────────────────────────────────────── */
    QComboBox {{
        background: {p.surface};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 8px 14px;
        color: {p.text};
    }}

    QComboBox:hover {{
        border: 1px solid {p.accent};
    }}

    QComboBox QAbstractItemView {{
        background: {p.surface};
        border: 1px solid {p.border};
        selection-background-color: {p.accent_bg};
        selection-color: {p.text};
        outline: none;
    }}
    """


def current_palette(theme: str) -> Palette:
    return DARK if theme == "dark" else LIGHT
