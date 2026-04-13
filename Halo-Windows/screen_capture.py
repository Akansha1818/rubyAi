"""Screenshot helper for vision fallback."""

import base64
import io


def grab_screen_b64(max_width: int = 1600) -> str | None:
    """Capture the full screen as a base64 PNG string.

    Downscales to `max_width` to keep vision API payloads small.
    Returns None if capture fails.
    """
    try:
        from PIL import ImageGrab  # Pillow ships with pygame/mss deps
    except ImportError:
        print("[screen] Pillow not available — can't grab screen", flush=True)
        return None

    try:
        img = ImageGrab.grab(all_screens=False)
    except Exception as e:
        print(f"[screen] Grab failed: {e}", flush=True)
        return None

    try:
        w, h = img.size
        if w > max_width:
            scale = max_width / w
            img = img.resize((int(w * scale), int(h * scale)))

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as e:
        print(f"[screen] Encode failed: {e}", flush=True)
        return None
