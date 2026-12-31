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
from reminder.workflow import END, run_action
from apps import workflow
from reminder.audit import Audit
from reminder.config import adjacent, read_profile
from reminder.incidents import DEBUG, Incidents
from reminder.monitor import follow
from reminder.popup import Popup
from reminder.tray import Tray


class Application:
    def __init__(self, root, name, profile, audit, startup, start, preview_run=False):
        self.root, self.profile, self.audit = root, profile, audit
        self.preview_run = preview_run
        if preview_run and profile.app and not profile.app.preview_route:
            profile.app.configure_preview(profile, None, False, False)
        self.controller = ThreadPoolExecutor(max_workers=1, thread_name_prefix="machine")
        self.events = queue.Queue(512)
        self.controls = queue.SimpleQueue()
        self.jobs = queue.Queue()
        self.stop = threading.Event()
        log_preview = bool(profile.app and profile.app.preview_route == "log")
        production = not (preview_run or profile.preview or profile.demo or log_preview)
        self.detector = profile.app.detector(audit if production else None) if profile.app else None
        if self.detector:
            start = self.detector.workflow(audit, self.stop, preview_run=preview_run)
        self.closing = False
        self.status = "Starting"
        self.warning = ""
        self.incidents = Incidents(profile, start)
        self.popup = Popup(root, self.incidents, self.confirm)
        self.tray = Tray(name, lambda kind, value=None: self.controls.put((kind, value)),
                         not production)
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
        if event == "afterConfirmation":
            item.resolved = True
            self.popup.sync()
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

    def match(self, fields, number, when):
        item = self.incidents.receive(fields, number, when)
        self.dispatch_action("onDetection", item)

    def handle(self, kind, value):
        current = self.incidents.current
        if kind == "started":
            self.warning = value or self.warning
            if self.preview_run:
                self.status = "Preview Run"
                self.match({"Line": self.status, "Path": self.status}, 1, datetime.now(timezone.utc))
            elif self.profile.preview:
                self.status = "Preview"
                self.incidents.receive({"Line": "Preview", "Path": "Preview"}, 1, datetime.now(timezone.utc))
            else:
                threading.Thread(target=follow, daemon=True,
                                 args=(self.profile.logFile, self.send, self.stop, self.detector)).start()
        elif kind == "match":
            self.match(*value)
        elif kind == "action":
            event, item, target, error = value
            if error:
                self.warning = error
                self.popup.error.configure(text=error)
            if event == "afterConfirmation" and item is current:
                self.incidents.advance((item.node.on_error or END) if error else target,
                                       action_succeeded=not error)
                if error and item.node.on_error:
                    self.incidents.current.warning = error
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

    def sync_popup(self):
        current = self.incidents.current
        defer = False
        if (current and current.node.action and not current.resolved and self.detector and not self.preview_run
                and not self.profile.preview and not self.profile.demo):
            # caught_up clears briefly during every read. Require it on display
            # and resume without withdrawing an existing popup on every poll.
            showing = self.popup.active is current and not self.popup.deferred
            defer = not self.detector.reminder_ready() or (not showing and not self.detector.caught_up.is_set())
        if self.popup.sync(defer=defer):
            self.jobs.put(("shown", self.audit.show, (current,)))

    def tick(self):
        if (self.detector and not self.stop.is_set() and not self.preview_run
                and not self.profile.preview and not self.profile.demo):
            action = self.detector.take_action()
            if action:
                self.controller.submit(action, self.stop, self.audit)
        for _ in range(64):
            try:
                kind, value = (self.events if self.controls.empty() else self.controls).get_nowait()
            except queue.Empty:
                break
            if self.stop.is_set() and kind not in ("saved", "exited"):
                continue
            self.handle(kind, value)
            if not self.stop.is_set():
                self.sync_popup()
        if not self.stop.is_set():
            self.sync_popup()
        elif not self.closing:
            item = self.incidents.current
            if not item or not item.saving or item.resolved:
                self.closing = True
                self.jobs.put(("exited", self.shutdown, (item,)))
        self.root.after(25, self.tick)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--preview-run", action="store_true",
                        help="Simulate one log match and run real configured actions without monitoring.")
    outcome = parser.add_mutually_exclusive_group()
    parser.add_argument("--preview-log", action="store_true", help="Listen for injected Asymtek events with real navigation.")
    parser.add_argument("--inject", type=str.lower, choices=("dwv", "dmv", "fwm", "awfc-failure"),
                        help="Append one synthetic event to the isolated Asymtek preview log and exit.")
    outcome.add_argument("--awfc-success", dest="outcome", action="store_const", const="success")
    outcome.add_argument("--awfc-failure", dest="outcome", action="store_const", const="failure")
    parser.add_argument("--click-awfc", action="store_true")
    parser.add_argument("--click-run-to-end", action="store_true")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--install", nargs="?", type=int, const=windows.DEFAULT_CHECK_MINUTES,
                          metavar="MINUTES", help="Register logon and periodic checks (default: %(const)s minutes).")
    for action in ("disable", "check", "stop", "kill"):
        commands.add_argument("--" + action, action="store_true")
    args = parser.parse_args()
    if args.inject and (args.preview or args.preview_log or args.preview_run or args.outcome
                        or args.click_awfc or args.click_run_to_end):
        raise ValueError("Run --inject separately, without preview or click flags.")
    if args.preview_log and (args.preview_run or args.outcome):
        raise ValueError("Log preview cannot be combined with a one-shot route.")
    machine_test = bool(args.preview_log or args.inject or args.outcome or args.click_awfc or args.click_run_to_end)
    if machine_test and (args.demo or args.install is not None or args.disable or args.check or args.stop or args.kill):
        raise ValueError("AWFC options require a manual Asymtek preview.")
    if args.disable:
        windows.schedule(False)
        return
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
    path = adjacent(base)
    profile = read_profile(path, args.demo, args.preview and not machine_test)
    preview_run = args.preview_run or (machine_test and not args.preview_log and not args.inject)
    if preview_run and (args.demo or (args.preview and args.preview_run) or profile.demo or profile.preview):
        raise ValueError("--preview-run runs real actions and cannot be combined with demo or preview.")
    if machine_test and not profile.app:
        raise ValueError("AWFC options require the Asymtek profile.")
    if args.preview_log or args.inject:
        from apps.asymtek.preview import prepare_log
        prepare_log(profile, base, args.inject)
        if args.inject:
            return
        if profile.demo or profile.preview:
            raise ValueError("Log preview requires demo and display-only mode to be off in JSON.")
        args.outcome = "log"
    if machine_test:
        profile.app.configure_preview(profile, args.outcome, args.click_awfc, args.click_run_to_end)
    audit = Audit(base / "preview" / "audit" if args.preview_log else profile.output(base))
    name = windows.instance_name(profile.demo)
    if args.install is not None:
        windows.schedule(True, args.install)
        return
    if args.stop or args.kill:
        windows.stop_instance(name, args.kill, audit)
        return
    mutex = windows.claim(name)
    if not mutex:
        if args.preview_log:
            raise ValueError("Exit the running OneClick instance before starting log preview.")
        return
    try:
        start = workflow(path.name)
        mode = ("preview-log" if args.preview_log else "preview-run" if preview_run else "demo" if profile.demo
                else "preview" if profile.preview else "production")
        launch = "scheduler" if args.check else "manual"
        startup = f"Started ({mode}, launch={launch}, workflows=1, config={path})"
        root = tk.Tk()
        root.withdraw()
        app = Application(root, name, profile, audit, startup, start, preview_run=preview_run)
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
