import argparse
import ctypes as ct
import queue
import sys
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox

from reminder import windows
from reminder.workflow import END, Node, run_action
from examples.chain import sample
from reminder.audit import Audit
from reminder.config import adjacent, read_profile
from reminder.incidents import DEBUG, Incidents
from reminder.monitor import follow
from reminder.popup import Popup
from reminder.tray import Tray


def workflow(filename):
    if filename == "checklist.json":
        return sample.start_node()
    return Node("start", END)


class Application:
    def __init__(self, root, name, profile, audit, startup, start):
        self.root, self.profile, self.audit = root, profile, audit
        self.controller = ThreadPoolExecutor(max_workers=1, thread_name_prefix="machine")
        self.events = queue.Queue(512)
        self.controls = queue.SimpleQueue()
        self.jobs = queue.Queue()
        self.stop = threading.Event()
        self.closing = False
        self.status = "Starting"
        self.warning = ""
        self.incidents = Incidents(profile, start)
        self.popup = Popup(root, self.incidents, self.confirm)
        self.tray = Tray(name, lambda kind, value=None: self.controls.put((kind, value)),
                         profile.demo or profile.preview)
        threading.Thread(target=self.writer, daemon=True).start()
        self.jobs.put(("started", audit.start, (startup,)))
        root.after(20, self.tick)

    def send(self, kind, value=None):
        self.events.put((kind, value))

    def writer(self):
        # One ordered writer keeps pending ON, resolution and shutdown in sequence.
        while True:
            kind, function, args = self.jobs.get()
            try:
                function(*args)
                error = ""
            except (OSError, ValueError) as exc:
                error = str(exc)
            self.send(kind, error)
            if kind == "exited":
                return

    def dispatch_action(self, event, item):
        if not item or self.profile.demo or self.profile.preview or self.stop.is_set():
            return False
        function = item.node.on_detection if event == "onDetection" else item.node.action
        if function is None:
            return False
        self.controller.submit(self.run_action, event, item, function)
        return True

    def run_action(self, event, item, function):
        if self.stop.is_set():
            return
        try:
            target = run_action(event, item, function, self.audit, self.profile)
        except (OSError, ValueError) as exc:
            self.send("action", (event, item, None, str(exc)))
        else:
            self.send("action", (event, item, target, ""))

    def shutdown(self, item):
        self.controller.shutdown()
        if item and item.shown is not None and not item.resolved:
            self.audit.finish(item, "INTERRUPTED", "NONE", item.duration())
        self.audit.write("Exited")

    def confirm(self, wwid, checked):
        self.submitted = wwid
        args = self.incidents.begin(wwid, checked)
        self.jobs.put(("saved", self.audit.finish, args))

    def handle(self, kind, value):
        current = self.incidents.current
        if kind == "started":
            self.warning = value or self.warning
            if self.profile.preview:
                self.status = "Preview"
                self.incidents.receive({"Line": "Preview", "Path": "Preview"}, 1, datetime.now(timezone.utc))
            else:
                threading.Thread(target=follow, daemon=True,
                                 args=(self.profile.logFile, self.send, self.stop)).start()
        elif kind == "match":
            item = self.incidents.receive(*value)
            self.dispatch_action("onDetection", item)
        elif kind == "action":
            event, item, target, error = value
            if error:
                self.warning = error
                self.popup.error.configure(text=error)
            if event == "afterConfirmation" and item is current:
                self.incidents.advance((item.node.on_error or END) if error else target)
                if error and not item.node.on_error:
                    messagebox.showerror("Machine action failed", error)
        elif kind == "status":
            self.status = value
        elif kind == "warning":
            self.warning = value
        elif kind == "shown" and value:
            self.popup.error.configure(text="Popup ON pending. " + value)
        elif kind == "saved":
            if value:
                current.saving = False
                self.popup.error.configure(text="Cannot save. Retry confirmation. " + value)
                self.popup.refresh()
            else:
                waiting = self.submitted != DEBUG and self.dispatch_action("afterConfirmation", current)
                self.incidents.saved(self.submitted, waiting)
        elif kind == "open" and current and not current.resolved:
            self.popup.raise_window()
        elif kind in ("open", "status_dialog"):
            messagebox.showinfo("Monitoring status", "\n".join(filter(None, (
                self.status, self.warning, self.popup.error["text"], str(self.audit.directory)))),
                parent=self.popup.window if current else self.root)
        elif kind == "stop":
            self.stop.set()
        elif kind == "exited":
            if value:
                messagebox.showerror("Shutdown logging failed", value)
            self.root.quit()

    def tick(self):
        for _ in range(64):
            try:
                kind, value = (self.events if self.controls.empty() else self.controls).get_nowait()
            except queue.Empty:
                break
            if self.stop.is_set() and kind not in ("saved", "exited"):
                continue
            self.handle(kind, value)
            if not self.stop.is_set() and self.popup.sync():
                self.jobs.put(("shown", self.audit.show, (self.incidents.current,)))
        if not self.stop.is_set():
            self.popup.sync()
        elif not self.closing:
            item = self.incidents.current
            if not item or not item.saving or item.resolved:
                self.closing = True
                self.jobs.put(("exited", self.shutdown, (item,)))
        self.root.after(25, self.tick)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--preview", action="store_true")
    commands = parser.add_mutually_exclusive_group()
    for action in ("install", "disable", "check", "stop", "kill"):
        commands.add_argument("--" + action, action="store_true")
    args = parser.parse_args()
    if args.disable:
        windows.schedule(False)
        return
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
    path = adjacent(base)
    profile = read_profile(path, args.demo, args.preview)
    audit = Audit(profile.output(base))
    name = windows.instance_name(profile.demo)
    if args.install:
        windows.schedule(True)
        return
    if args.stop or args.kill:
        windows.stop_instance(name, args.kill, audit)
        return
    mutex = windows.claim(name)
    if not mutex:
        return
    try:
        start = workflow(path.name)
        mode = "demo" if profile.demo else "preview" if profile.preview else "production"
        launch = "scheduler" if args.check else "manual"
        startup = f"Started ({mode}, launch={launch}, workflows=1, config={path})"
        root = tk.Tk()
        root.withdraw()
        app = Application(root, name, profile, audit, startup, start)
        try:
            root.mainloop()
        finally:
            app.tray.close()
            root.destroy()
    finally:
        windows.kernel.CloseHandle(mutex)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        ct.windll.user32.MessageBoxW(None, str(error), "OneClick Reminder", 0x10)
        sys.exit(1)
