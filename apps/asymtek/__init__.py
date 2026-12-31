"""Fluidmove log state belongs to the monitor thread. Navigation runs on the action worker."""
import math
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime

from automation import Automation, NavigationBlocked
from reminder.workflow import ActionWarning, FailureLimit

SCRIPT = "S932_Prompted Setup With Auto Flux Cal And Lookup Cam_V1"


def failure_limit(profile):
    # Only a single integer YAML entry is supported on the legacy x86 build.
    path = profile.with_suffix(".yaml")
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return 3
    entries = [line.split("#", 1)[0].strip() for line in lines]
    match = re.fullmatch(r"fwmFailureLimit: +([1-9][0-9]*)", "\n".join(filter(None, entries)))
    if not match:
        raise ValueError(f"{path.name} requires one positive integer fwmFailureLimit.")
    return int(match[1])


_WEIGHT = re.compile(r"coat grid inst?ruction (\d+) unit weight\s+is (not )?within specified limits\.?")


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
    awfcFailRegex: str = ""
    fwmFailureLimit: int = 3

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
        self.awfc_failure = self._optional_pattern(self.awfcFailRegex)
        ids = self.controlIds
        if isinstance(ids, dict):
            ids.setdefault("promptedSetup", 2553)
            ids.setdefault("taskList", 2511)
            ids.setdefault("scriptName", 2510)
            ids.setdefault("setupExit", 1)
        if (not isinstance(ids, dict) or set(ids) != {"runProgram", "wet", "useConveyor", "return",
                                                     "setup", "setupList", "setupScripts", "run", "runProduction",
                                                     "promptedSetup", "taskList", "scriptName", "setupExit"}
                or any(type(v) is not int or v <= 0 for v in ids.values())
                or len(set(ids.values())) != len(ids)
                or ids["return"] != 1797 or ids["setup"] != 1241
                or ids["setupScripts"] != 30056 or ids["promptedSetup"] != 2553 or ids["taskList"] != 2511
                or ids["scriptName"] != 2510 or ids["setupExit"] != 1
                or ids["run"] != 1239 or ids["runProduction"] != 1228):
            raise ValueError("Invalid Fluidmove control IDs. Check the documented navigation buttons.")

    @staticmethod
    def _optional_pattern(value):
        if value == "":
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Expected a log pattern or an empty string.")
        try:
            pattern = re.compile(value, re.I)
        except re.error as exc:
            raise ValueError("Invalid AWFC failure log pattern.") from exc
        if pattern.search(""):
            raise ValueError("A log pattern cannot match an empty line.")
        return pattern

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
        self.armed = self.ignored = self.run_active = False
        self.last = {}
        self._dispatched = None
        self._dwv_reported = False
        self._reset_fwm()
        self._cancel_watch = threading.Event()
        self._watch_lock = threading.Lock()
        self._phase = None
        self._next_frame_check = 0
        self._frame_clear = False

    def start(self):
        self.run_active = self.armed = self.ui.normal_run()

    def match(self, line):
        failure = self.consume(line)
        if failure:
            return {"Correlation": failure, "Failure": failure}

    def _reset_fwm(self, instruction=None):
        # Replacing the streak also invalidates any queued Stop for the old one.
        self._instruction = instruction
        self._fwm = FailureLimit(self.settings.fwmFailureLimit)
        self._terminal_fwm = False

    def take_action(self):
        streak = self._fwm
        if not streak.reached or streak is self._dispatched or not self.caught_up.is_set():
            return None
        self._dispatched = streak

        def stop_fwm(stop, audit):
            def guard():
                if (stop.is_set() or not self.caught_up.wait(.5) or stop.is_set()
                        or self._fwm is not streak or not self.run_active
                        or not self.armed or self.ignored):
                    raise NavigationBlocked("FWM stop cancelled because production or monitoring changed.")

            try:
                # Allow Fluidmove to finish a terminal failure and flush the run end.
                if stop.wait(.5):
                    return
                self.caught_up.clear()  # Require a new complete poll before moving the pointer.
                guard()
                audit.write(f"FWM | {self.settings.fwmFailureLimit} consecutive misses. Checking Stop.")
                self.ui.stop_fwm(guard)
                audit.write("FWM | Clicked Stop once. Waiting for run end or abort.")
            except (ActionWarning, OSError, RuntimeError) as exc:
                audit.write(f"FWM | Automatic Stop not confirmed. Check Fluidmove. {exc}", "WARN")

        return stop_fwm

    def consume(self, line):
        parts = line.split(",", 3)
        event = parts[2].strip().casefold() if len(parts) >= 3 else ""
        detail = parts[3].strip().casefold() if len(parts) == 4 else ""
        ended = event == "production run ended" or (event == "fluidmove errors" and detail.rstrip(".") == "run aborted")
        reached_limit = self._fwm.reached and not self._terminal_fwm
        if ended or event in ("current program", "go pressed", "prompted setup script loaded"):
            self._reset_fwm()
            self._dwv_reported = False
        if event == "current program":
            self.ignored = self.settings.ignored(detail)
        elif event == "go pressed":
            self._cancel_watch.set()
            self.run_active = True
            self.armed = detail.rstrip(".") == "wet run; use conveyor"
        elif event == "e116 task change" and detail in (
                "conveyor waiting for board (production)", "conveyor received board (production)"):
            self._reset_fwm()
            self._cancel_watch.set()
            self.run_active = self.armed = True
        elif event == "run started":
            self._reset_fwm()
            self._cancel_watch.set()
            self.run_active = True
        elif ended:
            self.armed = self.run_active = False
            if reached_limit:
                return "FWM"
        elif event == "prompted setup script loaded":
            self.armed = False
            # Other scripts (including syringe change) can run the same calibration.
            with self._watch_lock:
                if (self._phase in ("opening", "prompted") and not self._script_loaded
                        and detail == (SCRIPT + ".pss").casefold()):
                    self._script_loaded = True
                elif self._phase:
                    self._cancel_watch.set()
        elif self._calibration_signal(line, event, detail, len(parts)):
            return
        elif self.armed and not self.ignored:
            if event == "dispense weight verification":
                if detail.startswith("start"):
                    self._dwv_reported = False
                elif detail.startswith("result=") and self._dwv_reported:
                    # Acknowledging the native error can take minutes.
                    self._dwv_reported = False
                    return
            if event == "flux flowrate calibration":
                if detail.startswith(("calculating coat grid ", "calibrating coat grid ", "flux calibration succeeded")):
                    self._reset_fwm()
                weight = _WEIGHT.fullmatch(detail)
                if weight:
                    if not weight[2]:
                        self._reset_fwm()
                        return
                    if self._instruction != weight[1]:
                        self._reset_fwm(weight[1])
                    self._fwm.fail()
                    return
            # Commit at this line. Later events in this same read cannot revoke the match.
            for kind, pattern in self.settings.patterns:
                if pattern.search(line):
                    if kind == "FWM":
                        # The pressure fault and following summary describe the same attempt.
                        self._terminal_fwm = True
                    if kind == "DWV":
                        self._dwv_reported = True
                    try:
                        stamp = datetime.fromisoformat("T".join(parts[:2]))
                    except ValueError:
                        stamp = datetime.now()
                    if kind in self.last:
                        elapsed = (stamp - self.last[kind]).total_seconds()
                        if 0 <= elapsed < self.settings.dedupCooldownSeconds:
                            return
                    self.last[kind] = stamp
                    return kind

    def _calibration_signal(self, line, event, detail, field_count):
        if not self.settings.awfc_failure:
            return False
        with self._watch_lock:
            if self._cancel_watch.is_set() or not self._phase:
                return False
            if event == "prompted setup finished" and self._phase in ("prompted", "complete"):
                # Aborted runs append a fourth field, "Not All Tasks Performed".
                if field_count == 3 and self._script_loaded:
                    self._phase = "complete"
                else:
                    self._cancel_watch.set()
                return True
            if event != "flux flowrate calibration" or self._phase not in ("awfc", "failed", "opening"):
                return False
            if detail.startswith("the flux flowrate calibration procedure was aborted by the operator"):
                self._cancel_watch.set()
                return True
            if detail.startswith(("calibrating coat grid instruction ", "flux calibration succeeded.")):
                self._phase = "awfc"
                return True
            if self.settings.awfc_failure.search(line):
                self._phase = "failed"
                return True
        return False

    def _start_awfc_watcher(self, pid, cancel, stop, record):
        thread = threading.Thread(
            target=self._watch_awfc_and_return,
            args=(pid, cancel, stop, record),
            name="awfc-return",
            daemon=True,
        )
        thread.start()
        return thread

    def _wait_for_awfc(self, pid, cancelled, stop, record):
        saw_progress = saw_results = False
        while not cancelled():
            dialogs = self.ui.dialogs(pid)
            if "FLUX VALVE FLOWRATE CALIBRATION" in dialogs:
                saw_progress = True
            if "AUTO CALIBRATION RESULTS" in dialogs:
                saw_results = True
            if not dialogs and (saw_progress or saw_results or self._phase == "failed"):
                # A progress dialog can disappear just before the results dialog opens.
                if stop.wait(.3) or cancelled():
                    return None
                if saw_results:
                    return "success"
                dialogs = self.ui.dialogs(pid)
                if dialogs:
                    saw_results = "AUTO CALIBRATION RESULTS" in dialogs
                    saw_progress |= "FLUX VALVE FLOWRATE CALIBRATION" in dialogs
                    continue
                if saw_progress and self._phase == "failed":
                    return "failed"
                record("No verified AWFC outcome. Stopped without navigating.")
                return None
            stop.wait(.15)

    def _watch_awfc_and_return(self, pid, cancel, stop, record):
        def cancelled():
            return stop.is_set() or cancel.is_set() or self.run_active

        def guard():
            if self._phase in ("failed", "opening", "prompted", "complete") and not self.caught_up.wait(1):
                raise NavigationBlocked("Log monitoring is not current.")
            if cancelled():
                raise NavigationBlocked("Calibration navigation cancelled.")

        def recovery_guard():
            guard()
            if self._phase != "opening":
                raise NavigationBlocked("AWFC retried or changed. Recovery stopped.")

        record("Watching for AWFC completion.")
        try:
            outcome = self._wait_for_awfc(pid, cancelled, stop, record)
            if not outcome:
                return
            guard()
            if outcome == "failed":
                with self._watch_lock:
                    if cancelled() or self._phase != "failed":
                        return
                    self._phase = "opening"
                record("AWFC failure summary observed and calibration dialogs cleared.")
                prompted = self.ui.open_prompted_setup(pid, recovery_guard, record)
                if not self.settings.return_to_run_after_awfc:
                    record("Automatic return after Prompted Setup is disabled.")
                    return
                with self._watch_lock:
                    if cancelled() or self._phase != "opening":
                        return
                    self._phase = "prompted"
                if not self._wait_for_prompted_success(pid, prompted, guard, cancelled, stop, record):
                    return
            if self.settings.return_to_run_after_awfc:
                self._return_after_calibration(pid, guard, cancelled, stop, record)
        except ActionWarning as exc:
            record(f"Stopped watching for AWFC completion: {exc}")
        finally:
            cancel.set()

    def _wait_for_prompted_success(self, pid, prompted, guard, cancelled, stop, record):
        def exit_guard():
            guard()
            if self._phase != "prompted":
                raise NavigationBlocked("Prompted Setup already ended.")

        reported = False
        exited = False
        while not cancelled():
            dialogs = self.ui.dialogs(pid)
            if "FLUIDMOVE MESSAGE: 30487" in dialogs:
                record("Prompted Setup tasks incomplete. No automatic return.")
                return False
            if self._phase == "prompted" and self._script_loaded and not exited and dialogs == [prompted[1].upper()]:
                exited = self.ui.exit_completed_setup(prompted, exit_guard, record)
            if dialogs and self._phase == "complete" and not reported:
                record("Prompted Setup success logged. Waiting for operator to close remaining dialogs.")
                reported = True
            if not dialogs:
                # Allow the final log write to reach the monitor. Closing alone can be an abort.
                if stop.wait(.5) or cancelled():
                    return False
                if self._phase != "complete":
                    record("Prompted Setup closed without verified success. No automatic return.")
                    return False
                return True
            stop.wait(.15)
        return False

    def _return_after_calibration(self, pid, guard, cancelled, stop, record):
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

    def reminder_ready(self):
        # The UI ticks more often than the log reader. Inspect only pending reminders.
        now = time.monotonic()
        if self.run_active:
            self._next_frame_check = 0
            return False
        if now >= self._next_frame_check:
            self._next_frame_check = now + .2
            try:
                self._frame_clear = bool(self.ui.frame())
            except (ActionWarning, OSError, RuntimeError):
                self._frame_clear = False
        return self._frame_clear and not self.run_active

    def check_ready(self):
        if self.run_active:
            raise ActionWarning("Production is active or restarted. Wait for the run to end, then click Confirm.")

    def on_confirm(self, context, guard, record, stop):
        with self._watch_lock:
            self._cancel_watch.set()
            self._cancel_watch = cancel = threading.Event()
            self._script_loaded = False
            self._phase = "awfc" if self.settings.awfc_failure else None
        try:
            pid = self.ui.redirect(guard, record)
        except Exception:
            cancel.set()
            raise
        if (pid and self.settings.click_setup_in_production_window
                and (self.settings.return_to_run_after_awfc or self.settings.awfc_failure)):
            self._start_awfc_watcher(pid, cancel, stop, record)
        else:
            cancel.set()
