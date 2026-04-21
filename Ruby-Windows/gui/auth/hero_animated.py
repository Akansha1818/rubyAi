"""Animated hero illustration for the auth window right panel.

Paints a faux app-window mockup with document lines and a Ruby cursor
that travels between three "target" lines, with pulse rings + a slow
purple glow oscillation. Pure Qt — no asset files."""

import math
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QBrush, QPen, QLinearGradient, QRadialGradient,
    QPainterPath,
)
from PySide6.QtWidgets import QWidget


class AnimatedAuthHero(QWidget):
    """Animated counterpart to gui.assets.get_auth_hero_pixmap."""

    FPS = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 320)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(int(1000 / self.FPS))

    def _tick(self):
        self._t += 1.0 / self.FPS
        self.update()

    # Easing so the cursor glides instead of linear-sliding
    @staticmethod
    def _ease(p: float) -> float:
        # cubic ease-in-out
        return 3 * p * p - 2 * p * p * p

    def paintEvent(self, _event):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)

        t = self._t

        # 1) Soft purple radial glow — slow breath on opacity + slight drift
        breath = 0.5 + 0.5 * math.sin(t * 0.6)  # 0..1
        glow = QRadialGradient(
            w * (0.48 + 0.03 * math.sin(t * 0.3)),
            h * (0.52 + 0.02 * math.cos(t * 0.4)),
            w * 0.62,
        )
        glow.setColorAt(0.0, QColor(124, 58, 237, int(60 + 45 * breath)))
        glow.setColorAt(0.6, QColor(124, 58, 237, int(12 + 10 * breath)))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(glow))
        p.drawEllipse(0, 0, w, h)

        # 2) Faux app window — left-anchored (small left inset, wide body)
        #    so it aligns with the headline/subtitle text beside it.
        win_rect = QRectF(w * 0.04, h * 0.14, w * 0.88, h * 0.68)
        # Drop shadow
        shadow = QRadialGradient(
            win_rect.center().x(), win_rect.center().y() + 38, w * 0.55
        )
        shadow.setColorAt(0.0, QColor(0, 0, 0, 110))
        shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(shadow))
        p.drawEllipse(win_rect.adjusted(-18, 22, 18, 22))

        # Window body gradient
        body = QLinearGradient(win_rect.topLeft(), win_rect.bottomRight())
        body.setColorAt(0.0, QColor("#F8F3EA"))
        body.setColorAt(1.0, QColor("#ECE4D5"))
        p.setBrush(QBrush(body))
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        body_path = QPainterPath()
        body_path.addRoundedRect(win_rect, 14, 14)
        p.drawPath(body_path)
        p.setPen(Qt.PenStyle.NoPen)

        # Title bar strip
        title_h = 28
        title_rect = QRectF(
            win_rect.x(), win_rect.y(), win_rect.width(), title_h
        )
        p.save()
        p.setClipRect(title_rect)
        tbar_path = QPainterPath()
        tbar_path.addRoundedRect(title_rect, 14, 14)
        p.setBrush(QBrush(QColor("#E6DECC")))
        p.drawPath(tbar_path)
        p.restore()

        # Traffic-light dots
        p.setBrush(QBrush(QColor("#E96F5A")))
        p.drawEllipse(QPointF(win_rect.x() + 18, win_rect.y() + title_h / 2), 5, 5)
        p.setBrush(QBrush(QColor("#F3BE4F")))
        p.drawEllipse(QPointF(win_rect.x() + 34, win_rect.y() + title_h / 2), 5, 5)
        p.setBrush(QBrush(QColor("#69BE6B")))
        p.drawEllipse(QPointF(win_rect.x() + 50, win_rect.y() + title_h / 2), 5, 5)

        # 3) Content lines — three of them get to be "targets" the cursor visits
        #    Store their rects so we can drive the cursor and highlight them.
        line_x = win_rect.x() + 28
        line_w = win_rect.width() - 56
        row_y = win_rect.y() + title_h + 26
        row_h = 18
        widths = [0.85, 0.65, 0.78, 0.45, 0.70, 0.55]
        target_indices = [1, 3, 4]  # which rows get the highlight treatment
        target_rects = []
        p.setBrush(QBrush(QColor("#8A8070")))
        for i, fw in enumerate(widths):
            rr = QRectF(line_x, row_y + i * row_h, line_w * fw, 6)
            if i in target_indices:
                target_rects.append(rr)
            p.setBrush(QBrush(QColor("#8A8070")))
            p.drawRoundedRect(rr, 3, 3)

        # 4) Figure out which target the cursor is on / traveling toward
        #    Cycle: dwell 1.2s on a target, transit 0.9s to the next.
        DWELL = 1.2
        TRANSIT = 0.9
        CYCLE = DWELL + TRANSIT
        total = CYCLE * len(target_rects)
        phase = t % total
        idx = int(phase // CYCLE)
        local = phase - idx * CYCLE
        next_idx = (idx + 1) % len(target_rects)

        src = target_rects[idx]
        dst = target_rects[next_idx]
        src_cx = src.right() + 16
        src_cy = src.center().y()
        dst_cx = dst.right() + 16
        dst_cy = dst.center().y()

        if local < DWELL:
            cx, cy = src_cx, src_cy
            dwelling = True
            dwell_frac = local / DWELL
            active_rect = src
        else:
            dwelling = False
            tp = self._ease((local - DWELL) / TRANSIT)
            cx = src_cx + (dst_cx - src_cx) * tp
            cy = src_cy + (dst_cy - src_cy) * tp
            active_rect = None

        # Highlight the active target in purple (the one being "clicked")
        if active_rect is not None:
            # Purple bar on top of the existing grey line
            p.setBrush(QBrush(QColor("#7C3AED")))
            p.drawRoundedRect(active_rect, 3, 3)

        # 5) Pulse rings on the cursor while dwelling, faint trail while moving
        if dwelling:
            # Two breathing rings
            pulse1 = 0.5 + 0.5 * math.sin(t * 3.2)
            pulse2 = 0.5 + 0.5 * math.sin(t * 3.2 + math.pi / 2)
            r1 = 14 + 10 * pulse1
            r2 = 10 + 6 * pulse2
            p.setBrush(QBrush(QColor(124, 58, 237, int(50 + 30 * (1 - pulse1)))))
            p.drawEllipse(QPointF(cx, cy), r1, r1)
            p.setBrush(QBrush(QColor(124, 58, 237, int(90 + 40 * (1 - pulse2)))))
            p.drawEllipse(QPointF(cx, cy), r2, r2)
        else:
            p.setBrush(QBrush(QColor(124, 58, 237, 110)))
            p.drawEllipse(QPointF(cx, cy), 11, 11)

        # Cursor core dot
        p.setBrush(QBrush(QColor(124, 58, 237)))
        p.drawEllipse(QPointF(cx, cy), 7, 7)
        p.setBrush(QBrush(QColor("#FFFFFF")))
        p.drawEllipse(QPointF(cx, cy), 3.2, 3.2)

        # 6) A gently twinkling sparkle top-right — serif accent
        sparkle = 0.5 + 0.5 * math.sin(t * 2.0)
        alpha_outer = int(120 + 100 * sparkle)
        alpha_inner = int(80 + 60 * sparkle)
        sx, sy = w * 0.84, h * 0.20
        p.setPen(QPen(QColor(245, 241, 234, alpha_outer), 2))
        p.drawLine(QPointF(sx - 10, sy), QPointF(sx + 10, sy))
        p.drawLine(QPointF(sx, sy - 10), QPointF(sx, sy + 10))
        p.setPen(QPen(QColor(245, 241, 234, alpha_inner), 1))
        p.drawLine(QPointF(sx - 6, sy - 6), QPointF(sx + 6, sy + 6))
        p.drawLine(QPointF(sx - 6, sy + 6), QPointF(sx + 6, sy - 6))

        p.end()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        if not self._timer.isActive():
            self._timer.start(int(1000 / self.FPS))
        super().showEvent(event)
