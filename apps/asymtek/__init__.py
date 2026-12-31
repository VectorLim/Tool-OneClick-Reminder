"""Fluidmove log state belongs to the monitor thread. Navigation runs on the action worker."""
import math
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime

from automation import Automation, NavigationBlocked
from reminder.workflow import ActionWarning, FailureLimit
from .shifts import ShiftCounter

SCRIPT = "S932_Prompted Setup With Auto Flux Cal And Lookup Cam_V1"
L2_TEXT = ("Contact L2 to troubleshoot repeated DWV/FWM failures. "
           "<b>Suggest to down the tool for checking.</b><br>"
           "Automatic recovery is disabled for the rest of this shift.")


_WEIGHT = re.compile(r"coat grid inst?ruction (\d+) unit weight\s+is (not )?within specified limits\.?")


@dataclass
class Settings:
    draggable = True
    # Session-only permissions. The profile loader cannot supply these as JSON fields.
    preview_route = None
    preview_run_to_end = False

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
    shiftStart: str = "07:00"
    shiftHours: int = 12
    shiftFailureLimit: int = 2
    promptedSetupLimit: int = 2

    def __post_init__(self):
        for name in ("fwmFailureLimit", "shiftFailureLimit", "promptedSetupLimit", "shiftHours"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer.")
        if 24 % self.shiftHours:
            raise ValueError("shiftHours must divide 24 evenly.")
        if not isinstance(self.shiftStart, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", self.shiftStart):
            raise ValueError("shiftStart must use HH:MM in 24-hour time.")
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
        profile.steps.setdefault("l2", {
            "title": "L2 ASSISTANCE REQUIRED",
            "instruction": L2_TEXT,
        })
        log = profile.logFile
        if (log.contains is not None or log.readExisting or log.filePattern != "%Y%m%d.log"
                or profile.correlationField or log.fileRegex or log.pollIntervalMs > 250):
            raise ValueError("Asymtek requires new lines from %Y%m%d.log, no filters and 100–250 ms polling.")

    def configure_preview(self, profile, outcome, click_awfc, click_run_to_end):
        if outcome != "log" and ((click_awfc and (outcome or click_run_to_end))
                                  or (click_run_to_end and outcome == "success")):
            raise ValueError("Do not combine a simulated outcome with a real calibration or incompatible action.")
        if click_run_to_end and outcome != "log":
            outcome = "failure"
        if not self.click_setup_in_production_window and outcome != "success":
            raise ValueError("Setup navigation is disabled in this profile.")
        self.preview_route = outcome or ("calibrate" if click_awfc else "setup")
        self.preview_run_to_end = click_run_to_end
        self.auto_start_awfc = click_awfc
        if outcome == "log":
            profile.title = "PREVIEW - " + profile.title
            profile.steps["l2"].title = "PREVIEW - L2 REQUIRED"
            awfc = "real start enabled" if click_awfc else "navigation only"
            run = "asks before starting" if click_run_to_end else "manual"
            profile.instructions[0] += f"<br>AWFC: {awfc}. Run to End: {run}."
            self.return_to_run_after_awfc = False
            return
        if outcome == "success":
            profile.title = "AWFC SUCCESS PREVIEW"
            text = "Test Run then Run Production from the Production Window. Go will not be pressed."
        elif outcome == "failure":
            profile.title = "AWFC FAILURE PREVIEW"
            text = "Open Prompted Setup. Verify Fluidmove script auto-start is off before confirming."
        elif click_awfc:
            text = "Start real Auto Flux Flowrate Calibration. Confirm only when the tool is ready."
        else:
            text = "Open AWFC Setup without starting calibration."
        if click_run_to_end:
            text += " Run to End will require a separate confirmation."
        profile.instructions = [text]

    def detector(self, audit=None):
        from .fluidmove import Fluidmove
        return Detector(self, Fluidmove(self), audit)

    def related(self, current, pending):
        if self.click_setup_in_production_window and current.correlation in ("DWV", "FWM"):
            return {other.key: (other.correlation, other.count) for other in pending
                    if other.correlation in ("DWV", "FWM")}
        return {}


@dataclass
class FwmAbort:
    frame: tuple = None
    dispatched: bool = False
    pressed: bool = False
    notice_until: float = 0
    notice_dispatched: bool = False
    acknowledged: bool = False
    ended: bool = False


class Detector(Automation):
    def __init__(self, settings, ui, audit=None):
        super().__init__(settings, ui)
        self.shift = ShiftCounter(settings, audit)
        self.armed = self.ignored = self.run_active = False
        self.last = {}
        self._recovery = None
        self._dwv_reported = False
        self._reset_fwm()
        self._cancel_watch = threading.Event()
        self._watch_lock = threading.Lock()
        self._phase = None
        self._next_frame_check = 0
        self._frame_clear = False

    def start(self):
        self.run_active = self.armed = self.ui.normal_run()

    def log_replaced(self):
        self._reset_fwm()
        if self._recovery:
            self._recovery.notice_until = 0
        self._cancel_watch.set()

    def match(self, line):
        failure = self.consume(line)
        if failure:
            if self.shift.record(failure):
                self._cancel_watch.set()
                return {"Correlation": "L2", "Failure": failure, "ReminderOnly": "l2",
                        "ShiftCounts": self.shift.summary}
            fields = {"Correlation": failure, "Failure": failure, "ShiftCounts": self.shift.summary}
            if self.settings.click_setup_in_production_window and self.shift.direct():
                fields["Recovery"] = "Prompted Setup"
            return fields

    def _reset_fwm(self, instruction=None):
        # Replacing the streak also invalidates any queued Abort for the old one.
        self._instruction = instruction
        self._fwm = FailureLimit(self.settings.fwmFailureLimit)
        self._abort = None
        self._terminal_fwm = False

    def take_action(self):
        if self.settings.preview_route == "log" or not self.caught_up.is_set():
            return None
        recovery = self._recovery
        if (recovery and not recovery.notice_dispatched and not recovery.acknowledged
                and not recovery.ended and recovery.notice_until > time.monotonic()):
            recovery.notice_dispatched = True
            return lambda stop, audit: self._dismiss_abort(recovery, stop, audit)
        request = self._abort
        if not request or request.pressed or request.dispatched or self.shift.locked():
            return None
        request.dispatched = True

        def abort_fwm(stop, audit):
            def guard():
                if (stop.is_set() or not self.caught_up.wait(.5) or stop.is_set()
                        or self._abort is not request or request.pressed or not self.run_active
                        or not self.armed or self.ignored or self.shift.locked()):
                    raise NavigationBlocked("FWM Abort cancelled because production or monitoring changed.")

            try:
                # Allow Fluidmove to finish a terminal failure and flush the run end.
                if stop.wait(.5):
                    return
                self.caught_up.clear()  # Require a new complete poll before moving the pointer.
                guard()
                audit.write(f"FWM | {self.settings.fwmFailureLimit} consecutive misses. Checking Abort.")
                request.frame = self.ui.abort_fwm(guard)
                audit.write("FWM | Clicked Abort 1793 once. Waiting for Fluidmove.")
            except (ActionWarning, OSError, RuntimeError) as exc:
                audit.write(f"FWM | Automatic Abort not confirmed. Check Fluidmove. {exc}", "WARN")

        return abort_fwm

    def _dismiss_abort(self, request, stop, audit):
        def guard():
            if (not self.caught_up.wait(.5) or stop.is_set() or self._recovery is not request
                    or request.acknowledged or request.ended or self.shift.locked()
                    or time.monotonic() >= request.notice_until):
                raise NavigationBlocked("Abort acknowledgement expired or run changed.")

        try:
            while not stop.wait(.1):
                guard()
                run = request.frame or self.ui.frame(check_dialog=False)
                if run and run[1] == "Run" and self.ui.acknowledge_abort(run, guard):
                    audit.write("FWM | Clicked OK on verified Run Aborted notice 30002.")
                    return
        except (ActionWarning, OSError, RuntimeError) as exc:
            if not (request.acknowledged or request.ended or stop.is_set()):
                audit.write(f"FWM | Check Abort notice manually. {exc}", "WARN")

    def consume(self, line):
        parts = line.split(",", 3)
        event = parts[2].strip().casefold() if len(parts) >= 3 else ""
        detail = parts[3].strip().casefold() if len(parts) == 4 else ""
        aborted = event == "fluidmove errors" and detail.rstrip(".") == "run aborted"
        ended = event == "production run ended" or aborted
        conveyor_start = event == "e116 task change" and detail in (
            "conveyor waiting for board (production)", "conveyor received board (production)")
        if event == "abort pressed" and self._abort:
            self._abort.pressed = True
        if ended and self._abort and self._abort.pressed:
            if aborted:
                self._abort.notice_until = time.monotonic() + 5
            self._recovery = self._abort
        if self._recovery:
            if event == "fluidmove message acknowledged":
                self._recovery.acknowledged = True
            elif event == "production run ended":
                self._recovery.ended = True
            elif conveyor_start or event in ("go pressed", "run started", "current program"):
                self._recovery = None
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
        elif conveyor_start:
            self._reset_fwm()
            self._cancel_watch.set()
            self.run_active = self.armed = True
        elif event == "run started":
            self._reset_fwm()
            self._cancel_watch.set()
            self.run_active = True
        elif ended:
            self.armed = False
            # The Abort notice precedes actual run termination on Fluidmove.
            self.run_active = bool(self._recovery and not self._recovery.ended)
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
                    if self._fwm.fail():
                        if self.shift.locked():
                            self._terminal_fwm = True
                            return "FWM"
                        self._abort = FwmAbort()
                    return
            # Commit at this line. Later events in this same read cannot revoke the match.
            for kind, pattern in self.settings.patterns:
                if pattern.search(line):
                    if kind == "FWM":
                        if self._terminal_fwm and self._fwm.reached and self.shift.locked():
                            return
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
        if not self.settings.awfc_failure and self._phase not in ("opening", "prompted", "complete"):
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
            if self.settings.awfc_failure and self.settings.awfc_failure.search(line):
                self._phase = "failed"
                return True
        return False

    def _open_prompted_setup(self, pid, guard, record):
        prompted = self.ui.open_prompted_setup(pid, guard, record)
        self.shift.record("Prompted Setup")
        return prompted

    def _start_awfc_watcher(self, pid, cancel, stop, record, prompted=None):
        thread = threading.Thread(
            target=self._watch_awfc_and_return,
            args=(pid, cancel, stop, record, prompted),
            name="awfc-return",
            daemon=True,
        )
        thread.start()
        return thread

    def _wait_for_awfc(self, pid, cancelled, stop, record):
        saw_progress = saw_results = False
        while not cancelled():
            dialogs = self.ui.dialogs(pid)
            if self.settings.preview_route == "log":
                # Only an injected failure can drive this route. Never infer success from live dialogs.
                if not dialogs and self._phase == "failed":
                    self.ui.preview_start(pid)
                    return "failed"
                stop.wait(.15)
                continue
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

    def _watch_awfc_and_return(self, pid, cancel, stop, record, prompted=None):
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

        record("Watching for Prompted Setup completion." if prompted else "Watching for AWFC completion.")
        try:
            outcome = "prompted" if prompted else self._wait_for_awfc(pid, cancelled, stop, record)
            if not outcome:
                return
            guard()
            if outcome == "failed":
                with self._watch_lock:
                    if cancelled() or self._phase != "failed":
                        return
                    self._phase = "opening"
                record("AWFC failure summary observed and calibration dialogs cleared.")
                prompted = self._open_prompted_setup(pid, recovery_guard, record)
            if prompted:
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
        route = self.settings.preview_route
        if route and route != "log":
            guard()
            frame = self.ui.preview_start()
            record(f"Machine preview: {route}. Run to End opt-in: {self.settings.preview_run_to_end}.")
            if route == "success":
                if frame[1] != "Production":
                    raise NavigationBlocked("Open Production Window to test the return to Run.")
                self.ui.return_to_run(frame[2], guard, record)
                return
            if route == "failure":
                self.ui.open_prompted_setup(frame[2], guard, record)
                return
            self.ui.redirect(guard, record, frame[2])
            return
        if self.shift.locked():
            record("L2 assistance required. No further recovery this shift.")
            return
        preview_pid = None
        if route == "log":
            guard()
            preview_pid = self.ui.preview_start()[2]
        recovery = self._recovery
        direct = self.settings.click_setup_in_production_window and self.shift.direct()
        with self._watch_lock:
            self._cancel_watch.set()
            self._cancel_watch = cancel = threading.Event()
            self._script_loaded = False
            self._phase = "opening" if direct else "awfc" if self.settings.awfc_failure else None
        try:
            if direct:
                def recovery_guard():
                    guard()
                    if (cancel.is_set() or self._phase != "opening"
                            or self._recovery is not recovery or (recovery and not recovery.ended)):
                        raise NavigationBlocked("Recovery changed. Check Fluidmove.")

                recovery_guard()
                pid = recovery.frame[2] if recovery and recovery.frame else preview_pid
                prompted = self._open_prompted_setup(pid, recovery_guard, record)
                self._recovery = None
                self._start_awfc_watcher(prompted[2], cancel, stop, record, prompted)
                return
            if preview_pid:
                pid = self.ui.redirect(guard, record, preview_pid)
            elif recovery and recovery.frame:
                pid = self.ui.redirect(guard, record, recovery.frame[2])
            else:
                pid = self.ui.redirect(guard, record)
            self._recovery = None
        except Exception:
            cancel.set()
            raise
        if (pid and self.settings.click_setup_in_production_window
                and (self.settings.return_to_run_after_awfc or self.settings.awfc_failure)):
            self._start_awfc_watcher(pid, cancel, stop, record)
        else:
            cancel.set()
