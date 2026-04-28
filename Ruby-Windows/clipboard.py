
import base64
import ctypes
import io
import sys
import time

def get_clipboard_text() -> str:
    if sys.platform == "win32":
        return _get_clipboard_text_win32()
    if sys.platform == "darwin":
        try:
            import subprocess
            out = subprocess.run(
                ["pbpaste"], capture_output=True, text=True, timeout=2.0
            )
            return (out.stdout or "").strip()
        except Exception as e:
            print(f"[clipboard] pbpaste failed: {e}", flush=True)
            return ""
    try:
        import subprocess
        out = subprocess.run(
            ["xclip", "-selection", "clipboard", "-o"],
            capture_output=True, text=True, timeout=2.0,
        )
        return (out.stdout or "").strip()
    except Exception:
        pass
    return ""

def set_clipboard_text(text: str) -> bool:
    if sys.platform == "win32":
        return _set_clipboard_text_win32(text)
    if sys.platform == "darwin":
        try:
            import subprocess
            p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
            p.communicate(text.encode("utf-8"), timeout=2.0)
            return p.returncode == 0
        except Exception as e:
            print(f"[clipboard] pbcopy failed: {e}", flush=True)
            return False
    try:
        import subprocess
        p = subprocess.Popen(
            ["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE,
        )
        p.communicate(text.encode("utf-8"), timeout=2.0)
        return p.returncode == 0
    except Exception:
        return False

def _get_clipboard_text_win32() -> str:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
        kernel32.GlobalSize.restype = ctypes.c_size_t

        CF_UNICODETEXT = 13
        opened = 0
        for _ in range(10):
            if user32.OpenClipboard(None):
                opened = 1
                break
            time.sleep(0.05)
        if not opened:
            return ""
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                size = kernel32.GlobalSize(handle)
                if size == 0:
                    return ""
                buf = ctypes.create_unicode_buffer(size // 2 + 1)
                ctypes.memmove(buf, ptr, min(size, (size // 2) * 2))
                text = buf.value or ""
            finally:
                kernel32.GlobalUnlock(handle)
            return text.strip()
        finally:
            user32.CloseClipboard()
    except Exception as e:
        print(f"[clipboard] read failed: {e}", flush=True)
        return ""

def _set_clipboard_text_win32(text: str) -> bool:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int

        data = (text or "").encode("utf-16-le") + b"\x00\x00"
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return False
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(handle)

        opened = 0
        for _ in range(10):
            if user32.OpenClipboard(None):
                opened = 1
                break
            time.sleep(0.05)
        if not opened:
            return False
        try:
            user32.EmptyClipboard()
            user32.SetClipboardData(CF_UNICODETEXT, handle)
        finally:
            user32.CloseClipboard()
        return True
    except Exception as e:
        print(f"[clipboard] write failed: {e}", flush=True)
        return False

CF_TEXT = 1
CF_BITMAP = 2
CF_METAFILEPICT = 3
CF_SYLK = 4
CF_DIF = 5
CF_TIFF = 6
CF_OEMTEXT = 7
CF_DIB = 8
CF_PALETTE = 9
CF_PENDATA = 10
CF_RIFF = 11
CF_WAVE = 12
CF_UNICODETEXT = 13
CF_ENHMETAFILE = 14
CF_HDROP = 15
CF_LOCALE = 16
CF_DIBV5 = 17

def send_ctrl_c() -> None:
    if sys.platform == "win32":
        _send_ctrl_c_win32()
    elif sys.platform == "darwin":
        try:
            import subprocess
            subprocess.run(
                ["osascript", "-e", 'tell application "System Events" to keystroke "c" using command down'],
                timeout=2.0, capture_output=True,
            )
        except Exception as e:
            print(f"[clipboard] mac cmd+c failed: {e}", flush=True)

def _send_ctrl_c_win32() -> None:
    user32 = ctypes.windll.user32
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    VK_CONTROL = 0x11
    VK_C = 0x43

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.c_void_p),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]

    class _INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", ctypes.c_ulong), ("u", _INPUT_UNION)]

    events = (_INPUT * 4)()
    events[0].type = INPUT_KEYBOARD
    events[0].ki = _KEYBDINPUT(VK_CONTROL, 0, 0, 0, None)
    events[1].type = INPUT_KEYBOARD
    events[1].ki = _KEYBDINPUT(VK_C, 0, 0, 0, None)
    events[2].type = INPUT_KEYBOARD
    events[2].ki = _KEYBDINPUT(VK_C, 0, KEYEVENTF_KEYUP, 0, None)
    events[3].type = INPUT_KEYBOARD
    events[3].ki = _KEYBDINPUT(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0, None)
    user32.SendInput(4, ctypes.byref(events), ctypes.sizeof(_INPUT))

def _clipboard_sequence_number() -> int:
    if sys.platform != "win32":
        return 0
    try:
        user32 = ctypes.windll.user32
        user32.GetClipboardSequenceNumber.restype = ctypes.c_uint
        return int(user32.GetClipboardSequenceNumber())
    except Exception:
        return 0

def _get_clipboard_files_win32() -> list[str]:
    try:
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p

        shell32.DragQueryFileW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint,
        ]
        shell32.DragQueryFileW.restype = ctypes.c_uint

        opened = 0
        for _ in range(10):
            if user32.OpenClipboard(None):
                opened = 1
                break
            time.sleep(0.05)
        if not opened:
            return []
        try:
            hdrop = user32.GetClipboardData(CF_HDROP)
            if not hdrop:
                return []
            count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
            paths = []
            for i in range(count):
                length = shell32.DragQueryFileW(hdrop, i, None, 0)
                if length == 0:
                    continue
                buf = ctypes.create_unicode_buffer(length + 1)
                shell32.DragQueryFileW(hdrop, i, buf, length + 1)
                paths.append(buf.value)
            return paths
        finally:
            user32.CloseClipboard()
    except Exception as e:
        print(f"[clipboard] files read failed: {e}", flush=True)
        return []

def _get_clipboard_image_win32() -> bytes:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
        user32.IsClipboardFormatAvailable.restype = ctypes.c_int
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
        kernel32.GlobalSize.restype = ctypes.c_size_t

        opened = 0
        for _ in range(10):
            if user32.OpenClipboard(None):
                opened = 1
                break
            time.sleep(0.05)
        if not opened:
            return b""
        try:
            if not user32.IsClipboardFormatAvailable(CF_DIB):
                return b""
            handle = user32.GetClipboardData(CF_DIB)
            if not handle:
                return b""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return b""
            try:
                size = kernel32.GlobalSize(handle)
                dib = ctypes.string_at(ptr, size)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

        try:
            from PIL import Image
        except ImportError:
            print("[clipboard] Pillow not available for DIB→PNG", flush=True)
            return b""

        header_size = int.from_bytes(dib[0:4], "little")
        bit_count = int.from_bytes(dib[14:16], "little") if len(dib) >= 16 else 0
        colors_used = int.from_bytes(dib[32:36], "little") if len(dib) >= 36 else 0

        if bit_count <= 8:
            palette = (colors_used or (1 << bit_count)) * 4
        else:
            palette = 0
        offset = 14 + header_size + palette

        bmp_size = 14 + len(dib)
        bmp_header = b"BM" + bmp_size.to_bytes(4, "little") + b"\x00\x00\x00\x00" + offset.to_bytes(4, "little")
        bmp = bmp_header + dib

        img = Image.open(io.BytesIO(bmp))
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()
    except Exception as e:
        print(f"[clipboard] image read failed: {e}", flush=True)
        return b""

def capture_selection(foreground_app: str = "") -> dict:
    original_text = ""
    if sys.platform == "win32":
        original_text = get_clipboard_text()
    prev_seq = _clipboard_sequence_number()

    send_ctrl_c()
    time.sleep(0.22)

    new_seq = _clipboard_sequence_number()
    clipboard_changed = new_seq != prev_seq

    result: dict = {
        "kind": "none",
        "text": "",
        "files": [],
        "image_base64": "",
        "image_bytes": 0,
        "clipboard_changed": clipboard_changed,
    }

    if not clipboard_changed:
        return result

    text = get_clipboard_text()
    if text and text != original_text:
        result["kind"] = "text"
        result["text"] = text
        if original_text:
            set_clipboard_text(original_text)
        return result

    if sys.platform == "win32":
        files = _get_clipboard_files_win32()
        if files:
            result["kind"] = "files"
            result["files"] = files
            if original_text:
                set_clipboard_text(original_text)
            return result

        png = _get_clipboard_image_win32()
        if png:
            result["kind"] = "image"
            result["image_base64"] = base64.b64encode(png).decode("ascii")
            result["image_bytes"] = len(png)
            if original_text:
                set_clipboard_text(original_text)
            return result

    if original_text:
        set_clipboard_text(original_text)
    return result

def capture_selection_fallback_screenshot(radius_px: int = 420) -> str:
    try:
        from PIL import ImageGrab
    except ImportError:
        print("[clipboard] Pillow missing — no screenshot fallback", flush=True)
        return ""
    try:
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            user32.GetCursorPos.restype = ctypes.c_int

            class _POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            pt = _POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            cx, cy = pt.x, pt.y
        else:
            cx, cy = 0, 0
            radius_px = 0

        if radius_px > 0:
            sw = ctypes.windll.user32.GetSystemMetrics(0) if sys.platform == "win32" else 1920
            sh = ctypes.windll.user32.GetSystemMetrics(1) if sys.platform == "win32" else 1080
            left = max(0, cx - radius_px)
            top = max(0, cy - radius_px)
            right = min(sw, cx + radius_px)
            bottom = min(sh, cy + radius_px)
            img = ImageGrab.grab(bbox=(left, top, right, bottom))
        else:
            img = ImageGrab.grab()

        out = io.BytesIO()
        img.save(out, format="PNG")
        return base64.b64encode(out.getvalue()).decode("ascii")
    except Exception as e:
        print(f"[clipboard] screenshot fallback failed: {e}", flush=True)
        return ""
