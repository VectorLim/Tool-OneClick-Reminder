"""Windows session ownership, maintenance commands and scheduled startup."""
import csv
import ctypes as ct
import os
import subprocess
import sys
import tempfile
from ctypes import wintypes as wt
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

kernel = ct.WinDLL("kernel32", use_last_error=True)
user = ct.WinDLL("user32", use_last_error=True)
kernel.CreateMutexW.restype = wt.HANDLE
kernel.OpenProcess.restype = wt.HANDLE
user.FindWindowW.restype = wt.HWND
STOP = 0x8001
DEFAULT_CHECK_MINUTES = 30


def checked(result):
    if not result:
        raise ct.WinError(ct.get_last_error())
    return result


def instance_name(demo):
    return "OneClickReminder" + (".Demo" if demo else "")


def claim(name):
    handle = checked(kernel.CreateMutexW(None, False, "Local\\" + name))
    if ct.get_last_error() == 183:
        kernel.CloseHandle(wt.HANDLE(handle))
        return None
    return wt.HANDLE(handle)


def stop_instance(name, force, audit):
    # Address the application window, never the one-file bootloader or a PID by name.
    window = user.FindWindowW("Static", name + ".Control")
    if not window:
        return
    pid = wt.DWORD()
    checked(user.GetWindowThreadProcessId(wt.HWND(window), ct.byref(pid)))
    if pid.value == os.getpid():
        raise RuntimeError("Cannot stop the maintenance process.")
    access = 0x100000 | 0x1000 | int(force)  # SYNCHRONIZE, QUERY_LIMITED_INFORMATION, TERMINATE
    process = wt.HANDLE(checked(kernel.OpenProcess(access, False, pid.value)))
    try:
        path = ct.create_unicode_buffer(32768)
        length = wt.DWORD(len(path))
        checked(kernel.QueryFullProcessImageNameW(process, 0, path, ct.byref(length)))
        if not os.path.samefile(path.value, sys.executable) or not getattr(sys, "frozen", False):
            raise RuntimeError("The running reminder belongs to a different installation.")
        if force:
            checked(kernel.TerminateProcess(process, 1))
        else:
            checked(user.PostMessageW(wt.HWND(window), STOP, 0, 0))
        if kernel.WaitForSingleObject(process, 5000) != 0:
            raise RuntimeError("Reminder did not stop within five seconds.")
        if force:
            audit.write(f"Killed OneClickReminder (PID {pid.value}) requested by {os.getlogin()}.", "WARN")
    finally:
        kernel.CloseHandle(process)


def task_xml(exe, sid, minutes=DEFAULT_CHECK_MINUTES):
    if not 1 <= minutes <= 44640:
        raise ValueError("Check interval must be between 1 minute and 31 days (44640 minutes).")
    start = (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <LogonTrigger><UserId>{sid}</UserId></LogonTrigger>
    <TimeTrigger><Repetition><Interval>PT{minutes}M</Interval></Repetition>
      <StartBoundary>{start}</StartBoundary></TimeTrigger>
  </Triggers>
  <Principals><Principal id="Operator"><UserId>{sid}</UserId>
    <LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Operator"><Exec><Command>{escape(str(exe))}</Command>
    <Arguments>--check</Arguments><WorkingDirectory>{escape(str(exe.parent))}</WorkingDirectory>
  </Exec></Actions>
</Task>"""


def schedule(install, minutes=DEFAULT_CHECK_MINUTES):
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Use the packaged EXE for scheduling.")
    system = Path(os.environ["SystemRoot"]) / "System32"

    def run(command, *args):
        result = subprocess.run([str(system / command), *args], capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout).decode("oem", "replace"))
        return result.stdout.decode("oem", "replace")

    sid = next(csv.reader([run("whoami.exe", "/user", "/fo", "csv", "/nh").strip()]))[1]
    name = "OneClickReminder-" + sid
    if not install:
        run("schtasks.exe", "/Change", "/TN", name, "/Disable")
        return
    with tempfile.TemporaryDirectory() as directory:
        xml = Path(directory) / "task.xml"
        xml.write_text(task_xml(Path(sys.executable), sid, minutes), encoding="utf-16")
        run("schtasks.exe", "/Create", "/TN", name, "/XML", str(xml), "/F")


class MonitorInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


def work_area():
    point = wt.POINT()
    checked(user.GetCursorPos(ct.byref(point)))
    user.MonitorFromPoint.restype = wt.HANDLE
    monitor = user.MonitorFromPoint(point, 2)
    info = MonitorInfo(ct.sizeof(MonitorInfo))
    checked(user.GetMonitorInfoW(wt.HANDLE(monitor), ct.byref(info)))
    return info.work


def high_contrast():
    data = (ct.c_void_p * 3)()
    flags = (wt.DWORD * 2).from_buffer(data)
    flags[0] = 8 + ct.sizeof(ct.c_void_p)
    return bool(user.SystemParametersInfoW(0x42, flags[0], data, 0) and flags[1] & 1)
