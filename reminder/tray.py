"""A hidden control window receives tray and maintenance messages on Tk's thread."""
import ctypes as ct
from ctypes import wintypes as wt

from reminder.windows import STOP, checked, user

NOTIFY = 0x8002
PROC = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
set_proc = user.SetWindowLongW if ct.sizeof(ct.c_void_p) == 4 else user.SetWindowLongPtrW
set_proc.restype = ct.c_void_p
user.CallWindowProcW.restype = ct.c_ssize_t
user.CallWindowProcW.argtypes = [ct.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user.CreateWindowExW.restype = wt.HWND
user.LoadIconW.restype = wt.HICON
user.CreatePopupMenu.restype = wt.HMENU
notify = ct.WinDLL("shell32", use_last_error=True).Shell_NotifyIconW


class Icon(ct.Structure):
    # Version 1 NOTIFYICONDATAW ends after the 64-character tooltip.
    _fields_ = [("size", wt.DWORD), ("window", wt.HWND), ("id", wt.UINT),
                ("flags", wt.UINT), ("message", wt.UINT), ("icon", wt.HICON),
                ("tip", wt.WCHAR * 64)]


class Tray:
    def __init__(self, name, dispatch, allow_exit):
        self.dispatch = dispatch
        self.allow_exit = allow_exit
        self.restart = user.RegisterWindowMessageW("TaskbarCreated")
        self.window = wt.HWND(checked(user.CreateWindowExW(
            0, "Static", name + ".Control", 0x80000000, 0, 0, 0, 0, None, None, None, None)))
        self.callback = PROC(self.handle)
        self.original = checked(set_proc(self.window, -4, self.callback))
        self.icon = Icon(ct.sizeof(Icon), self.window, 1, 7, NOTIFY,
                         user.LoadIconW(None, 32515), "OneClick Reminder")
        if not notify(0, ct.byref(self.icon)):
            dispatch("warning", "Tray icon unavailable. Waiting for Explorer.")

    def menu(self):
        menu = wt.HMENU(checked(user.CreatePopupMenu()))
        try:
            user.AppendMenuW(menu, 0, 1, "Open reminder")
            user.AppendMenuW(menu, 0, 2, "Monitoring status")
            if self.allow_exit:
                user.AppendMenuW(menu, 0, 3, "Exit")
            point = wt.POINT()
            user.GetCursorPos(ct.byref(point))
            user.SetForegroundWindow(self.window)
            choice = user.TrackPopupMenu(menu, 0x102, point.x, point.y, 0, self.window, None)
            if choice:
                self.dispatch({1: "open", 2: "status_dialog", 3: "stop"}[choice])
            user.PostMessageW(self.window, 0, 0, 0)
        finally:
            user.DestroyMenu(menu)

    def handle(self, hwnd, message, wparam, lparam):
        if message == STOP:
            self.dispatch("stop")
        elif message == self.restart:
            notify(0, ct.byref(self.icon))
        elif message == NOTIFY:
            if lparam == 0x205:
                self.menu()
            elif lparam == 0x203:
                self.dispatch("open")
        else:
            return user.CallWindowProcW(self.original, hwnd, message, wparam, lparam)
        return 0

    def close(self):
        notify(2, ct.byref(self.icon))
        set_proc(self.window, -4, ct.c_void_p(self.original))
        user.DestroyWindow(self.window)
