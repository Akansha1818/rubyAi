"""Asset loaders — window icon (PNG), inline wordmark (SVG), plus
runtime-drawn Google G icon and auth-hero illustration."""

import math
import os
from PySide6.QtCore import Qt, QSize, QRectF, QPointF
from PySide6.QtGui import (
    QIcon, QPixmap, QPainter, QColor, QBrush, QPen, QLinearGradient,
    QRadialGradient, QPainterPath, QFont,
)


def _assets_dir() -> str:
    return os.path.join(os.path.dirname(__file__), "..", "assests")


def get_app_icon() -> QIcon:
    """Window + taskbar icon. Cached by Qt so cheap to call many times."""
    path = os.path.join(_assets_dir(), "Icon-iOS-Dark-1024x1024@1x.png")
    if os.path.isfile(path):
        return QIcon(path)
    return QIcon()


def get_logo_pixmap(size: int = 22) -> QPixmap:
    """Render the SVG wordmark at the given size. Returns a transparent
    QPixmap you can drop next to a QLabel.

    The source SVG has a 750x750 viewBox but the ink only fills a small
    central region (~298-452 x 291-485). We crop to that tight bbox so
    the glyph fills the target size instead of rendering at 20% scale."""
    try:
        from PySide6.QtSvg import QSvgRenderer
        from PySide6.QtCore import QRect
    except ImportError:
        return QPixmap()
    path = os.path.join(_assets_dir(), "logo-1.svg")
    if not os.path.isfile(path):
        return QPixmap()
    renderer = QSvgRenderer(path)
    # Tight bounding box of the ink (with a few px padding)
    renderer.setViewBox(QRect(290, 283, 170, 210))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    return pm


_GOOGLE_G_SVG = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
<path fill="#4285F4" d="M45.12 24.5c0-1.56-.14-3.06-.4-4.5H24v8.51h11.84c-.51 2.75-2.06 5.08-4.39 6.64v5.52h7.11c4.16-3.83 6.56-9.47 6.56-16.17z"/>
<path fill="#34A853" d="M24 46c5.94 0 10.92-1.97 14.56-5.33l-7.11-5.52c-1.97 1.32-4.49 2.1-7.45 2.1-5.73 0-10.58-3.87-12.31-9.07H4.34v5.7C7.96 41.07 15.4 46 24 46z"/>
<path fill="#FBBC05" d="M11.69 28.18C11.25 26.86 11 25.45 11 24s.25-2.86.69-4.18v-5.7H4.34C2.85 17.09 2 20.45 2 24c0 3.55.85 6.91 2.34 9.88l7.35-5.7z"/>
<path fill="#EA4335" d="M24 10.75c3.23 0 6.13 1.11 8.41 3.29l6.31-6.31C34.91 4.18 29.93 2 24 2 15.4 2 7.96 6.93 4.34 14.12l7.35 5.7C13.42 14.62 18.27 10.75 24 10.75z"/>
</svg>'''


_EYE_OPEN_SVG = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#7A7268" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>
<circle cx="12" cy="12" r="3"/>
</svg>'''

_EYE_OFF_SVG = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#7A7268" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/>
<line x1="1" y1="1" x2="23" y2="23"/>
</svg>'''


def _render_svg(svg_bytes: bytes, size: int) -> QPixmap:
    try:
        from PySide6.QtSvg import QSvgRenderer
        from PySide6.QtCore import QByteArray
    except ImportError:
        return QPixmap()
    renderer = QSvgRenderer(QByteArray(svg_bytes))
    scale = 3
    big = QPixmap(size * scale, size * scale)
    big.fill(Qt.GlobalColor.transparent)
    p = QPainter(big)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(p)
    p.end()
    return big.scaled(
        size, size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def get_eye_icon(open: bool = True, size: int = 20) -> QIcon:
    """Eye / eye-slash icon for password visibility toggles."""
    svg = _EYE_OPEN_SVG if open else _EYE_OFF_SVG
    return QIcon(_render_svg(svg, size))


def get_google_icon(size: int = 20) -> QIcon:
    """Return the four-color Google G as a QIcon, rendered from an inline SVG.

    We render at 4x the requested size then smooth-scale down — small SVGs
    drawn directly at 20px pick up aliasing and the colors mush together."""
    try:
        from PySide6.QtSvg import QSvgRenderer
        from PySide6.QtCore import QByteArray
    except ImportError:
        return QIcon()
    renderer = QSvgRenderer(QByteArray(_GOOGLE_G_SVG))
    scale = 4
    big = QPixmap(size * scale, size * scale)
    big.fill(Qt.GlobalColor.transparent)
    p = QPainter(big)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(p)
    p.end()
    pm = big.scaled(
        size, size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    return QIcon(pm)


def get_auth_hero_pixmap(width: int = 600, height: int = 360) -> QPixmap:
    """Hand-drawn illustration for the auth hero. No asset files — pure Qt.

    A stylized window mockup floating over soft purple glow, cursor circle,
    and a subtle Ruby-brand sparkle. Matches the dark right-panel aesthetic."""
    pm = QPixmap(width, height)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # 1) Soft purple radial glow behind everything
    glow = QRadialGradient(width * 0.55, height * 0.55, width * 0.6)
    glow.setColorAt(0.0, QColor(124, 58, 237, 90))   # #7C3AED @ 35%
    glow.setColorAt(0.6, QColor(124, 58, 237, 20))
    glow.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(glow))
    p.drawEllipse(0, 0, width, height)

    # 2) Faux app window (rounded rect) with title bar dots
    win_rect = QRectF(width * 0.12, height * 0.14, width * 0.76, height * 0.70)
    shadow = QRadialGradient(win_rect.center().x(), win_rect.center().y() + 40, width * 0.5)
    shadow.setColorAt(0.0, QColor(0, 0, 0, 120))
    shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setBrush(QBrush(shadow))
    p.drawEllipse(win_rect.adjusted(-20, 20, 20, 20))

    # Window body — warm cream gradient (echoes the left column)
    body = QLinearGradient(win_rect.topLeft(), win_rect.bottomRight())
    body.setColorAt(0.0, QColor("#F8F3EA"))
    body.setColorAt(1.0, QColor("#ECE4D5"))
    p.setBrush(QBrush(body))
    p.setPen(QPen(QColor(255, 255, 255, 30), 1))
    path = QPainterPath()
    path.addRoundedRect(win_rect, 14, 14)
    p.drawPath(path)

    # Title bar strip
    title_h = 28
    title_rect = QRectF(win_rect.x(), win_rect.y(), win_rect.width(), title_h)
    p.setBrush(QBrush(QColor("#E6DECC")))
    title_path = QPainterPath()
    title_path.addRoundedRect(title_rect, 14, 14)
    # Clip bottom half of the rounded title so it meets the body flat
    p.setClipRect(title_rect.x(), title_rect.y(), title_rect.width(), title_rect.height())
    p.drawPath(title_path)
    p.setClipping(False)

    # Traffic-light dots
    p.setBrush(QBrush(QColor("#E96F5A")))
    p.drawEllipse(QPointF(win_rect.x() + 18, win_rect.y() + title_h / 2), 5, 5)
    p.setBrush(QBrush(QColor("#F3BE4F")))
    p.drawEllipse(QPointF(win_rect.x() + 34, win_rect.y() + title_h / 2), 5, 5)
    p.setBrush(QBrush(QColor("#69BE6B")))
    p.drawEllipse(QPointF(win_rect.x() + 50, win_rect.y() + title_h / 2), 5, 5)

    # Fake content lines (document rows)
    line_y = win_rect.y() + title_h + 24
    line_x = win_rect.x() + 28
    line_w = win_rect.width() - 56
    widths = [0.85, 0.65, 0.78, 0.45, 0.70, 0.55]
    p.setBrush(QBrush(QColor("#8A8070")))
    for w in widths:
        p.drawRoundedRect(QRectF(line_x, line_y, line_w * w, 6), 3, 3)
        line_y += 18
    # A highlighted "target" pill — what Ruby is pointing at
    target_y = line_y - 18 * 3
    target_w = line_w * 0.30
    target_rect = QRectF(line_x, target_y, target_w, 6)
    p.setBrush(QBrush(QColor("#7C3AED")))
    p.drawRoundedRect(target_rect, 3, 3)

    # 3) Ruby cursor indicator — pulse ring pointing at the highlighted target
    cursor_cx = target_rect.right() + 22
    cursor_cy = target_rect.center().y()
    for radius, alpha in ((22, 40), (16, 80), (11, 160)):
        p.setBrush(QBrush(QColor(124, 58, 237, alpha)))
        p.drawEllipse(QPointF(cursor_cx, cursor_cy), radius, radius)
    p.setBrush(QBrush(QColor("#FFFFFF")))
    p.drawEllipse(QPointF(cursor_cx, cursor_cy), 4, 4)

    # 4) A soft sparkle in the top-right — serif accent
    p.setPen(QPen(QColor(245, 241, 234, 180), 2))
    sx, sy = width * 0.82, height * 0.18
    p.drawLine(QPointF(sx - 10, sy), QPointF(sx + 10, sy))
    p.drawLine(QPointF(sx, sy - 10), QPointF(sx, sy + 10))
    p.setPen(QPen(QColor(245, 241, 234, 110), 1))
    p.drawLine(QPointF(sx - 6, sy - 6), QPointF(sx + 6, sy + 6))
    p.drawLine(QPointF(sx - 6, sy + 6), QPointF(sx + 6, sy - 6))

    p.end()
    return pm
