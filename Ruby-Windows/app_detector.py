
import sys
import subprocess

def get_active_window() -> dict:
    try:
        if sys.platform == "win32":
            return _get_active_window_windows()
        elif sys.platform == "darwin":
            return _get_active_window_macos()
        else:
            return _get_active_window_linux()
    except Exception as e:
        print(f"[app_detector] Error: {e}")
        return {"app_name": "Unknown", "window_title": "Unknown"}

def _get_active_window_windows() -> dict:
    try:
        import pygetwindow as gw

        win = gw.getActiveWindow()
        if win:
            title = win.title or "Unknown"
            parts = title.rsplit(" - ", 1)
            app_name = parts[-1] if len(parts) > 1 else title
            return {"app_name": app_name, "window_title": title}
    except Exception:
        pass
    return {"app_name": "Unknown", "window_title": "Unknown"}

def _get_active_window_macos() -> dict:
    try:
        result = subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to get {name, title} of first process whose frontmost is true',
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            parts = result.stdout.strip().split(", ")
            app_name = parts[0] if parts else "Unknown"
            window_title = parts[1] if len(parts) > 1 else app_name
            return {"app_name": app_name, "window_title": window_title}
    except Exception:
        pass
    return {"app_name": "Unknown", "window_title": "Unknown"}

def _get_active_window_linux() -> dict:
    try:
        result = subprocess.run(
            ["xdotool", "getactivewindow", "getwindowname"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            title = result.stdout.strip()
            parts = title.rsplit(" - ", 1)
            app_name = parts[-1] if len(parts) > 1 else title
            return {"app_name": app_name, "window_title": title}
    except FileNotFoundError:
        pass

    try:
        result = subprocess.run(
            ["qdbus", "org.kde.KWin", "/KWin", "activeWindow"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            title = result.stdout.strip()
            return {"app_name": title, "window_title": title}
    except FileNotFoundError:
        pass

    try:
        result = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.gnome.Shell",
                "--object-path",
                "/org/gnome/Shell",
                "--method",
                "org.gnome.Shell.Eval",
                "global.display.focus_window ? global.display.focus_window.get_title() : 'Unknown'",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            title = result.stdout.strip().strip("()'\"[], ")
            return {"app_name": title, "window_title": title}
    except FileNotFoundError:
        pass

    return {"app_name": "Unknown", "window_title": "Unknown"}
