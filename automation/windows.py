"""Guarded Win32 navigation using only ctypes (user32.dll)."""
import ctypes
from ctypes import wintypes
import time

from automation import NavigationBlocked
from automation.accessibility import list_labels
from automation.visual import WM_GETFONT, find_visible_item
from reminder.workflow import ActionWarning

BM_GETCHECK = 0x00F0
SMTO_ABORTIFHUNG = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
SW_RESTORE = 9
LB_SETCURSEL = 0x0186
LB_GETTEXT = 0x0189
LB_GETTEXTLEN = 0x018A
LB_GETCOUNT = 0x018B
LB_GETTOPINDEX = 0x018E
LB_GETITEMRECT = 0x0198
LB_FINDSTRINGEXACT = 0x01A2
LB_ERR = -1
GWL_STYLE = -16
LBS_OWNERDRAWFIXED = 0x0010
LBS_OWNERDRAWVARIABLE = 0x0020
LBS_HASSTRINGS = 0x0040

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
ULONG_PTR = ctypes.c_size_t

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = wintypes.LONG
_user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
_user32.EnumChildWindows.restype = wintypes.BOOL
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL
_user32.IsWindowEnabled.argtypes = [wintypes.HWND]
_user32.IsWindowEnabled.restype = wintypes.BOOL
_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.restype = ctypes.c_int
_user32.GetDlgCtrlID.argtypes = [wintypes.HWND]
_user32.GetDlgCtrlID.restype = ctypes.c_int
_user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.IsIconic.restype = wintypes.BOOL
_user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.ShowWindowAsync.restype = wintypes.BOOL
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = wintypes.BOOL
_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.GetCursorPos.restype = wintypes.BOOL
_user32.WindowFromPoint.argtypes = [wintypes.POINT]
_user32.WindowFromPoint.restype = wintypes.HWND
_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.ClientToScreen.restype = wintypes.BOOL
_user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ULONG_PTR]
_user32.mouse_event.restype = None
_user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ULONG_PTR),
]
_user32.SendMessageTimeoutW.restype = wintypes.LPARAM


class _Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y


class _Rect:
    def __init__(self, left, top, right, bottom):
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom

    def width(self):
        return self.right - self.left

    def height(self):
        return self.bottom - self.top

    def mid_point(self):
        return _Point((self.left + self.right) // 2, (self.top + self.bottom) // 2)


class _Window:
    def __init__(self, hwnd):
        self.hwnd = int(hwnd)

    def __eq__(self, other):
        return isinstance(other, _Window) and self.hwnd == other.hwnd

    def __hash__(self):
        return hash(self.hwnd)

    def is_visible(self):
        return bool(_user32.IsWindowVisible(self.hwnd))

    def is_enabled(self):
        return bool(_user32.IsWindowEnabled(self.hwnd))

    def window_text(self):
        length = _user32.GetWindowTextLengthW(self.hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(self.hwnd, buf, length + 1)
        return buf.value

    def class_name(self):
        buf = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(self.hwnd, buf, 256)
        return buf.value

    def control_id(self):
        return int(_user32.GetDlgCtrlID(self.hwnd))

    def owner(self):
        return _user32.GetWindow(self.hwnd, 4)  # GW_OWNER

    def process_id(self):
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(self.hwnd, ctypes.byref(pid))
        return int(pid.value)

    def set_focus(self, guard):
        guard()
        deadline = time.monotonic() + 2
        if _user32.IsIconic(self.hwnd):
            if not _user32.ShowWindowAsync(self.hwnd, SW_RESTORE):
                raise NavigationBlocked("Cannot restore the minimized window. Restore it and click Confirm.")
            while _user32.IsIconic(self.hwnd):
                if time.monotonic() >= deadline:
                    raise NavigationBlocked("Window is still minimized. Restore it and click Confirm.")
                time.sleep(.05)
                guard()
        if not self.has_focus():
            _user32.SetForegroundWindow(self.hwnd)
            while not self.has_focus():
                if time.monotonic() >= deadline:
                    raise NavigationBlocked("Cannot bring the window forward. Uncover it and click Confirm.")
                time.sleep(.05)
                guard()

    def has_focus(self):
        return int(_user32.GetForegroundWindow() or 0) == self.hwnd and not _user32.IsIconic(self.hwnd)

    def rectangle(self):
        rect = wintypes.RECT()
        if not _user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect failed")
        return _Rect(rect.left, rect.top, rect.right, rect.bottom)

    def client_to_screen(self, point):
        pt = wintypes.POINT(int(point[0]), int(point[1]))
        if not _user32.ClientToScreen(self.hwnd, ctypes.byref(pt)):
            raise RuntimeError("ClientToScreen failed")
        return (pt.x, pt.y)

    def descendants(self, class_name=None):
        found = []

        def _enum(ch, _):
            win = _Window(ch)
            if class_name is None or win.class_name() == class_name:
                found.append(win)
            return True

        _user32.EnumChildWindows(self.hwnd, WNDENUMPROC(_enum), 0)
        return found

    def send_message_timeout(self, message, wparam=0, lparam=0, timeout=0.2, timeoutflags=SMTO_ABORTIFHUNG):
        result = ULONG_PTR(0)
        ok = _user32.SendMessageTimeoutW(
            self.hwnd, message, wparam, lparam, timeoutflags, int(timeout * 1000), ctypes.byref(result)
        )
        if not ok:
            raise RuntimeError(f"SendMessageTimeoutW failed for message {message}")
        if message == WM_GETFONT:
            return result.value
        # ListBox messages report LB_ERR as a signed 32-bit -1.
        return ctypes.c_int(result.value).value

    def custom_rows(self):
        style = _user32.GetWindowLongW(self.hwnd, GWL_STYLE)
        if not style:
            raise ActionWarning("Cannot verify the list control. Check the screen and click Confirm.")
        return bool(style & (LBS_OWNERDRAWFIXED | LBS_OWNERDRAWVARIABLE) and not style & LBS_HASSTRINGS)

    def find_item(self, item):
        if self.custom_rows():
            count = self.send_message_timeout(LB_GETCOUNT)
            first = self.send_message_timeout(LB_GETTOPINDEX)
            if not 0 <= first < count:
                raise ActionWarning("Cannot read the visible list rows. Check the list and click Confirm.")
            labels = list_labels(self.hwnd, count)
            if labels is None:
                return find_visible_item(self, item, count, first)
            index = self._match_label(item, [text for text, _ in labels])
            # Accessibility child IDs need not follow the native ListBox order.
            x, y, width, height = labels[index][1]
            center = self.item_rect(index).mid_point()
            px, py = self.client_to_screen((center.x, center.y))
            if index < first or not (x <= px < x + width and y <= py < y + height):
                raise ActionWarning(f"Cannot verify the location of {item}. Check the list and click Confirm.")
            return index

        # Ask the control to search its own strings before copying rows across processes.
        query = ctypes.create_unicode_buffer(item)
        index = self.send_message_timeout(LB_FINDSTRINGEXACT, -1, ctypes.addressof(query))
        if index >= 0:
            return index

        return self._match_label(item, self.item_texts())

    @staticmethod
    def _match_label(item, texts):
        rows = [" ".join(text.casefold().split()) for text in texts]
        wanted = " ".join(item.casefold().split())
        matches = [i for i, row in enumerate(rows) if row == wanted]
        if len(matches) != 1:
            readable = sum(bool(row) for row in rows)
            raise ActionWarning(f"Cannot identify {item}. Read {readable} of {len(rows)} list labels; "
                                f"{len(matches)} matches.")
        return matches[0]

    def item_texts(self):
        count = self.send_message_timeout(LB_GETCOUNT)
        if count == LB_ERR:
            raise ActionWarning("Cannot read the list size.")
        texts = []
        for idx in range(count):
            length = self.send_message_timeout(LB_GETTEXTLEN, idx)
            if length <= 0:
                texts.append("")
                continue
            buf = ctypes.create_unicode_buffer(length + 1)
            self.send_message_timeout(LB_GETTEXT, idx, ctypes.addressof(buf))
            texts.append(buf.value)
        return texts

    def select(self, index):
        if self.send_message_timeout(LB_SETCURSEL, index) != index:
            raise ActionWarning("Cannot select the requested list item.")

    def item_rect(self, index):
        rect = wintypes.RECT()
        res = self.send_message_timeout(LB_GETITEMRECT, index, ctypes.addressof(rect))
        if res == LB_ERR:
            raise RuntimeError("LB_GETITEMRECT failed")
        return _Rect(rect.left, rect.top, rect.right, rect.bottom)


class _Desktop:
    def windows(self, visible_only=True):
        found = []

        def _enum(hwnd, _):
            if not visible_only or _user32.IsWindowVisible(hwnd):
                found.append(_Window(hwnd))
            return True

        _user32.EnumWindows(WNDENUMPROC(_enum), 0)
        return found

    def from_point(self, x, y):
        hwnd = _user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        return _Window(hwnd) if hwnd else None


def _set_cursor_pos(point):
    if not _user32.SetCursorPos(int(point[0]), int(point[1])):
        raise OSError(ctypes.get_last_error(), "SetCursorPos failed")


def _get_cursor_pos():
    pt = wintypes.POINT()
    if not _user32.GetCursorPos(ctypes.byref(pt)):
        raise OSError(ctypes.get_last_error(), "GetCursorPos failed")
    return (pt.x, pt.y)


def _mouse_event(flags):
    _user32.mouse_event(flags, 0, 0, 0, 0)


class Navigation:
    application: str
    pages: dict
    dialog_parents = {}
    modal_warning: str
    allowed_buttons: set

    def __init__(self, settings):
        self.settings = settings
        self.ids = settings.controlIds
        self.desktop = _Desktop()

    def frame(self, pid=None, check_dialog=True, *, dialog=None):
        frames, dialogs = [], []
        for window in self.desktop.windows(visible_only=True):
            name = window.window_text().upper()
            if window.class_name() == "#32770":
                dialogs.append((window, window.process_id(), name))
            elif self.application.upper() in name:
                for page, marker in self.pages.items():
                    if marker.upper() in name:
                        frames.append((window, page, window.process_id()))
        blocking = [(window, owner, title) for window, owner, title in dialogs
                    if self.application.upper() in title or any(p == owner for _, _, p in frames)]
        if check_dialog and blocking and not dialog:
            raise NavigationBlocked(self.modal_warning)
        if len(frames) != 1 or not frames[0][2] or (pid and frames[0][2] != pid):
            return None
        if dialog:
            parent, page, _ = frames[0]
            if len(blocking) != 1 or page != self.dialog_parents.get(dialog) or parent.is_enabled():
                return None
            window, process, title = blocking[0]
            if (process != pid or title != dialog.upper() or window.owner() != parent.hwnd
                    or not window.is_enabled()):
                return None
            return window, dialog, pid
        if check_dialog and not frames[0][0].is_enabled():
            raise NavigationBlocked(self.modal_warning)
        return frames[0]

    def control(self, frame, role, expected="Button"):
        parent, _, pid = frame
        found = [child for child in parent.descendants(class_name=expected)
                 if child.control_id() == self.ids[role] and child.process_id() == pid and child.is_visible()]
        return found[0] if len(found) == 1 else None

    def dialogs(self, pid=None):
        found = []
        try:
            for window in self.desktop.windows(visible_only=True):
                if window.class_name() == "#32770":
                    owner = window.process_id()
                    title = window.window_text().upper()
                    if (pid and owner == pid) or self.application.upper() in title:
                        found.append(title)
        except (RuntimeError, OSError) as exc:
            raise ActionWarning(f"Cannot inspect {self.application} dialogs.") from exc
        return found

    def _refresh(self, frame):
        _, page, pid = frame
        return self.frame(pid, dialog=page) if page in self.dialog_parents else self.frame(pid)

    def _activate(self, frame, guard):
        window = frame[0]
        window.set_focus(guard)
        if self._refresh(frame) != frame or not window.has_focus():
            raise NavigationBlocked(f"{self.application} changed. Check the screen and click Confirm.")

    def click(self, frame, role, guard):
        _, page, _ = frame
        if (page, role) not in self.allowed_buttons:
            raise ActionWarning("Unexpected navigation request.")
        self._activate(frame, guard)
        button = self.control(frame, role)
        if not button or not button.is_enabled():
            raise ActionWarning(f"Cannot find the {role.title()} button. Check {self.application} and click Confirm.")
        rect = button.rectangle()
        if rect.width() <= 0 or rect.height() <= 0:
            raise ActionWarning(f"Cannot locate the {self.application} button.")
        center = rect.mid_point()
        return self._click_at(frame, role, button, (center.x, center.y), guard)

    def _click_at(self, frame, role, control, point, guard, *, verify_row=None):
        window = frame[0]
        _set_cursor_pos(point)
        expected = "ListBox" if verify_row else "Button"
        for click in range(2 if verify_row else 1):
            time.sleep(.05)
            guard()
            if verify_row:
                verify_row(click)
            current = self._refresh(frame)
            if not verify_row and self._already_reached(current, role):
                return False
            if (current != frame or self.control(frame, role, expected) != control or not control.is_enabled()
                    or not window.has_focus() or _get_cursor_pos() != point or self.desktop.from_point(*point) != control):
                raise NavigationBlocked(f"{self.application} is covered or changed. Check the screen and click Confirm.")
            _mouse_event(MOUSEEVENTF_LEFTDOWN)
            _mouse_event(MOUSEEVENTF_LEFTUP)
        return True

    def _already_reached(self, current, role):
        return False

    def wait_for(self, pid, seconds, guard, check, target, *, dialog=None):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            guard()
            frame = self.frame(pid, dialog=dialog) if dialog else self.frame(pid)
            if frame and check(frame):
                return frame
            time.sleep(.1)
        raise ActionWarning(f"Could not verify {target}. Check {self.application} before confirming again.")

    def double_click_item(self, frame, role, label, item, guard):
        self._activate(frame, guard)
        listbox = self.control(frame, role, "ListBox")
        if not listbox or not listbox.is_enabled():
            raise ActionWarning(f"Cannot find the {label} list. Check {self.application} and click Confirm.")
        index = listbox.find_item(item)
        custom = listbox.custom_rows()
        if not custom:
            listbox.select(index)
        item_rect = listbox.item_rect(index)
        if item_rect.width() <= 0 or item_rect.height() <= 0:
            raise ActionWarning(f"Cannot locate {item} in the {label} list.")
        center = item_rect.mid_point()
        point = listbox.client_to_screen((center.x, center.y))
        box_rect = listbox.rectangle()
        if not (box_rect.left <= point[0] < box_rect.right and box_rect.top <= point[1] < box_rect.bottom):
            raise ActionWarning(f"{item} is scrolled out of view.")

        def verify_row(click):
            # Recheck geometry on both clicks. Rendering labels between clicks
            # can exceed the Windows double-click interval.
            if click == 0 and custom and listbox.find_item(item) != index:
                raise ActionWarning("The list changed. Check the screen and click Confirm.")
            current = listbox.item_rect(index).mid_point()
            if listbox.client_to_screen((current.x, current.y)) != point:
                raise ActionWarning("The list moved. Check the screen and click Confirm.")

        self._click_at(frame, role, listbox, point, guard, verify_row=verify_row)
