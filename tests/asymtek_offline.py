"""Opt-in Windows x86 integration replay. Run as python -m tests.asymtek_offline."""
import argparse
import ctypes as c
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
from unittest.mock import patch

from automation import windows
from apps.asymtek.fluidmove import Fluidmove
from reminder.__main__ import Application, workflow
from reminder.audit import Audit
from reminder.config import read_profile
from tests.test_asymtek import GO, END, DWV, MISS, CAL, PROFILE

BASE = Path(".build-tools/asymtek-offline")
SCRIPT = "S932_Prompted Setup With Auto Flux Cal And Lookup Cam_V1"
AWFC = "Auto Flux Flowrate Calibration"
user = c.WinDLL("user32", use_last_error=True)
create = user.CreateWindowExW
create.argtypes = [c.c_uint, c.c_wchar_p, c.c_wchar_p, c.c_uint] + [c.c_int] * 8
PROC = c.WINFUNCTYPE(c.c_long, c.c_int, c.c_uint, c.c_uint, c.c_long)


class Machine:
    """Native simulator controls. Only this process's HWNDs receive messages."""

    def __init__(self, folder, visible):
        self.visible = visible
        self.cancelled = False
        self.folder = folder
        self.log = folder / "FmXP/log" / datetime.now().strftime("%Y%m%d.log")
        self.log.parent.mkdir(parents=True)
        self.log.touch()
        self.commands = []
        self.controls = {}
        self.procs = {}
        self.callback = PROC(self.on_message)
        self.dialog = 0
        self.main = self.window("Static", "OfflineTest - Run Window", 0)
        self.add(1310, "OFFLINE_TEST", "Static")
        for number, label in [(1354, "Wet"), (1356, "Use conveyor")]:
            user.SendMessageW(self.add(number, label, style=3), 0xF1, 1, 0)
        user.EnableWindow(self.add(1790, "Go"), False)
        self.add(1792, "Stop")
        self.add(1793, "Abort")
        self.add(1797, "Return")

    def trace(self, message):
        line = f"{datetime.now():%H:%M:%S.%f} {message}"
        print(line, flush=True)
        with (self.folder / "events.txt").open("a") as out:
            print(line, file=out)

    def emit(self, *events):
        with self.log.open("a", encoding="ascii") as out:
            for event in events:
                print(datetime.now().strftime("%Y-%m-%d,%H:%M:%S.%f")[:-3], event, sep=",", file=out)
        self.trace("log " + " / ".join(events))

    def window(self, cls, title, owner):
        pos = (140 if owner else 60) if self.visible else -20000
        style = 0x90C80000 if self.visible else 0x90000000
        handle = create(0x80 if self.visible else 0x08000080, cls, title, style,
                        pos, pos, 540, 430 if owner else 500, owner, 0, 0, 0)
        if not handle:
            raise c.WinError(c.get_last_error())
        self.procs[handle] = user.SetWindowLongW(handle, -4, self.callback)
        if not self.procs[handle]:
            raise c.WinError(c.get_last_error())
        return handle

    def on_message(self, hwnd, msg, wp, lp):
        if msg == 0x10:  # WM_CLOSE
            self.cancelled = True
            return 0
        if msg == 0x111 and lp in self.controls.values():  # WM_COMMAND
            number, notification = wp & 65535, wp >> 16
            if (number == 1167 and notification == 2) or (number != 1167 and not notification):
                self.commands.append(number)
                self.trace(f"received control {number}")
                return 0
        return user.CallWindowProcW(self.procs[hwnd], hwnd, msg, wp, lp)

    def add(self, number, label, cls="Button", style=0):
        parent = self.dialog or self.main
        y = 8 + 65 * sum(user.GetParent(h) == parent for h in self.controls.values())
        handle = create(0, cls, label, 0x50000000 | style, 8, y, 500, 60, parent, number, 0, 0)
        if not handle:
            raise c.WinError(c.get_last_error())
        self.controls[number] = handle
        return handle

    def clear(self, parent):
        for number, handle in list(self.controls.items()):
            if user.GetParent(handle) == parent:
                user.DestroyWindow(handle)
                del self.controls[number]

    def modal(self, title):
        user.EnableWindow(self.main, False)
        self.dialog = self.window("#32770", title, self.main)
        self.trace("opened " + title)

    def dismiss(self):
        self.clear(self.dialog)
        user.DestroyWindow(self.dialog)
        self.dialog = 0
        user.EnableWindow(self.main, True)
        self.trace("dialog closed")

    def windows(self, visible_only=True):
        return [windows._Window(h) for h in (self.main, self.dialog) if h and user.IsWindowVisible(h)]

    def from_point(self, x, y):
        for handle in self.controls.copy().values():
            control = windows._Window(handle)
            rect = control.rectangle()
            if (user.GetParent(handle) == (self.dialog or self.main)
                    and rect.left <= x < rect.right and rect.top <= y < rect.bottom):
                return control
        return None

    def move(self, point):
        self.point = point
        self.downs = 0

    def labels(self, hwnd, count):
        # Supply accessibility data for the owner-drawn list, using actual row geometry.
        assert hwnd == self.controls[1167] and count == 2
        box = windows._Window(hwnd)
        result = []
        for index, label in enumerate(("Other", AWFC)):
            row = box.item_rect(index)
            x, y = box.client_to_screen((row.left, row.top))
            result.append((label, (x, y, row.width(), row.height())))
        return result

    def mouse(self, flags):
        target = self.from_point(*self.point)
        if not target or target.process_id() != os.getpid() or target.hwnd not in self.controls.values():
            raise RuntimeError("Out-of-simulator input")
        down = flags == windows.MOUSEEVENTF_LEFTDOWN
        if down:
            self.downs += 1
        if target.class_name() == "Button":
            if not down:
                target.send_message_timeout(0xF5)  # BM_CLICK
        else:
            rect = target.rectangle()
            x, y = self.point
            message = (0x201 if self.downs == 1 else 0x203) if down else 0x202
            target.send_message_timeout(message, int(down), ((y - rect.top) << 16) | (x - rect.left))


def replay(folder, case, mode="batch", awfc_success=False):
    interactive = mode == "--interactive"
    machine = Machine(folder, mode != "batch")
    config = folder / PROFILE.name
    data = json.loads(PROFILE.read_text())
    data["logFile"]["directory"] = str(machine.log.parent.resolve())
    if case == "limit2":
        data["asymtek"]["fwmFailureLimit"] = 2
    config.write_text(json.dumps(data, indent=2))
    profile = read_profile(config)
    root = tk.Tk()
    root.withdraw()
    # Dedicated process. Never restore physical input while a worker could still be running.
    windows._Desktop = lambda: machine
    Fluidmove.application = "OfflineTest"
    if case == "dwv" and not machine.visible:
        windows.list_labels = machine.labels
    windows._set_cursor_pos = machine.move
    windows._get_cursor_pos = lambda: machine.point
    windows._mouse_event = machine.mouse
    windows._Window.set_focus = lambda window, guard: guard()
    windows._Window.has_focus = lambda window: window.hwnd == (machine.dialog or machine.main)
    with patch("reminder.__main__.Tray"):
        app = Application(root, "Offline", profile, Audit(folder), "Offline " + case, workflow(PROFILE.name))
    popup = app.popup.window.winfo_ismapped

    def wait(check, timeout=6, closing=False):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            root.update()
            if machine.cancelled and not closing:
                raise InterruptedError("Simulation closed")
            if check():
                return
            time.sleep(.008)
        raise TimeoutError((app.status, app.warning, app.popup.error["text"], machine.commands))

    def hold(seconds):
        until = time.monotonic() + seconds

        def check():
            assert not popup() and not machine.commands, machine.commands
            return time.monotonic() >= until

        wait(check, seconds + 1)

    def receive(number, timeout=6):
        wait(lambda: machine.commands, timeout)
        assert machine.commands.pop(0) == number

    try:
        wait(lambda: app.status.startswith("Listening"))
        machine.emit("Current Program,OFFLINE_TEST", GO, "Run Started")
        hold(.45)
        if case == "dwv":
            machine.modal("OfflineTest - DWV error")
            machine.add(9001, DWV.split(",", 1)[1], "Static")
            machine.add(1, "OK")
            machine.emit("Dispense Weight Verification,Dispense #1 scale reading=0.000000 (mg)",
                         "Dispense Weight Verification,Weight under minimum limit", DWV)
            wait(lambda: app.incidents.pending)
            if not interactive:
                hold(1)
                machine.emit(END)
                wait(lambda: not app.detector.run_active)
                hold(1)
                machine.trace("no reminder while blocked after run end")
                user.SendMessageW(machine.controls[1], 0xF5, 0, 0)
            receive(1, 600 if interactive else 6)
            machine.dismiss()
            machine.emit("Fluidmove Message Acknowledged", "Dispense Weight Verification,Result=FAIL")
            if interactive:
                machine.emit(END)
        else:
            limit = profile.app.fwmFailureLimit
            machine.trace(f"limit={limit}")
            for index in range(limit - 1):
                user.SetWindowTextW(machine.controls[1310], f"OFFLINE_TEST   FWM miss {index + 1} of {limit}")
                machine.emit(MISS, CAL + "Adjusting fluid pressure for coat grid instruction 1.",
                             CAL + "Repeating calibration.")
                hold(1.1)
            user.SetWindowTextW(machine.controls[1310], f"OFFLINE_TEST   FWM miss {limit} of {limit}")
            machine.emit(MISS)
            if case == "terminal":
                machine.emit(CAL + "The calculated fluid pressure of 85.99 psi exceeds the specified acceptable range of 10.00 to 60.00.",
                             CAL + "The unit weight calibration for coat grid instruction 1 failed.")
                hold(.345)
            else:
                receive(1793)
                user.EnableWindow(machine.controls[1793], False)
                machine.emit("ABORT pressed")
                hold(.35)
                if case != "limit2":
                    machine.modal("FLUIDMOVE Message: 30002")
                    machine.add(9005, "Run Aborted.", "Static")
                    machine.add(1, "&Ok")
                    hold(.35)
                    machine.emit("Fluidmove Errors,Run Aborted.")
                    receive(1)
                    machine.dismiss()
                    machine.emit("Fluidmove Message Acknowledged")
                    hold(.6)
                user.EnableWindow(machine.controls[1790], True)
                user.EnableWindow(machine.controls[1792], False)
            machine.emit(END)
        wait(popup)
        expected = "DWV FAILED" if case == "dwv" else "FWM FAILED"
        assert app.popup.active.title == expected
        machine.trace("mapped " + expected)
        if case in ("terminal", "limit2"):
            until = time.monotonic() + 1
            wait(lambda: time.monotonic() >= until)
            assert not machine.commands
            machine.trace("no additional commands after end")
            return
        if not interactive:
            app.popup.button.invoke()
        receive(1797, 600 if interactive else 6)
        machine.clear(machine.main)
        user.SetWindowTextW(machine.main, "OfflineTest - Production Window")
        machine.add(1241, "Setup")
        receive(1241)
        machine.add(30056, "Setup Scripts")
        if case == "dwv" and not machine.visible:
            box = machine.add(1167, "", "ListBox", 0x210023)
            for index in range(2):
                user.SendMessageW(box, 0x180, 0, index)
                user.SendMessageW(box, 0x1A0, index, 24)
        else:
            box = machine.add(1167, "", "ListBox", 1)
            for label in ("Other", AWFC):
                user.SendMessageW(box, 0x180, 0, label)
        receive(1167)
        assert user.SendMessageW(box, 0x188, 0, 0) == 1
        machine.modal("Flux valve flowrate calibration")
        machine.add(9002, "Offline simulation - calibrating coat grid 1", "Static")
        if awfc_success:
            # Measurement and success summary from the Dec 11 sample at 10:30:29.
            machine.emit(CAL + "Dispensed 28.00 mg at 19.48 psi.  Weight/unit = 0.30 mg.",
                         CAL + "Flux calibration succeeded.  An acceptable unit weight of 0.30 mg "
                         "was achieved at fluid pressure of 19.48 psi.",
                         CAL + "Actual unit weight of 0.30 mg and flowrate of 14.65 mg/sec "
                         "achieved at fluid pressure of 19.48 psi.")
            hold(.7)
            machine.dismiss()
            machine.modal("Auto Calibration Results")
            machine.add(9004, "Offline simulation - calibration succeeded at 19.48 psi", "Static")
            ok = machine.add(1, "OK")
            if not interactive:
                hold(1)
                machine.trace("No navigation while results were open. Simulating operator OK.")
                user.SendMessageW(ok, 0xF5, 0, 0)
            receive(1, 600 if interactive else 6)
            machine.dismiss()
            machine.clear(machine.main)
            machine.add(1239, "Run")
            receive(1239)
            machine.add(1228, "Run Production")
            receive(1228)
            machine.clear(machine.main)
            user.SetWindowTextW(machine.main, "OfflineTest - Run Window")
            machine.add(1310, "OFFLINE_TEST - Ready for production", "Static")
            machine.add(1790, "Go")
            wait(lambda: any("Returned to Run Window." in p.read_text() for p in folder.glob("oneclick*.log")))
            hold(2 if machine.visible else .7)
            assert app.detector.ui.frame()[1] == "Run"
            machine.trace("PASS - returned to Run Window without clicking Go")
            return
        machine.emit(CAL + "Dispensing at 50.00 psi.",
                     CAL + "Dispensed 214.10 mg at 50.00 psi.  Weight/unit = 1.97 mg.")
        hold(.7)
        user.SetWindowTextW(machine.controls[9002], "Offline simulation - calibration failed")
        machine.emit(CAL + "Flux calibration failed on Coat Grid instruction 1. The desired weight/unit of 0.30 mg could not be achieved.")
        hold(.75)
        machine.dismiss()
        receive(30056)
        machine.modal("Run Script")
        machine.add(2553, "&Prompted Setup")
        receive(2553)
        machine.dismiss()
        machine.modal("Asymtek Fluidmove - Prompted Setup")
        machine.add(2510, SCRIPT, "Static")
        tasks = machine.add(2511, "", "ListBox", 1)
        user.SendMessageW(tasks, 0x180, 0, "Pending task")
        machine.add(2512, "&Run to End")
        machine.add(1, "E&xit")
        machine.add(9003, "Offline simulation complete. Close this window to finish.", "Static")
        machine.emit("Prompted Setup Script Loaded," + SCRIPT + ".pss")
        wait(lambda: any("Prompted Setup verified" in p.read_text() for p in folder.glob("oneclick*.log")))
        if interactive:
            wait(lambda: machine.commands, 600)
            machine.trace("Simulation finished. No script executed.")
        else:
            hold(2)
            assert user.IsWindowEnabled(machine.controls[2512])
            assert app.detector._script_loaded and not app.detector._cancel_watch.is_set()
            machine.trace("Run to End enabled, NO automatic click within 2 s")
    except InterruptedError:
        machine.trace("Simulation closed by operator")
        if awfc_success:
            raise SystemExit("AWFC return check cancelled before verification")
    finally:
        app.send("stop")
        wait(lambda: any("Exited" in p.read_text() for p in folder.glob("oneclick*.log")), closing=True)
        user.DestroyWindow(machine.main)
        root.destroy()


if __name__ == "__main__":
    if not __debug__ or c.sizeof(c.c_void_p) != 4:
        raise SystemExit("Use x86 Python without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--awfc-success", action="store_true",
                        help="Verify the return to Run Production after successful calibration")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--interactive", choices=("dwv", "fwm"))
    modes.add_argument("--show", choices=("dwv", "fwm"))
    modes.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    batch = BASE / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if args.worker:
        batch, case = args.worker
        if Path(batch).resolve().parent != BASE.resolve() or case not in ("limit2", "terminal", "fwm", "dwv"):
            parser.error("Invalid replay path or scenario")
        replay(Path(batch) / case, case, awfc_success=args.awfc_success)
    elif args.interactive or args.show:
        case = args.interactive or args.show
        print(batch, flush=True)
        replay(batch / case, case, "--interactive" if args.interactive else "--show", args.awfc_success)
    else:
        print(batch, flush=True)
        flags = ["--awfc-success"] if args.awfc_success else []
        for scenario in (("fwm", "dwv") if args.awfc_success else ("limit2", "terminal", "fwm", "dwv")):
            subprocess.run([sys.executable, "-m", "tests.asymtek_offline", "--worker", str(batch), scenario, *flags],
                           check=True, timeout=40)
