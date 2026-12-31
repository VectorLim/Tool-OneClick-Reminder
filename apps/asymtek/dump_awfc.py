"""Read-only Fluidmove snapshots. Run on the tool's interactive Windows desktop."""
import ctypes as c
from ctypes import wintypes as w
from datetime import datetime
import json
from pathlib import Path
import sys
import time

USER = c.WinDLL("user32", use_last_error=True)
ENUM = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
H = w.HWND
SIZE = c.c_size_t


def bind(name, result, *args):
    fn = getattr(USER, name)
    fn.restype, fn.argtypes = result, args
    return fn


enum_windows = bind("EnumWindows", w.BOOL, ENUM, w.LPARAM)
enum_children = bind("EnumChildWindows", w.BOOL, H, ENUM, w.LPARAM)
visible = bind("IsWindowVisible", w.BOOL, H)
enabled = bind("IsWindowEnabled", w.BOOL, H)
get_parent = bind("GetParent", H, H)
get_id = bind("GetDlgCtrlID", c.c_int, H)
get_style = bind("GetWindowLongW", w.LONG, H, c.c_int)
get_rect = bind("GetWindowRect", w.BOOL, H, c.POINTER(w.RECT))
get_pid = bind("GetWindowThreadProcessId", w.DWORD, H, c.POINTER(w.DWORD))
get_class = bind("GetClassNameW", c.c_int, H, w.LPWSTR, c.c_int)
get_title = bind("GetWindowTextW", c.c_int, H, w.LPWSTR, c.c_int)
get_cursor = bind("GetCursorPos", w.BOOL, c.POINTER(w.POINT))
at_point = bind("WindowFromPoint", H, w.POINT)
read_message = bind("SendMessageTimeoutW", w.LPARAM, H, w.UINT, w.WPARAM,
                    w.LPARAM, w.UINT, w.UINT, c.POINTER(SIZE))


def windows(parent=None):
    handles = []

    @ENUM
    def collect(hwnd, unused):
        handles.append(hwnd)
        return True

    if parent is None:
        if not enum_windows(collect, 0):
            raise c.WinError(c.get_last_error())
    else:
        enum_children(parent, collect, 0)
    return handles


def pid(hwnd):
    value = w.DWORD()
    get_pid(hwnd, c.byref(value))
    return value.value


def string(fn, hwnd):
    buf = c.create_unicode_buffer(1024)
    fn(hwnd, buf, len(buf))
    return buf.value


def describe(hwnd, root, deadline):
    cls = string(get_class, hwnd)
    rect = w.RECT()
    bounds = [rect.left, rect.top, rect.right, rect.bottom] if get_rect(hwnd, c.byref(rect)) else None
    item = dict(hwnd=hwnd, parent_or_owner=get_parent(hwnd), root=root,
                control_id=None if hwnd == root else get_id(hwnd),
                class_name=cls, style=hex(get_style(hwnd, -16) & 0xffffffff),
                visible=bool(visible(hwnd)), enabled=bool(enabled(hwnd)), screen_rect=bounds)
    if hwnd == root:
        item["text"] = string(get_title, hwnd)
    elif cls.lower() in ("button", "static"):
        # Cross-process child captions require WM_GETTEXT. Never query edit fields.
        buf = c.create_unicode_buffer(1024)
        count = SIZE()
        if time.monotonic() >= deadline:
            item["text_error"] = "Caption time budget exhausted"
        elif read_message(hwnd, 0x000D, len(buf), c.addressof(buf), 0x0002, 100, c.byref(count)):
            item["text"] = buf.value
        else:
            item["text_error"] = "WM_GETTEXT unavailable or timed out"
    return item


def snapshot(target_pid=None):
    tops = [h for h in windows() if visible(h)]
    if target_pid is None:
        matches = set()
        for h in tops:
            title = string(get_title, h).lower()
            if "fluidmove" in title and ("- run window" in title or "- production window" in title):
                matches.add(pid(h))
        if len(matches) != 1 or not all(matches):
            raise RuntimeError("Show one Fluidmove Run or Production Window to start capture.")
        target_pid = matches.pop()
    roots = [h for h in tops if pid(h) == target_pid]
    if not roots:
        raise RuntimeError("No visible windows for the selected process. Restart the collector if Fluidmove restarted.")
    point = w.POINT()
    hover = at_point(point) if get_cursor(c.byref(point)) else None
    items = []
    deadline = time.monotonic() + 3
    for root in roots:
        for hwnd in [root] + windows(root):
            if pid(hwnd) == target_pid:
                items.append(describe(hwnd, root, deadline))
    if not items:
        raise RuntimeError("Window changed during capture. Try again.")
    return dict(captured_at=datetime.now().astimezone().isoformat(), pid=target_pid,
                hovered_hwnd=hover if any(i["hwnd"] == hover for i in items) else None,
                windows=items)


def save(folder, step, data):
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    payload = json.dumps(dict(data, step=step), indent=2)
    suffix = 0
    while True:
        path = folder / ("awfc_{}_{:03d}_{}.json".format(stamp, step, suffix))
        try:
            with path.open("x", encoding="utf-8") as output:
                output.write(payload)
            return path
        except FileExistsError:
            suffix += 1


def main():
    folder = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent / "AWFC_dumps"
    prompt = bind("MessageBoxW", c.c_int, H, w.LPCWSTR, w.LPCWSTR, w.UINT)
    step = 1
    target = None
    status = "Show one Fluidmove Run or Production Window first."
    while True:
        message = (
            f"{status}\n\nClick OK here to capture step {step} after 3 seconds.\n"
            "Keep the screen steady. Cancel closes the inspector.\n\n"
            "Stop at Run to End. Do not press it.\n\n"
            f"Output: {folder}"
        )
        # Native OK/Cancel prompt. Cancel is the default, including on Enter.
        result = prompt(None, message, "AWFC screen inspector", 0x40000 | 0x100 | 0x01)
        if result != 1:
            return
        time.sleep(3)
        try:
            data = snapshot(target)
            path = save(folder, step, data)
        except (OSError, RuntimeError) as exc:
            status = f"Capture failed: {exc}"
            continue
        target = data["pid"]
        status = f"Saved {len(data['windows'])} windows and controls\n{path.name}"
        step += 1


if __name__ == "__main__":
    main()
