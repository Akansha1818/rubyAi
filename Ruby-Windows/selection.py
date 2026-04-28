
import base64
import json
import os
import sys
import threading
import time
from typing import Any

def _scratchpad_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get(
            "XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")
        )
    return os.path.join(base, "Ruby", "scratchpad.json")

_scratch_lock = threading.Lock()

def _scratch_load() -> dict:
    path = _scratchpad_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {}

def _scratch_save(data: dict) -> None:
    path = _scratchpad_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except OSError as e:
        print(f"[selection] scratchpad save failed: {e}", flush=True)

def scratchpad_save(name: str, payload: dict) -> bool:
    if not name:
        return False
    with _scratch_lock:
        data = _scratch_load()
        data[name.strip().lower()] = {
            "saved_at": time.time(),
            **payload,
        }
        _scratch_save(data)
    return True

def scratchpad_get(name: str) -> dict | None:
    with _scratch_lock:
        data = _scratch_load()
        return data.get((name or "").strip().lower())

def scratchpad_list() -> list[str]:
    with _scratch_lock:
        data = _scratch_load()
        return sorted(data.keys())

_backend = None
_voice_output = None

def init(backend, voice_output):
    global _backend, _voice_output
    _backend = backend
    _voice_output = voice_output

def _say(text: str, allow_sapi: bool = True) -> None:
    try:
        if _voice_output is not None:
            _voice_output.speak(text, allow_sapi=allow_sapi)
    except Exception:
        pass

def handle_selection_command(target: str, app_name: str = ""):
    parts = (target or "").split("|", 1)
    action = (parts[0] or "describe").strip().lower()
    arg = (parts[1].strip() if len(parts) > 1 else "")

    ack = {
        "describe":   "Let me see what you selected.",
        "explain":    "Let me explain your selection.",
        "summarize":  "Summarizing your selection.",
        "translate":  f"Translating your selection to {arg}." if arg else "Translating.",
        "rewrite":    "Rewriting your selection.",
        "save":       f"Saving your selection as '{arg}'." if arg else "Saving your selection.",
        "custom":     "Working on your selection.",
    }.get(action, "Working on your selection.")
    _say(ack)

    threading.Thread(
        target=_run_handler, args=(action, arg, app_name), daemon=True,
    ).start()

def _run_handler(action: str, arg: str, app_name: str):
    from clipboard import (
        capture_selection, capture_selection_fallback_screenshot,
        set_clipboard_text,
    )

    snapshot = capture_selection(foreground_app=app_name)
    kind = snapshot.get("kind", "none")

    fallback_used = False
    if kind == "none":
        png_b64 = capture_selection_fallback_screenshot(radius_px=420)
        if png_b64:
            kind = "image"
            snapshot["image_base64"] = png_b64
            snapshot["image_bytes"] = len(base64.b64decode(png_b64))
            fallback_used = True
        else:
            _say(
                "I couldn't read your selection. Make sure something is "
                "actually selected, then try again."
            )
            return

    if action == "save":
        name = arg.strip()
        if not name:
            _say("Give me a name to save this under.")
            return
        payload = {"kind": kind}
        if kind == "text":
            payload["text"] = snapshot.get("text", "")
        elif kind == "files":
            payload["files"] = snapshot.get("files", [])
        elif kind == "image":
            payload["image_base64"] = snapshot.get("image_base64", "")
            payload["fallback_screenshot"] = fallback_used
        ok = scratchpad_save(name, payload)
        if ok:
            _say(f"Saved as '{name}'. Say 'Ruby, load {name}' to bring it back.")
            _emit_result_popup(
                "Selection saved",
                name,
                _preview_for(snapshot, fallback_used),
            )
        else:
            _say("I couldn't save that.")
        return

    label_map = {
        "describe":  "What you selected",
        "explain":   "Explanation",
        "summarize": "Summary",
        "translate": "Translation",
        "rewrite":   "Rewrite",
        "custom":    "Selection result",
    }
    ui_label = label_map.get(action, "Selection")

    if kind == "text":
        text = snapshot.get("text", "")
        if action == "describe":
            preview = text if len(text) <= 500 else (text[:490].rsplit(" ", 1)[0] + "…")
            reply = f"You selected {len(text)} characters:\n\n{preview}"
            spoken_preview = text if len(text) <= 240 else (text[:230] + "…")
            _say(f"You selected: {spoken_preview}", allow_sapi=False)
            _emit_result_popup(ui_label, arg, reply)
            return
        resp = _call_clipboard_action(text, action, arg)
        _deliver_reply(ui_label, arg, resp)
        return

    if kind == "files":
        files = snapshot.get("files", [])
        filelist = "\n".join(f"• {f}" for f in files)
        count = len(files)
        if action == "describe":
            spoken = (
                f"You selected {count} file{'' if count == 1 else 's'}. "
                + ", ".join(os.path.basename(f) for f in files[:3])
            )
            _say(spoken)
            _emit_result_popup(
                ui_label, arg,
                f"{count} file{'' if count == 1 else 's'} selected:\n\n{filelist}",
            )
            return
        _say("I can only describe file selections, not operate on them. Here's the list.")
        _emit_result_popup(
            ui_label, arg,
            f"{count} file{'' if count == 1 else 's'}:\n\n{filelist}",
        )
        return

    if kind == "image":
        b64 = snapshot.get("image_base64", "")
        if not b64:
            _say("I got an image, but couldn't read it.")
            return

        backend_intent = action if action in (
            "describe", "explain", "summarize", "translate", "rewrite", "custom",
        ) else "describe"

        try:
            resp = _backend.describe_image(
                image_base64=b64,
                intent=backend_intent,
                intent_arg=arg,
                app_name=app_name,
            )
        except Exception as e:
            print(f"[selection] describe_image failed: {e}", flush=True)
            _say("I couldn't reach the server.")
            return

        _deliver_reply(ui_label, arg, resp)
        return

def _call_clipboard_action(text: str, action: str, arg: str) -> dict:
    kwargs = {}
    if action == "translate":
        kwargs["language"] = arg or "English"
    elif action == "rewrite":
        kwargs["style"] = arg or "clearer and more concise"
    elif action == "custom":
        kwargs["instruction"] = arg
    try:
        return _backend.clipboard_action(text, action, **kwargs) or {}
    except Exception as e:
        print(f"[selection] clipboard_action failed: {e}", flush=True)
        return {"error": str(e)}

def _deliver_reply(ui_label: str, arg: str, resp: dict) -> None:
    from clipboard import set_clipboard_text

    if not isinstance(resp, dict) or resp.get("error"):
        err = (resp or {}).get("error", "Unknown error")
        _say(f"That didn't work. {str(err)[:120]}")
        return

    reply = (resp.get("reply") or "").strip()
    spoken = (resp.get("spoken") or "").strip()
    if not reply:
        _say("I couldn't produce a result for that.")
        return

    set_clipboard_text(reply)
    _emit_result_popup(ui_label, arg, reply)

    if spoken:
        _say(spoken, allow_sapi=False)
    _say("I've copied the full result to your clipboard.")

def _emit_result_popup(label: str, arg: str, body: str) -> None:
    try:
        from gui.signals import get_bus
        get_bus().clipboard_result.emit(label, arg or "", body or "")
    except Exception as e:
        print(f"[selection] could not emit result popup: {e}", flush=True)

def _preview_for(snapshot: dict, fallback_used: bool) -> str:
    kind = snapshot.get("kind")
    if kind == "text":
        t = snapshot.get("text", "")
        return t if len(t) <= 1000 else (t[:990].rsplit(" ", 1)[0] + "…")
    if kind == "files":
        return "\n".join(f"• {f}" for f in snapshot.get("files", []))
    if kind == "image":
        bytes_ = snapshot.get("image_bytes", 0)
        note = " (screenshot fallback)" if fallback_used else ""
        return f"Image saved — {bytes_ // 1024} KB{note}"
    return "(nothing captured)"
