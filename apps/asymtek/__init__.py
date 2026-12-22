"""Fluidmove log state belongs to the monitor thread. Navigation runs on the action worker."""
import math
import re
import threading
from dataclasses import dataclass
from datetime import datetime

from automation import Automation, NavigationBlocked, wait_for_dialog_close
from reminder.workflow import ActionWarning


@dataclass
class Settings:
    draggable = True

    ignoredPrograms: list
    dedupCooldownSeconds: float
    dwvFailRegexes: list
    fwmFailRegexes: list
    controlIds: dict
    click_setup_in_production_window: bool
    auto_start_awfc: bool
    return_to_run_after_awfc: bool = True

    def __post_init__(self):
        if (type(self.auto_start_awfc) is not bool or type(self.click_setup_in_production_window) is not bool
                or type(self.return_to_run_after_awfc) is not bool):
            raise ValueError("Setup, auto_start_awfc and return flags must be booleans.")
        if (type(self.dedupCooldownSeconds) not in (int, float)
                or not math.isfinite(self.dedupCooldownSeconds) or self.dedupCooldownSeconds <= 0):
            raise ValueError("Invalid Asymtek cooldown.")
        for values in (self.ignoredPrograms, self.dwvFailRegexes, self.fwmFailRegexes):
            if not isinstance(values, list) or not values or not all(isinstance(v, str) and v.strip() for v in values):
                raise ValueError("Expected a nonempty list of program names or patterns.")
        self.patterns = [(kind, re.compile(pattern, re.I)) for kind, patterns in
                         (("DWV", self.dwvFailRegexes), ("FWM", self.fwmFailRegexes))
                         for pattern in patterns]
        ids = self.controlIds
        if (not isinstance(ids, dict) or set(ids) != {"runProgram", "wet", "useConveyor", "return",
                                                     "setup", "setupList", "setupScripts", "run", "runProduction"}
                or any(type(v) is not int or v <= 0 for v in ids.values())
                or len(set(ids.values())) != len(ids)
                or ids["return"] != 1797 or ids["setup"] != 1241
                or ids["run"] != 1239 or ids["runProduction"] != 1228):
            raise ValueError("Invalid Fluidmove control IDs. Only Return 1797, Setup 1241, Run 1239 and Run Production 1228 may be clicked.")

    def ignored(self, program):
        return any(name.casefold() in program.casefold() for name in self.ignoredPrograms)

    def validate(self, profile):
        log = profile.logFile
        if (log.contains is not None or log.readExisting or log.filePattern != "%Y%m%d.log"
                or profile.correlationField or log.fileRegex or log.pollIntervalMs > 250):
            raise ValueError("Asymtek requires new lines from %Y%m%d.log, no filters and 100–250 ms polling.")

    def detector(self):
        from .fluidmove import Fluidmove
        return Detector(self, Fluidmove(self))

    def related(self, current, pending):
        if self.click_setup_in_production_window and current.correlation in ("DWV", "FWM"):
            return {other.key: (other.correlation, other.count) for other in pending
                    if other.correlation in ("DWV", "FWM")}
        return {}


class Detector(Automation):
    def __init__(self, settings, ui):
        super().__init__(settings, ui)
        self.armed = self.ignored = self.restarted = False
        self.last = {}
        self._cancel_watch = threading.Event()
        self._watch_lock = threading.Lock()

    def start(self):
        self.armed = self.ui.normal_run()

    def match(self, line):
        failure = self.consume(line)
        if failure:
            return {"Correlation": failure, "Title": failure + " FAILED"}

    def consume(self, line):
        parts = line.split(",", 3)
        event = parts[2].strip().casefold() if len(parts) >= 3 else ""
        detail = parts[3].strip().casefold() if len(parts) == 4 else ""
        if event == "current program":
            self.ignored = self.settings.ignored(detail)
        elif event == "go pressed":
            self.restarted = True
            self.armed = detail.rstrip(".") == "wet run; use conveyor"
        elif event == "e116 task change" and detail in (
                "conveyor waiting for board (production)", "conveyor received board (production)"):
            self.armed = True
        elif event == "production run ended" or (event == "fluidmove errors" and detail.startswith("run aborted")):
            self.armed = self.restarted = False
        elif event == "prompted setup script loaded":
            self.armed = False
        elif self.armed and not self.ignored:
            # Commit at this line. Later events in this same read cannot revoke the match.
            for kind, pattern in self.settings.patterns:
                if pattern.search(line):
                    try:
                        stamp = datetime.fromisoformat("T".join(parts[:2]))
                    except ValueError:
                        stamp = datetime.now()
                    if kind in self.last:
                        elapsed = (stamp - self.last[kind]).total_seconds()
                        if 0 <= elapsed < self.settings.dedupCooldownSeconds:
                            return
                    self.last[kind] = stamp
                    self.restarted = False
                    return kind

    def _start_awfc_watcher(self, pid, stop, record):
        with self._watch_lock:
            self._cancel_watch.set()
            cancel = threading.Event()
            self._cancel_watch = cancel
        thread = threading.Thread(
            target=self._watch_awfc_and_return,
            args=(pid, cancel, stop, record),
            name="awfc-return",
            daemon=True,
        )
        thread.start()
        return thread

    def _watch_awfc_and_return(self, pid, cancel, stop, record):
        def cancelled():
            return stop.is_set() or cancel.is_set() or self.restarted

        def guard():
            if cancelled():
                raise ActionWarning("Stopped before returning to Run Window.")

        record("Watching for Auto Calibration Results before returning to Run Window.")
        try:
            closed = wait_for_dialog_close(lambda: self.ui.dialogs(pid), "AUTO CALIBRATION RESULTS",
                                           stop, cancel, lambda: self.restarted)
        except ActionWarning as exc:
            record(f"Stopped watching for AWFC completion: {exc}")
            return
        if not closed:
            if self.restarted:
                record("Production restarted manually. Stopped watching for AWFC completion.")
            return
        for attempt in range(3):
            if cancelled():
                return
            try:
                self.ui.return_to_run(pid, guard, record)
                return
            except ActionWarning as exc:
                if cancelled():
                    return
                if isinstance(exc, NavigationBlocked) or attempt == 2:
                    record(f"Could not return to Run Window automatically: {exc}")
                    return
                stop.wait(0.5)

    def check_ready(self):
        if self.restarted:
            raise ActionWarning("Production restarted. Wait for the run to end, then click Confirm.")

    def on_confirm(self, context, guard, record, stop):
        pid = self.ui.redirect(guard, record)
        if pid and self.settings.click_setup_in_production_window and self.settings.return_to_run_after_awfc:
            self._start_awfc_watcher(pid, stop, record)
