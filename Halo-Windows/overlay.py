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


class HaloOverlay:
    """Pygame-based transparent overlay with animated guide cursor."""

    TRANSPARENT_COLOR = (255, 0, 128)  # Magenta — unlikely to appear in cursor
    BRAND_COLOR = (245, 106, 60)  # #F56A3C
    BRAND_COLOR_ALPHA = (245, 106, 60, 230)  # ~90% opacity for pill
    CURSOR_SCALE = 2.2  # SVG is 23x24 — scale up for visibility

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
        pygame.display.set_caption("Halo")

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

        # "SF Pro Rounded" falls back on Windows — try a few rounded options
        font = None
        for fname in ("SF Pro Rounded", "SF Pro Display", "Segoe UI Variable", "Segoe UI"):
            try:
                font = pygame.font.SysFont(fname, 18, bold=False)
                if font:
                    break
            except Exception:
                continue
        if font is None:
            font = pygame.font.SysFont("Segoe UI", 18)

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

                # Pill-shaped text box next to cursor
                if self.step_text:
                    text = self.step_text
                    text_surf = font.render(text, True, (255, 255, 255))
                    tw, th = text_surf.get_size()

                    pad_x = 22
                    pad_y = 12
                    box_w = tw + pad_x * 2
                    box_h = th + pad_y * 2
                    radius = int(box_h / 2)  # fully rounded pill

                    # Position — offset from cursor tip
                    lx = x + cw - 6
                    ly = y + int(ch * 0.25)
                    if lx + box_w > sw:
                        lx = x - box_w - 6
                    if ly + box_h > sh:
                        ly = sh - box_h - 10

                    # Draw pill with alpha onto a sub-surface.
                    # Loading: pulse alpha between 140 and 230 for a "thinking"
                    # effect so user knows Halo is working, not stuck.
                    pill = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
                    if self.is_error:
                        pill_color = (220, 50, 50, 230)
                    elif self.is_loading:
                        self._loading_phase += 0.08
                        alpha = int(170 + 60 * math.sin(self._loading_phase))
                        r, g, b = self.BRAND_COLOR
                        pill_color = (r, g, b, alpha)
                    else:
                        pill_color = self.BRAND_COLOR_ALPHA
                    pygame.draw.rect(
                        pill,
                        pill_color,
                        pygame.Rect(0, 0, box_w, box_h),
                        border_radius=radius,
                    )
                    screen.blit(pill, (lx, ly))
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
        """Rasterize the Halo arrow cursor (from the provided SVG).

        The SVG viewBox is 23x24 with the arrow tip near (0, 2) and the
        body sweeping to the lower-right. We approximate it as a filled
        rounded polygon scaled by CURSOR_SCALE."""
        s = self.CURSOR_SCALE
        w = int(24 * s) + 8
        h = int(26 * s) + 8
        surf = pygame.Surface((w, h), pygame.SRCALPHA)

        # SVG anchor points (sampled from the path)
        # Tip of arrow is near (0.03, 2.77). Shift so tip sits at (2, 2) on surface.
        ox, oy = 2.0, 2.0
        pts_svg = [
            (0.03, 2.77),    # tip (upper-left)
            (3.09, 21.69),   # tail bottom
            (7.47, 22.57),   # inner curve toward right
            (11.92, 15.41),  # right notch
            (13.42, 14.34),  # right shoulder
            (21.12, 12.60),  # far right tip
            (21.54, 8.09),   # top-right
            (3.33, 0.20),    # top near tip
        ]
        pts = [(int(px * s + ox), int(py * s + oy)) for (px, py) in pts_svg]

        # Soft glow — draw slightly larger translucent polygon underneath
        glow_surf = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.polygon(glow_surf, (245, 106, 60, 70), pts)
        # Cheap glow: blit a few offset copies
        for dx, dy in ((-2, -2), (2, -2), (-2, 2), (2, 2), (0, 3)):
            surf.blit(glow_surf, (dx, dy))

        # Main filled arrow
        pygame.draw.polygon(surf, self.BRAND_COLOR, pts)
        # Antialiased outline for smoother edges
        pygame.draw.aalines(surf, self.BRAND_COLOR, True, pts)
        return surf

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
        """Show a pulsing orange pill near the current cursor position
        while Halo is finding the target element. Lets the user know
        Halo is working instead of stuck."""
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
