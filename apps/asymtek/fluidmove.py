"""Fluidmove production checks and permitted AWFC navigation."""
import ctypes

from automation import NavigationBlocked
from automation.visual import visible_strip
from automation.windows import BM_GETCHECK, LB_GETCOUNT, LB_GETTOPINDEX, Navigation
from reminder.workflow import ActionWarning
from . import SCRIPT

MODAL = "Please click OK on the Fluidmove error dialog first, then click Confirm"
RUN_SCRIPT = "Run Script"
PROMPTED = "Asymtek Fluidmove - Prompted Setup"
ABORT_NOTICE = "FLUIDMOVE Message: 30002"


def _caption(control):
    # Child captions from another process need WM_GETTEXT, as in dump_awfc.
    buf = ctypes.create_unicode_buffer(256)
    control.send_message_timeout(0x000D, len(buf), ctypes.addressof(buf))
    return buf.value.strip()


# Green pixels in Fluidmove's 18 x 18 completed-task bitmap (321).
# The pending bitmap (322) has only a grey box.
_CHECK = (
    "             #",
    "            ##",
    "           ###",
    "          ####",
    "         ####",
    "        ####",
    "       ####",
    "#     ####",
    "##   ####",
    "### ####",
    "#######",
    " #####",
    "  ###",
    "   #",
)
_CHECK_PIXELS = {(x, y) for y, line in enumerate(_CHECK) for x, char in enumerate(line) if char == "#"}


def _checked_rows(box):
    width = 40
    count = box.send_message_timeout(LB_GETCOUNT)
    if count <= 0 or box.send_message_timeout(LB_GETTOPINDEX) != 0:
        return False
    pixels = visible_strip(box, width)
    if count * 18 * width * 4 > len(pixels):
        return False
    previous = 0
    for index in range(count):
        row = box.item_rect(index)
        if row.top < previous or row.bottom - row.top < 18 or row.bottom * width * 4 > len(pixels):
            return False
        previous = row.bottom
        strip = pixels[row.top * width * 4:row.bottom * width * 4]
        green = {(i % width, i // width) for i in range(len(strip) // 4)
                 if strip[4*i:4*i+3] == b"\x00\x80\x00"}
        if not green:
            return False
        left = min(x for x, _ in green)
        top = min(y for _, y in green)
        if {(x - left, y - top) for x, y in green} != _CHECK_PIXELS:
            return False
    return True


class Fluidmove(Navigation):
    application = "Fluidmove"
    pages = {"Run": "- Run Window", "Production": "- Production Window"}
    dialog_parents = {RUN_SCRIPT: "Production", PROMPTED: "Production", ABORT_NOTICE: "Run"}
    modal_warning = MODAL
    allowed_buttons = {("Run", "abort"), (ABORT_NOTICE, "abortOK"), ("Run", "return"), ("Production", "setup"),
                       ("Production", "setupScripts"), (RUN_SCRIPT, "promptedSetup"),
                       (PROMPTED, "setupExit"), ("Production", "run"), ("Production", "runProduction")}

    def __init__(self, settings):
        super().__init__(settings)
        self.ids = dict(self.ids, stop=1792, abort=1793, abortOK=1, go=1790)
        if settings.preview_run_to_end:
            self.ids["runToEnd"] = 2512
            self.allowed_buttons = self.allowed_buttons | {(PROMPTED, "runToEnd")}

    def preview_start(self, pid=None):
        frame = self.frame(pid)
        if not frame:
            raise NavigationBlocked("Open one unobstructed Fluidmove window for preview.")
        if frame[1] == "Run":
            go, stop = self.control(frame, "go"), self.control(frame, "stop")
            if not go or not go.is_enabled() or not stop or stop.is_enabled():
                raise NavigationBlocked("Cannot verify an idle Run Window. Check Fluidmove before preview.")
        return frame

    def abort_fwm(self, guard):
        frame = self.frame()

        def verify():
            guard()
            if not frame or frame[1] != "Run" or self.frame() != frame or not self.normal_run(frame):
                raise NavigationBlocked("Cannot verify wet conveyor production.")
            go = self.control(frame, "go")
            if not go or go.is_enabled():
                raise NavigationBlocked("Cannot verify that production is running.")

        verify()
        self.click(frame, "abort", verify)
        return frame

    def acknowledge_abort(self, run, guard):
        notice = self.frame(run[2], dialog=ABORT_NOTICE)
        if not notice:
            return False

        def verify():
            guard()
            dialog, _, pid = notice
            if self.frame(pid, dialog=ABORT_NOTICE) != notice or dialog.owner() != run[0].hwnd:
                raise NavigationBlocked("Abort notice changed.")
            buttons = [b for b in dialog.descendants(class_name="Button") if b.is_visible()]
            labels = [_caption(s) for s in dialog.descendants(class_name="Static") if s.is_visible()]
            if (len(buttons) != 1 or buttons[0].control_id() != 1 or buttons[0].process_id() != pid
                    or _caption(buttons[0]).casefold() not in ("&ok", "ok")
                    or [label for label in labels if label] != ["Run Aborted."]):
                raise NavigationBlocked("Unexpected Abort message or buttons. Review Fluidmove manually.")

        verify()
        return self.click(notice, "abortOK", verify)

    def normal_run(self, frame=None):
        try:
            frame = frame or self.frame(check_dialog=False)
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

    def redirect(self, guard, record, pid=None):
        try:
            frame = self._open_setup(guard, record, pid)
            if not frame:
                return None
            if self.settings.auto_start_awfc:
                self.start_awfc(frame, guard, record)
            return frame[2]
        except (RuntimeError, OSError) as exc:
            raise ActionWarning("Fluidmove changed or is unavailable. Check the screen and click Confirm.") from exc

    def _open_setup(self, guard, record, pid=None):
        frame = self.frame(pid)
        if not frame:
            raise ActionWarning("Open one Fluidmove Run or Production Window, then click Confirm.")
        guard()
        # The operator may have navigated manually during the fresh log poll.
        pid = frame[2]
        frame = self.frame(pid)
        if not frame:
            raise ActionWarning("Fluidmove changed. Check the screen and click Confirm.")
        if frame[1] == "Run":
            def preview_guard():
                guard()
                self.preview_start(pid)

            if self.click(frame, "return", preview_guard if self.settings.preview_route else guard):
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
        return frame

    def open_prompted_setup(self, pid, guard, record):
        try:
            frame = self._open_setup(guard, record, pid)
            if not frame or not self.settings.click_setup_in_production_window:
                raise NavigationBlocked("Setup navigation is disabled.")
            self.click(frame, "setupScripts", guard)
            record("Clicked Setup Scripts 30056.")
            script = self.wait_for(pid, 5, guard, lambda f: self.control(f, "promptedSetup"),
                                   RUN_SCRIPT, dialog=RUN_SCRIPT)
            self.click(script, "promptedSetup", guard)
            record("Clicked Prompted Setup 2553.")
            prompted = self.wait_for(pid, 5, guard, lambda f: self.control(f, "taskList", "ListBox"),
                                     PROMPTED, dialog=PROMPTED)
            name = self.control(prompted, "scriptName", "Static")
            if not name or name.window_text().strip() != SCRIPT:
                raise NavigationBlocked("Unexpected Prompted Setup script. Check Fluidmove manually.")
            if self.settings.preview_run_to_end:
                self._preview_run_to_end(prompted, guard, record)
            else:
                record("Prompted Setup verified. Operator controls Run to End.")
            return prompted
        except (RuntimeError, OSError) as exc:
            raise NavigationBlocked("Cannot verify Prompted Setup. Check Fluidmove manually.") from exc

    def _preview_run_to_end(self, prompted, guard, record):
        def verify():
            guard()
            if self.frame(prompted[2], dialog=PROMPTED) != prompted:
                raise NavigationBlocked("Prompted Setup changed before Run to End.")
            name = self.control(prompted, "scriptName", "Static")
            tasks = self.control(prompted, "taskList", "ListBox")
            button = self.control(prompted, "runToEnd")
            if not (name and name.window_text().strip() == SCRIPT and tasks and tasks.is_enabled()
                    and tasks.send_message_timeout(LB_GETCOUNT) > 0 and button and button.is_enabled()
                    and button.window_text() == "&Run to End"):
                raise NavigationBlocked("Cannot verify Run to End. Check the script and tasks.")

        verify()
        answer = ctypes.windll.user32.MessageBoxW(
            None, "Run to End starts the real setup script. Review the Fluidmove instructions, "
            "check the air-cap tubing and confirm the machine is ready. Start now?",
            "OneClick preview - Run to End", 0x10000 | 0x100 | 0x30 | 0x04)
        if answer != 6:  # IDYES, default No
            record("Run to End cancelled by operator.")
            return
        verify()
        self.click(prompted, "runToEnd", verify)
        record("Preview clicked Run to End 2512 after operator confirmation.")

    def exit_completed_setup(self, prompted, guard, record):
        def ready():
            if self.frame(prompted[2], dialog=PROMPTED) != prompted or not prompted[0].has_focus():
                return False
            name = self.control(prompted, "scriptName", "Static")
            tasks = self.control(prompted, "taskList", "ListBox")
            button = self.control(prompted, "setupExit")
            return (name and name.window_text().strip() == SCRIPT and button and button.is_enabled()
                    and button.window_text() == "E&xit" and tasks and tasks.is_enabled() and _checked_rows(tasks))

        def verify():
            guard()
            if not ready():
                raise NavigationBlocked("Prompted Setup changed before Exit.")

        try:
            if not ready():
                return False
            if self.click(prompted, "setupExit", verify):
                record("All Prompted Setup tasks checked. Clicked Exit. Waiting for logged completion.")
                return True
            return False
        except (OSError, RuntimeError) as exc:
            raise NavigationBlocked("Cannot verify completed tasks. Check Prompted Setup manually.") from exc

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
        record("Returned to Run Window. Stopped without clicking Go.")
