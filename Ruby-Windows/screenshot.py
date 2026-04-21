"""Screenshot capture using mss, resized to max 1280px wide."""

import base64
import io

import mss
from PIL import Image

# Store the scale factor so coordinates can be converted back
_scale_x = 1.0
_scale_y = 1.0


def capture_screenshot() -> str:
    """Capture the primary monitor, resize, return as base64 JPEG."""
    global _scale_x, _scale_y

    with mss.mss() as sct:
        monitor = sct.monitors[1]
        img = sct.grab(monitor)
        pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")

        orig_w, orig_h = pil_img.size
        max_width = 1280

        if orig_w > max_width:
            ratio = max_width / orig_w
            new_h = int(orig_h * ratio)
            pil_img = pil_img.resize((max_width, new_h), Image.LANCZOS)
            _scale_x = orig_w / max_width
            _scale_y = orig_h / new_h
        else:
            _scale_x = 1.0
            _scale_y = 1.0

        buffer = io.BytesIO()
        pil_img.save(buffer, format="JPEG", quality=80)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")


def scale_coords(x: int, y: int) -> tuple[int, int]:
    """Convert coordinates from screenshot space to actual screen space."""
    return int(x * _scale_x), int(y * _scale_y)
