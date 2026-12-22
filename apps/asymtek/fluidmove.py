"""Fluidmove production checks and permitted AWFC navigation."""
from automation.windows import BM_GETCHECK, Navigation
from reminder.workflow import ActionWarning

MODAL = "Please click OK on the Fluidmove error dialog first, then click Confirm"


class Fluidmove(Navigation):
    application = "Fluidmove"
    pages = {"Run": "- Run Window", "Production": "- Production Window"}
    modal_warning = MODAL
    allowed_buttons = {("Run", "return"), ("Production", "setup"),
                       ("Production", "run"), ("Production", "runProduction")}

    def normal_run(self):
        try:
            frame = self.frame(check_dialog=False)
            if not frame or frame[1] != "Run":
                return False
            program = self.control(frame, "runProgram", "Static")
            wet = self.control(frame, "wet")
            conveyor = self.control(frame, "useConveyor")
            if not (program and wet and conveyor):
                return False
            text = program.window_text().strip()
            if not text or self.settings.ignored(text):
                return False
            return all(button.send_message_timeout(BM_GETCHECK) == 1 for button in (wet, conveyor))
        except (RuntimeError, OSError) as exc:
            raise ActionWarning("Cannot inspect Fluidmove. Waiting for production log events.") from exc

    def setup_visible(self, frame):
        return bool(self.control(frame, "setupList", "ListBox") and self.control(frame, "setupScripts"))

    def run_menu_visible(self, frame):
        return bool(self.control(frame, "runProduction"))

    def _already_reached(self, current, role):
        if not current:
            return False
        page = current[1]
        if role == "return":
            return page == "Production"
        if role == "setup":
            return page == "Production" and self.setup_visible(current)
        if role == "run":
            return page == "Run" or (page == "Production" and self.run_menu_visible(current))
        return role == "runProduction" and page == "Run"

    def start_awfc(self, frame, guard, record):
        if frame[1] != "Production":
            raise ActionWarning("Unexpected AWFC start request.")
        self.double_click_item(frame, "setupList", "Setup", "Auto Flux Flowrate Calibration", guard)
        record("Started Auto Flux Flowrate Calibration from Setup list 1167.")

    def redirect(self, guard, record):
        try:
            return self._redirect(guard, record)
        except (RuntimeError, OSError) as exc:
            raise ActionWarning("Fluidmove changed or is unavailable. Check the screen and click Confirm.") from exc

    def _redirect(self, guard, record):
        frame = self.frame()
        if not frame:
            raise ActionWarning("Open one Fluidmove Run or Production Window, then click Confirm.")
        guard()
        # The operator may have navigated manually during the fresh log poll.
        pid = frame[2]
        frame = self.frame(pid)
        if not frame:
            raise ActionWarning("Fluidmove changed. Check the screen and click Confirm.")
        if frame[1] == "Run":
            if self.click(frame, "return", guard):
                record("Clicked Return 1797")
            frame = self.wait_for(pid, 5, guard, lambda f: f[1] == "Production", "Production Window")
        if self.setup_visible(frame):
            record("AWFC Setup already open. No further clicks.")
        elif not self.settings.click_setup_in_production_window:
            record("Production Window reached. Setup navigation disabled.")
            return None
        else:
            if self.click(frame, "setup", guard):
                record("Clicked Setup 1241")
            frame = self.wait_for(pid, 2, guard, lambda f: self._already_reached(f, "setup"), "Setup")
            if not self.settings.auto_start_awfc:
                record("Redirected operator to Production Window -> Setup (AWFC page). Auto-start disabled per config.")
        if self.settings.auto_start_awfc:
            self.start_awfc(frame, guard, record)
        return pid

    def return_to_run(self, pid, guard, record):
        try:
            self._return_to_run(pid, guard, record)
        except (RuntimeError, OSError) as exc:
            raise ActionWarning("Fluidmove changed or is unavailable while returning to Run Window.") from exc

    def _return_to_run(self, pid, guard, record):
        guard()
        frame = self.frame(pid)
        if not frame:
            raise ActionWarning("Fluidmove window not found while returning to Run Window.")
        if not self._already_reached(frame, "run"):
            if self.click(frame, "run", guard):
                record("Clicked Run 1239")
            frame = self.wait_for(pid, 2, guard, lambda f: self._already_reached(f, "run"), "Run menu")
        if frame[1] == "Run":
            record("Run Window already open. No further clicks.")
            return
        if self.click(frame, "runProduction", guard):
            record("Clicked Run Production 1228")
        self.wait_for(pid, 5, guard, lambda f: f[1] == "Run", "Run Window")
        record("Returned to Run Window after AWFC. Stopped without clicking Go.")
