"""Transparent always-on-top overlay using pygame + Win32.
Non-blocking — runs in a background thread."""

import ctypes
import ctypes.wintypes
import threading
import math
import time
import os

# Suppress pygame welcome message
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame

user32 = ctypes.windll.user32

# Win32 constants
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x80000
WS_EX_TRANSPARENT = 0x20
WS_EX_TOPMOST = 0x8
WS_EX_TOOLWINDOW = 0x80
LWA_COLORKEY = 0x1
HWND_TOPMOST = ctypes.wintypes.HWND(-1)  # Must be HWND type, not plain int
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010


class RubyOverlay:
    """Pygame-based transparent overlay with animated guide cursor."""

    # Chroma key for Win32 layered-window transparency. Must be a color
    # that CANNOT appear in any anti-aliased blend of our pink palette,
    # otherwise edge pixels leak through. Pure cyan (0,255,255) is far
    # from any pink in RGB space — safe.
    TRANSPARENT_COLOR = (0, 255, 255)
    # Brand: hot pink (Wonder-style filled cursor + pill).
    BRAND_COLOR = (255, 20, 120)          # #FF1478 main hot pink
    BRAND_HIGHLIGHT = (255, 140, 190)     # lighter pink for gloss highlight
    BRAND_SHADOW = (200, 10, 90)          # deeper edge
    BRAND_COLOR_ALPHA = (255, 20, 120, 240)  # pill fill
    CURSOR_SCALE = 1.3  # SVG is 21x22 — scale up so it's visible on screen

    def __init__(self):
        self.cursor_x = -100.0
        self.cursor_y = -100.0
        self.target_x = -100.0
        self.target_y = -100.0
        self.visible = False
        self.is_error = False
        self.is_loading = False
        self.step_text = ""
        self._pulse_phase = 0.0
        self._loading_phase = 0.0
        self._thread = None
        self._running = False

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        # Make DPI aware so we get real screen resolution
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

        # Get real screen size
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        print(f"[overlay] Screen: {sw}x{sh}", flush=True)

        # Init pygame with no frame
        os.environ["SDL_VIDEO_WINDOW_POS"] = "0,0"
        pygame.init()
        screen = pygame.display.set_mode((sw, sh), pygame.NOFRAME)
        pygame.display.set_caption("Ruby")

        # Get the pygame window handle
        hwnd = pygame.display.get_wm_info()["window"]

        # Make it layered, transparent, click-through, topmost, no taskbar
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            hwnd, GWL_EXSTYLE,
            style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
        )

        # Set color key transparency — TRANSPARENT_COLOR pixels become invisible
        r, g, b = self.TRANSPARENT_COLOR
        colorref = r | (g << 8) | (b << 16)
        user32.SetLayeredWindowAttributes(hwnd, colorref, 0, LWA_COLORKEY)

        # Force topmost with proper argtypes
        user32.SetWindowPos.argtypes = [
            ctypes.wintypes.HWND, ctypes.wintypes.HWND,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = ctypes.wintypes.BOOL
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )

        # Bundled Instrument Sans Medium. Loaded from the TTF file
        # directly so we don't depend on system-installed fonts.
        font_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "assests", "fonts", "InstrumentSans-Medium.ttf",
        )
        font = None

        def _try_font(loader, label):
            """Load a font and verify it actually renders. pygame can hand
            back a font object that fails on every call (NULL pointer
            crash) when SDL_ttf can't parse the file or the size is bad."""
            try:
                f = loader()
            except Exception as e:
                print(f"[overlay] {label} load failed: {e}", flush=True)
                return None
            if f is None:
                return None
            try:
                _ = f.size(" ")
                _ = f.render("A", True, (255, 255, 255))
            except Exception as e:
                print(f"[overlay] {label} loaded but unusable: {e}", flush=True)
                return None
            return f

        if os.path.isfile(font_path):
            font = _try_font(lambda: pygame.font.Font(font_path, 18),
                             "Instrument Sans (bundled)")
        else:
            print(f"[overlay] font file not found: {font_path}", flush=True)

        if font is None:
            font = _try_font(lambda: pygame.font.SysFont("Helvetica", 18),
                             "Helvetica")
        if font is None:
            font = _try_font(lambda: pygame.font.SysFont("Arial", 18), "Arial")
        if font is None:
            font = _try_font(lambda: pygame.font.SysFont("Segoe UI", 18),
                             "Segoe UI")
        if font is None:
            # Last resort — pygame's default font. Always works.
            font = pygame.font.Font(None, 22)
            print("[overlay] using pygame default font", flush=True)

        # Pre-render the cursor SVG shape onto a surface with per-pixel alpha
        cursor_surf = self._build_cursor_surface()
        clock = pygame.time.Clock()

        print("[overlay] Window created", flush=True)

        while self._running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self._running = False

            # Clear with transparent color
            screen.fill(self.TRANSPARENT_COLOR)

            if self.visible:
                # Smooth interpolation
                ease = 0.12
                self.cursor_x += (self.target_x - self.cursor_x) * ease
                self.cursor_y += (self.target_y - self.cursor_y) * ease

                x = int(self.cursor_x)
                y = int(self.cursor_y)

                # Blit the SVG cursor — tip of arrow at (x, y)
                cw, ch = cursor_surf.get_size()
                screen.blit(cursor_surf, (x, y))

                # Hot-pink pill with white text — clean, no halo.
                if self.step_text:
                    text = self.step_text

                    # Manual letter-spacing — pygame.font has no built-in
                    # tracking, so we render each glyph separately and
                    # insert a few px between them. Spaces are handled as
                    # a fixed-width spacer because pygame's font.render
                    # returns NULL for ' ' on some builds.
                    letter_spacing = 1
                    space_w = font.size(" ")[0] or font.get_height() // 3
                    glyph_surfs = []
                    widths = []
                    for c in text:
                        if c == " " or not c.strip():
                            glyph_surfs.append(None)
                            widths.append(space_w)
                            continue
                        try:
                            g = font.render(c, True, (255, 255, 255))
                            glyph_surfs.append(g)
                            widths.append(g.get_width())
                        except Exception:
                            glyph_surfs.append(None)
                            widths.append(space_w)
                    th = max(
                        (g.get_height() for g in glyph_surfs if g is not None),
                        default=font.get_height(),
                    )
                    tw = sum(widths) + letter_spacing * max(0, len(widths) - 1)
                    text_surf = pygame.Surface((max(1, tw), th), pygame.SRCALPHA)
                    cx_draw = 0
                    for g, gw in zip(glyph_surfs, widths):
                        if g is not None:
                            text_surf.blit(g, (cx_draw, 0))
                        cx_draw += gw + letter_spacing

                    pad_x = 22
                    pad_y = 12
                    box_w = tw + pad_x * 2
                    box_h = th + pad_y * 2
                    radius = int(box_h / 2)

                    # Anchor the pill's top-left corner near the cursor's
                    # tail (bottom-right of the cursor image). The SVG's
                    # tail sits at roughly (88%, 88%) of its bounding box.
                    tail_x = x + int(cw * 0.88)
                    tail_y = y + int(ch * 0.88)
                    CURSOR_PILL_GAP_X = 4
                    CURSOR_PILL_GAP_Y = 4
                    lx = tail_x + CURSOR_PILL_GAP_X
                    ly = tail_y + CURSOR_PILL_GAP_Y
                    if lx + box_w > sw:
                        lx = x - box_w - CURSOR_PILL_GAP_X
                    if ly + box_h > sh:
                        ly = sh - box_h - 10
                    if ly < 0:
                        ly = 0

                    # Loading: pulse alpha so user sees Ruby is working
                    if self.is_error:
                        pill_color = (220, 50, 50, 240)
                    elif self.is_loading:
                        self._loading_phase += 0.08
                        alpha = int(200 + 50 * math.sin(self._loading_phase))
                        r, g, b = self.BRAND_COLOR
                        pill_color = (r, g, b, alpha)
                    else:
                        pill_color = self.BRAND_COLOR_ALPHA

                    pill_surf = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
                    pygame.draw.rect(
                        pill_surf,
                        pill_color,
                        pygame.Rect(0, 0, box_w, box_h),
                        border_radius=radius,
                    )
                    screen.blit(pill_surf, (lx, ly))
                    screen.blit(text_surf, (lx + pad_x, ly + pad_y))

                # Keep topmost periodically
                user32.SetWindowPos(
                    hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                )

            pygame.display.flip()
            clock.tick(30)

        pygame.quit()

    def _build_cursor_surface(self):
        """Draw the Ruby cursor with pygame primitives — no Qt dependency
        so we don't fight with app.py's QApplication. Polygon traced from
        assests/ruby-cursor.svg's 4 main control points (the SVG curves
        are subtle; a straight-line polygon reads identically at this size)."""
        s = self.CURSOR_SCALE
        # SVG viewBox: 21 x 22. Add 4px margin for the white outline.
        margin = 4
        out_w = int(21 * s) + margin * 2
        out_h = int(22 * s) + margin * 2
        surf = pygame.Surface((out_w, out_h), pygame.SRCALPHA)

        # 4 main vertices of the SVG path, scaled and offset by margin
        svg_pts = [
            (0.53, 1.38),    # top-left tip (sharp arrow point)
            (19.64, 9.24),   # right tip
            (12.12, 13.16),  # inner bend (the "shoulder" between right tip and bottom tail)
            (7.29, 20.73),   # bottom tip (the tail)
        ]
        body_pts = [
            (int(px * s + margin), int(py * s + margin))
            for (px, py) in svg_pts
        ]

        # White outline that traces the polygon EDGE-BY-EDGE so the inner
        # concave corner (the "shoulder" between the right tip and the
        # tail) follows the notch instead of cutting a straight chord.
        # _inflate_polygon was wrong for concave shapes — it pushes the
        # concave vertex outward and erases the notch.
        outline_w = max(3, int(s * 2.5))
        # First a slightly larger filled pink polygon underneath the outline
        # so anti-aliased edge pixels blend pink->white->transparent rather
        # than pink->transparent (which leaves a hard edge).
        pygame.draw.lines(surf, (255, 255, 255, 255), True, body_pts, outline_w)
        # Round the line joins by stamping a white circle at each vertex
        for vx, vy in body_pts:
            pygame.draw.circle(surf, (255, 255, 255, 255), (vx, vy), outline_w // 2)

        # Hot pink fill (#FF1E80 from the SVG)
        fill_color = (255, 30, 128)
        pygame.draw.polygon(surf, fill_color, body_pts)
        pygame.draw.aalines(surf, fill_color, True, body_pts)
        return surf

    @staticmethod
    def _inflate_polygon(pts, pad):
        """Cheap polygon inflate: push each vertex outward from the centroid."""
        if not pts:
            return pts
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        out = []
        for x, y in pts:
            dx = x - cx
            dy = y - cy
            length = max(0.01, (dx * dx + dy * dy) ** 0.5)
            nx = dx / length
            ny = dy / length
            out.append((int(x + nx * pad), int(y + ny * pad)))
        return out

    def animate_to(self, x: float, y: float, label: str = ""):
        self.target_x = x
        self.target_y = y
        self.step_text = label
        self.visible = True
        self.is_error = False
        self.is_loading = False

    def show_step(self, text: str, x: float, y: float):
        self.step_text = text
        self.target_x = x
        self.target_y = y
        self.visible = True

    def show_loading(self, text: str = "Locating the element..."):
        """Show a pulsing pink pill near the current cursor position
        while Ruby is finding the target element. Lets the user know
        Ruby is working instead of stuck."""
        self.is_loading = True
        self.is_error = False
        self.step_text = text
        self.visible = True

    def clear_loading(self):
        self.is_loading = False

    def show_error(self, message: str):
        self.is_error = True
        self.is_loading = False
        self.step_text = message
        self.visible = True
        threading.Timer(3.0, self._clear_error).start()

    def _clear_error(self):
        self.is_error = False

    def hide_cursor(self):
        self.visible = False
        self.step_text = ""
        self.is_loading = False

    def run(self):
        self.start()

    def quit(self):
        self._running = False
