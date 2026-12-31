import ctypes
import json
import tempfile
import threading
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch, call

from apps.asymtek import Detector
from automation import NavigationBlocked
from automation.accessibility import list_labels
from automation.windows import SW_RESTORE, _Window, _user32
from reminder.__main__ import Application, workflow
from reminder.audit import Audit
from reminder.config import read_profile
from apps.asymtek.fluidmove import ABORT_NOTICE, Fluidmove, MODAL
from reminder.incidents import Incidents
from reminder.monitor import Reader
from reminder.workflow import ActionWarning
from reminder.workflow import END as WORKFLOW_END


PROFILE = Path("apps/asymtek/asymtek-awfc.json")
GO = "GO pressed, Wet run; Use conveyor."
END = "Production Run Ended"
CAL = "Flux Flowrate Calibration,"
MISS = CAL + "Coat Grid instruction 1 unit weight is not within specified limits."
PASS = CAL + "Coat Grid instruction 1 unit weight  is within specified limits."
PRESSURE = CAL + "The calculated fluid pressure of 282.32 psi exceeds the specified acceptable range of 10.00 to 60.00."
FWM = CAL + "The unit weight calibration for coat grid instruction 1 failed."
DWV = "Fluidmove Errors,The specified target dispense weight range has been exceeded."


def line(event, stamp="23:10:32"):
    return f"2026-12-07,{stamp},{event}\r\n"


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.profile = read_profile(PROFILE)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.profile.logFile.directory = folder.name
        self.today = datetime.now()
        self.path = Path(folder.name) / self.today.strftime("%Y%m%d.log")
        self.ui = Mock()
        self.ui.normal_run.return_value = False
        self.detector = Detector(self.profile.app, self.ui)
        self.reader = Reader(self.profile.logFile, self.detector)
        self.queue = Incidents(self.profile)

    def poll(self):
        self.reader.poll(self.queue.receive)

    def test_failure_committed_before_end_in_one_poll(self):
        self.path.write_bytes((line(GO) + line(DWV)).encode())
        self.poll()
        self.assertFalse(self.queue.pending)
        with self.path.open("ab") as stream:
            stream.write((line(GO) + line(PRESSURE) + line(FWM) + line(END, "23:10:33") + line(DWV)).encode())
        self.poll()
        self.assertEqual([(i.title, i.count) for i in self.queue.pending], [("FWM FAILED", 1)])
        self.assertFalse(self.detector.armed)
        self.ui.normal_run.assert_called_once()

    def test_mid_lot_dwv_and_rollover(self):
        self.ui.normal_run.return_value = True
        with self.assertRaises(FileNotFoundError):
            self.poll()
        self.path.write_bytes((line(DWV) + "  Target: 9.700, Dispensed: 6.530\r\n").encode())
        self.poll()
        tomorrow = self.today + timedelta(days=1)
        self.path.with_name(tomorrow.strftime("%Y%m%d.log")).write_bytes(line(FWM).encode())
        with patch("reminder.monitor.datetime", wraps=datetime) as clock:
            clock.now.return_value = tomorrow
            self.poll()
        self.assertEqual([i.title for i in self.queue.pending], ["DWV FAILED", "FWM FAILED"])
        self.ui.normal_run.assert_called_once()

    def test_same_day_replacement_and_truncation_cannot_replay_abort(self):
        self.path.touch()
        self.poll()
        with self.path.open("ab") as stream:
            stream.write((line(GO) + line(MISS) * 2).encode())
        self.poll()
        replacement = self.path.with_suffix(".new")
        replacement.write_bytes((line(GO) + line(MISS) * 5).encode())
        replacement.replace(self.path)
        self.poll()
        self.detector.caught_up.set()
        self.assertIsNone(self.detector.take_action())
        with self.path.open("ab") as stream:
            stream.write(line(MISS).encode())
        self.poll()
        self.assertIsNone(self.detector.take_action())
        self.path.write_bytes((line(GO) + line(MISS) * 3).encode())
        self.poll()
        self.assertIsNone(self.detector.take_action())
        with self.path.open("ab") as stream:
            stream.write((line(MISS) * 3).encode())
        self.poll()
        self.assertTrue(callable(self.detector.take_action()))

    def test_abort_once_at_limit_then_wait_for_end(self):
        d = self.detector
        d.caught_up.set()
        for event in (GO, MISS, MISS, PASS, MISS, CAL + "Repeating calibration.", MISS):
            self.assertIsNone(d.consume(line(event)))
            self.assertIsNone(d.take_action())
        self.assertIsNone(d.consume(line(MISS)))
        action = d.take_action()
        self.ui.abort_fwm.side_effect = lambda guard: guard()
        with patch.object(d.caught_up, "wait", return_value=True):
            action(Mock(**{"wait.return_value": False, "is_set.return_value": False}), Mock())
        self.ui.abort_fwm.assert_called_once()
        self.assertIsNone(d.consume(line(MISS)))
        self.assertIsNone(d.take_action())
        self.assertFalse(d.reminder_ready())
        self.assertEqual(d.consume(line(END)), "FWM")

    def test_cancel_queued_abort_when_state_changes(self):
        for change in (PASS, END, GO, "Run Started,Board #2", "Current Program,PASSTHRU.fmw",
                       "Prompted Setup Script Loaded,Change", "Fluidmove Errors,Run Aborted."):
            d = Detector(self.profile.app, self.ui)
            for event in (GO, MISS, MISS, MISS):
                d.consume(line(event))
            self.assertIsNone(d.take_action())
            d.caught_up.set()
            action = d.take_action()
            d.consume(line(change))
            with patch.object(d.caught_up, "wait", return_value=True):
                action(Mock(**{"wait.return_value": False, "is_set.return_value": False}), Mock())
            self.ui.abort_fwm.assert_not_called()
            if change == PASS:
                self.assertIsNone(d.consume(line(END)))

    def test_limit_abort_requires_run_end_even_after_operator_acknowledgement(self):
        d = self.detector
        d.caught_up.set()
        for event in (GO, MISS, MISS, MISS, "ABORT pressed"):
            d.consume(line(event))
        self.assertIsNone(d.take_action())  # An operator already clicked Abort.
        self.assertEqual(d.consume(line("Fluidmove Errors,Run Aborted.")), "FWM")
        queued = d.take_action()
        self.assertIsNone(d.take_action())
        d.consume(line("Fluidmove Message Acknowledged"))
        queued(threading.Event(), Mock())
        self.ui.acknowledge_abort.assert_not_called()
        self.assertFalse(d.reminder_ready())
        self.assertIsNone(d.consume(line(END)))
        self.assertTrue(d.reminder_ready())
        with patch.object(d, "_start_awfc_watcher") as watch:
            self.ui.redirect.return_value = 7
            d.on_confirm(Mock(), Mock(), Mock(), threading.Event())
            self.ui.redirect.assert_called_once()
            self.ui.open_prompted_setup.assert_not_called()
            watch.assert_called_once()

    def test_unrelated_abort_or_dwv_never_authorizes_ok(self):
        for events in [(GO, DWV, "ABORT pressed"), (GO, MISS, MISS, MISS, PASS, "ABORT pressed"),
                       (GO, MISS, MISS, MISS), (GO, MISS, MISS, MISS, "ABORT pressed", GO)]:
            with self.subTest(events=events):
                d = Detector(self.profile.app, self.ui)
                d.caught_up.set()
                for event in (*events, "Fluidmove Errors,Run Aborted."):
                    d.consume(line(event))
                self.assertIsNone(d.take_action())

    def test_new_run_cancels_pending_abort_notice(self):
        d = self.detector
        d.caught_up.set()
        for event in (GO, MISS, MISS, MISS, "ABORT pressed", "Fluidmove Errors,Run Aborted."):
            d.consume(line(event))
        action = d.take_action()
        d.consume(line(GO))
        action(threading.Event(), Mock())
        self.ui.acknowledge_abort.assert_not_called()
        self.assertFalse(d.reminder_ready())

    def test_json_limit_and_validation(self):
        profile = self.path.with_suffix(".json")
        data = json.loads(PROFILE.read_text())
        data["asymtek"]["fwmFailureLimit"] = 2
        profile.write_text(json.dumps(data))
        d = Detector(read_profile(profile).app, self.ui)
        d.caught_up.set()
        for event in (GO, MISS, MISS):
            d.consume(line(event))
        self.assertTrue(callable(d.take_action()))
        for invalid in (0, -1, True, 2.5, "3", None):
            data["asymtek"]["fwmFailureLimit"] = invalid
            profile.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "fwmFailureLimit"):
                read_profile(profile)

    def test_dwv_acknowledgement_and_delayed_result_are_one_failure(self):
        d = self.detector
        d.caught_up.set()
        d.consume(line(GO))
        self.assertEqual(d.consume(line(DWV)), "DWV")
        d.consume(line("Fluidmove Message Acknowledged", "23:12:39"))
        self.assertIsNone(d.consume(line("Dispense Weight Verification,Result=FAIL", "23:12:41")))
        self.assertIsNone(d.take_action())
        self.assertFalse(d.reminder_ready())
        d.consume(line(END))
        self.ui.frame.side_effect = [NavigationBlocked(MODAL), self.ui]
        with patch("apps.asymtek.time.monotonic", side_effect=[1, 2]):
            self.assertFalse(d.reminder_ready())
            self.assertTrue(d.reminder_ready())

    def test_filters_and_retries(self):
        consume = lambda event: self.detector.consume(line(event))
        for disarm in ("GO pressed, Dry run", "GO pressed, Wet run; No conveyor.",
                       "Prompted Setup Script Loaded,Change", "Fluidmove Errors,Run Aborted.", END):
            consume(GO)
            consume(disarm)
            self.assertIsNone(consume(DWV))
        consume("Current Program,PASSTHRU.fmw")
        consume(GO)
        self.assertIsNone(consume(FWM))
        consume("Current Program,recipe.fmw")
        consume("E116 Task Change,Conveyor Received Board (Production)")
        for detail in ("Coat Grid instruction 1 unit weight is not within specified limits.",
                       "Adjusting fluid pressure for coat grid instruction 1.", "Repeating calibration.",
                       "Coat Grid insruction 1 unit weight  is within specified limits."):
            self.assertIsNone(consume(CAL + detail))
        self.assertEqual(consume(FWM.replace("instruction", "insruction")), "FWM")
        self.assertEqual(consume("Dispense Weight Verification Failed"), "DWV")
        self.assertEqual(self.detector.consume(line(PRESSURE, "23:10:37")), "FWM")

    def test_failure_never_authorizes_navigation_during_production(self):
        for source, failure, ended in (
                (GO, FWM, END),
                ("E116 Task Change,Conveyor Waiting for Board (Production)", DWV, "Fluidmove Errors,Run Aborted."),
                (None, DWV, END)):
            with self.subTest(source=source):
                detector = Detector(self.profile.app, self.ui)
                if source:
                    detector.consume(line(source))
                else:
                    self.ui.normal_run.return_value = True
                    detector.start()
                self.assertIn(detector.consume(line(failure)), ("DWV", "FWM"))
                for event in ("Fluidmove Message Acknowledged", "Run Finished", CAL + "Repeating calibration."):
                    detector.consume(line(event))
                    with self.assertRaisesRegex(ActionWarning, "active"):
                        detector.check_ready()
                detector.consume(line(ended))
                detector.check_ready()

    def test_restart_guard(self):
        for event in (GO, FWM, END, GO):
            self.detector.consume(line(event))
        def redirect(guard, record):
            self.detector.caught_up.set()
            guard()
        self.ui.redirect.side_effect = redirect
        action = self.detector.workflow(Mock(), threading.Event()).action
        with self.assertRaisesRegex(ActionWarning, "restarted"):
            action(Mock())
        self.detector.consume(line(END))
        action(Mock())

    def test_abort_requires_a_clear_window_and_a_new_run_blocks_again(self):
        for event in (GO, DWV, "Fluidmove Message Acknowledged", "Run Finished"):
            self.detector.consume(line(event))
        self.assertFalse(self.detector.reminder_ready())
        self.detector.consume(line("Fluidmove Errors,Run Aborted."))
        self.ui.frame.side_effect = [None, OSError("unavailable"), (Mock(), "Run", 7)]
        with patch("apps.asymtek.time.monotonic", side_effect=[1, 2, 3, 4]):
            self.assertFalse(self.detector.reminder_ready())
            self.assertFalse(self.detector.reminder_ready())
            self.assertTrue(self.detector.reminder_ready())
            self.detector.consume(line("Run Started"))
            self.assertFalse(self.detector.reminder_ready())

    def test_new_failure_during_navigation_stays_pending(self):
        q = self.queue
        first = q.receive({"Correlation": "FWM"}, 1, self.today)
        q.receive({"Correlation": "DWV"}, 2, self.today)
        first.started = time.monotonic()
        q.begin("", set())
        later = q.receive({"Correlation": "DWV"}, 3, self.today)
        self.assertIsNotNone(later)
        q.advance(WORKFLOW_END, action_succeeded=True)
        self.assertEqual(q.pending, [later])

    def test_production_only_does_not_clear_an_unverified_queue(self):
        self.profile.app.click_setup_in_production_window = False
        q = self.queue
        first = q.receive({"Correlation": "FWM"}, 1, self.today)
        second = q.receive({"Correlation": "DWV"}, 2, self.today)
        first.started = time.monotonic()
        q.begin("", set())
        q.advance(WORKFLOW_END, action_succeeded=True)
        self.assertEqual(q.pending, [second])

    def test_reject_unsafe_config(self):
        for key, value in (("auto_start_awfc", "true"), ("click_setup_in_production_window", "false"),
                           ("return_to_run_after_awfc", "true"),
                           ("controlIds", {**self.profile.app.controlIds, "return": 1792}),
                           ("controlIds", {**self.profile.app.controlIds, "run": 1790}),
                           ("controlIds", {**self.profile.app.controlIds, "runProduction": 1790})):
            data = json.loads(PROFILE.read_text())
            data["asymtek"][key] = value
            self.path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                read_profile(self.path)

    def test_live_reader_to_popup_manual_dismiss_and_retry(self):
        self.profile.instructions = ["Calibrate after <b>{Failure}</b>."]
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        self.path.touch()
        folder = self.path.parent

        def wait(check):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                root.update()
                if check():
                    return
                time.sleep(.01)
            self.fail(f"Timed out: {app.status} {app.warning}")

        with patch("reminder.__main__.Tray"), patch("apps.asymtek.fluidmove.Fluidmove") as factory:
            ui = factory.return_value
            ui.normal_run.return_value = False
            ui.open_prompted_setup.side_effect = [ActionWarning(MODAL), (Mock(), "Prompted Setup", 7)]
            ui.dialogs.return_value = []
            app = Application(root, "Test", self.profile, Audit(folder), "Started (test)", workflow(PROFILE.name))
            try:
                wait(lambda: app.status.startswith("Listening"))
                self.path.write_bytes((line(GO) + line(DWV) + line(FWM)
                                       + line("Fluidmove Message Acknowledged")).encode())
                wait(lambda: len(app.incidents.pending) == 2)
                self.assertFalse(app.popup.window.winfo_ismapped())
                self.assertIsNone(app.incidents.current.shown)
                ui.frame.side_effect = NavigationBlocked(MODAL)
                with self.path.open("ab") as stream:
                    stream.write(line(END, "23:10:33").encode())
                wait(lambda: ui.frame.called)
                app.handle("open", None)
                root.update()
                self.assertFalse(app.popup.window.winfo_ismapped())
                ui.frame.side_effect = None
                wait(lambda: app.popup.window.winfo_ismapped())
                shown = app.incidents.current.shown
                self.assertIsNotNone(shown)
                ui.frame.side_effect = NavigationBlocked(MODAL)
                wait(lambda: not app.popup.window.winfo_ismapped())
                ui.frame.side_effect = None
                wait(lambda: app.popup.window.winfo_ismapped())
                self.assertEqual(app.incidents.current.shown, shown)
                queued = app.incidents.pending[1]
                self.assertEqual(app.popup.active.title, "DWV FAILED")
                self.assertEqual(app.popup.rows[0][1].text.get("1.0", "end-1c"), "Calibrate after DWV.")
                ui.redirect.assert_not_called()
                app.popup.button.invoke()
                wait(lambda: app.popup.error["text"] == MODAL and app.popup.window.winfo_ismapped())
                self.assertEqual(app.popup.active.title, "DWV FAILED")
                self.assertEqual(app.popup.rows[0][1].text.get("1.0", "end-1c"), "Calibrate after DWV.")
                self.assertEqual(ui.open_prompted_setup.call_count, 1)
                self.assertIs(app.incidents.pending[1], queued)
                app.popup.button.invoke()
                wait(lambda: not app.incidents.pending)
                self.assertEqual(ui.open_prompted_setup.call_count, 2)
                ui.redirect.assert_not_called()
                self.assertEqual(app.detector.shift.setups, 1)
                log = next(folder.glob("oneclick-*.log")).read_text()
                self.assertIn("CoveredIncidents=FWM(1)/" + queued.key, log)
                self.assertNotIn('POPUP | Error="FWM FAILED"', log)
                ui.normal_run.assert_called_once()
            finally:
                app.send("stop")
                wait(lambda: any("Exited" in p.read_text() for p in folder.glob("oneclick-*.log")))
                for timer in root.tk.call("after", "info"):
                    root.after_cancel(timer)

    def test_preview_run_stops_at_setup_without_log_file_or_result_watcher(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        folder = self.path.parent

        def wait(check):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                root.update()
                if check():
                    return
                time.sleep(.01)
            self.fail(f"Timed out: {app.status} {app.warning}")

        with patch("reminder.__main__.Tray"), patch("apps.asymtek.fluidmove.Fluidmove") as factory:
            ui = factory.return_value
            ui.preview_start.return_value = (11, "Production", 7)
            def redirect(guard, record, pid):
                guard()
                return pid
            ui.redirect.side_effect = redirect
            app = Application(root, "Test", self.profile, Audit(folder), "Started (preview-run)",
                              workflow(PROFILE.name), preview_run=True)
            try:
                wait(lambda: app.popup.window.winfo_ismapped())
                self.assertEqual(app.popup.title.text.get("1.0", "end-1c"), "DWV / FWM FAILED")
                app.popup.button.invoke()
                wait(lambda: not app.incidents.pending)
                self.assertFalse(self.profile.app.auto_start_awfc)
                ui.redirect.assert_called_once()
                ui.normal_run.assert_not_called()
                ui.dialogs.assert_not_called()
                ui.return_to_run.assert_not_called()
            finally:
                app.send("stop")
                wait(lambda: any("Exited" in p.read_text() for p in folder.glob("oneclick-*.log")))
                for timer in root.tk.call("after", "info"):
                    root.after_cancel(timer)


class RedirectTests(unittest.TestCase):
    run_frame = (10, "Run", 7)
    prod = (11, "Production", 7)

    def setUp(self):
        self.ui = Fluidmove(read_profile(PROFILE).app)
        self.ui.click = Mock()
        self.ui.start_awfc = Mock()
        self.guard = Mock()
        self.record = Mock()

    def test_abort_only_on_verified_running_frame(self):
        self.ui.frame = Mock(return_value=self.run_frame)
        self.ui.normal_run = Mock(return_value=True)
        self.ui.control = Mock()
        go = self.ui.control.return_value
        go.is_enabled.return_value = True
        with self.assertRaises(NavigationBlocked):
            self.ui.abort_fwm(self.guard)
        self.ui.click.assert_not_called()
        go.is_enabled.return_value = False
        self.ui.abort_fwm(self.guard)
        self.ui.click.assert_called_once()
        frame, role, verify = self.ui.click.call_args.args
        self.assertEqual((frame, self.ui.ids[role]), (self.run_frame, 1793))
        self.ui.frame.side_effect = NavigationBlocked(MODAL)
        with self.assertRaises(NavigationBlocked):
            verify()

    def test_abort_notice_must_be_unique_owned_exact_and_rechecked(self):
        parent, dialog, label, ok = Mock(hwnd=11), Mock(), Mock(), Mock()
        parent.class_name.return_value = "Afx"
        parent.window_text.return_value = "Fluidmove - Run Window"
        parent.is_enabled.return_value = False
        dialog.class_name.return_value = "#32770"
        dialog.window_text.return_value = ABORT_NOTICE
        dialog.owner.return_value = 11
        for control in (parent, dialog, label, ok):
            control.process_id.return_value = 7
        ok.control_id.return_value = 1
        controls = {"Button": [ok], "Static": [label]}
        dialog.descendants.side_effect = lambda class_name: controls[class_name]
        self.ui.desktop = Mock()
        self.ui.desktop.windows.return_value = [parent, dialog]
        run = (parent, "Run", 7)
        captions = {label: "Run Aborted.", ok: "&Ok"}
        with patch("apps.asymtek.fluidmove._caption", side_effect=captions.get):
            for method, wrong in [(dialog.window_text, "FLUIDMOVE Message: 30487"),
                                  (dialog.owner, 99), (dialog.process_id, 8)]:
                original = method.return_value
                method.return_value = wrong
                self.assertFalse(self.ui.acknowledge_abort(run, self.guard))
                method.return_value = original
            controls["Button"].append(Mock())
            with self.assertRaises(NavigationBlocked):
                self.ui.acknowledge_abort(run, self.guard)
            controls["Button"].pop()
            self.ui.click.assert_not_called()
            self.ui.acknowledge_abort(run, self.guard)
            frame, role, verify = self.ui.click.call_args.args
            self.assertEqual((frame, role), ((dialog, ABORT_NOTICE, 7), "abortOK"))
            captions[label] = "Run Aborted. Reset controller?"
            with self.assertRaises(NavigationBlocked):
                verify()

    def test_startup_requires_wet_conveyor_and_real_recipe(self):
        self.ui.frame = Mock(return_value=self.run_frame)
        program, wet, conveyor = Mock(), Mock(), Mock()
        program.window_text.return_value = "recipe.fmw"
        self.ui.control = Mock(side_effect=[program, wet, conveyor] * 4)
        wet.send_message_timeout.side_effect = [1, 0, 1]
        conveyor.send_message_timeout.side_effect = [1, 0]
        self.assertTrue(self.ui.normal_run())
        self.assertFalse(self.ui.normal_run())
        self.assertFalse(self.ui.normal_run())
        program.window_text.return_value = "PASSTHRU.fmw"
        self.assertFalse(self.ui.normal_run())

    def test_physical_click_requires_uncovered_target(self):
        ui = Fluidmove(self.ui.settings)
        window, button = Mock(), Mock()
        frame = (window, "Run", 7)
        ui.frame = Mock(return_value=frame)
        ui.control = Mock(return_value=button)
        ui.desktop = Mock()
        rect = button.rectangle.return_value
        rect.width.return_value, rect.height.return_value = 100, 60
        rect.mid_point.return_value = Mock(x=150, y=230)
        with patch("automation.windows._set_cursor_pos") as set_pos, \
                patch("automation.windows._get_cursor_pos", return_value=(150, 230)), \
                patch("automation.windows._mouse_event") as mouse_event, \
                patch("automation.windows.time.sleep"):
            with self.assertRaisesRegex(ActionWarning, "covered"):
                ui.click(frame, "return", self.guard)
            mouse_event.assert_not_called()
            ui.desktop.from_point.return_value = button
            ui.click(frame, "return", self.guard)
            set_pos.assert_called_with((150, 230))
            self.assertEqual([c.args[0] for c in mouse_event.call_args_list], [2, 4])

    def test_restore_then_wait_for_foreground_before_locating_button(self):
        ui = Fluidmove(self.ui.settings)
        window = _Window(123)
        frame = (window, "Run", 7)
        ui.frame = Mock(return_value=frame)
        ui.control = Mock(return_value=None)
        with patch("automation.windows._user32") as win, patch("automation.windows.time.sleep"):
            win.IsIconic.side_effect = [True, True, False, False, False]
            win.GetForegroundWindow.side_effect = [456, 456, 123, 123]
            with self.assertRaisesRegex(ActionWarning, "Return button"):
                ui.click(frame, "return", self.guard)
            win.ShowWindowAsync.assert_called_once_with(123, SW_RESTORE)
            win.SetForegroundWindow.assert_called_once_with(123)
            ui.control.assert_called_once_with(frame, "return")
            win.mouse_event.assert_not_called()

    def test_denied_foreground_never_moves_pointer(self):
        ui = Fluidmove(self.ui.settings)
        frame = (_Window(123), "Run", 7)
        with patch("automation.windows._user32") as win, \
                patch("automation.windows.time.monotonic", side_effect=[0, 3]):
            win.IsIconic.return_value = False
            win.GetForegroundWindow.return_value = 456
            with self.assertRaisesRegex(ActionWarning, "bring the window forward"):
                ui.click(frame, "return", self.guard)
            win.ShowWindowAsync.assert_not_called()
            win.SetCursorPos.assert_not_called()
            win.mouse_event.assert_not_called()

    def test_unique_visible_control_in_same_process(self):
        window = Mock()
        frame = (window, "Production", 7)
        def control(pid, visible=True):
            child = Mock()
            child.control_id.return_value = 1167
            child.process_id.return_value = pid
            child.is_visible.return_value = visible
            return child
        target = control(7)
        window.descendants.return_value = [target, control(7, False), control(8)]
        self.assertIs(self.ui.control(frame, "setupList", "ListBox"), target)
        window.descendants.assert_called_once_with(class_name="ListBox")
        window.descendants.return_value.append(control(7))
        self.assertIsNone(self.ui.control(frame, "setupList", "ListBox"))

    def test_run_to_setup(self):
        self.ui.frame = Mock(side_effect=[self.run_frame, self.run_frame, self.prod, self.prod])
        self.ui.setup_visible = Mock(side_effect=[False, True])
        self.ui.redirect(self.guard, self.record)
        self.assertEqual(self.ui.click.call_args_list, [call(self.run_frame, "return", self.guard),
                                                       call(self.prod, "setup", self.guard)])

    def test_production_and_already_open(self):
        self.ui.frame = Mock(return_value=self.prod)
        self.ui.setup_visible = Mock(side_effect=[False, True, True])
        self.ui.redirect(self.guard, self.record)
        self.ui.redirect(self.guard, self.record)
        self.ui.click.assert_called_once_with(self.prod, "setup", self.guard)

    def test_disabled_setup(self):
        self.ui.settings.click_setup_in_production_window = False
        self.ui.frame = Mock(side_effect=[self.run_frame, self.run_frame, self.prod, self.prod, self.prod])
        self.ui.setup_visible = Mock(return_value=False)
        self.ui.redirect(self.guard, self.record)
        self.ui.redirect(self.guard, self.record)
        self.ui.click.assert_called_once_with(self.run_frame, "return", self.guard)

    def test_operator_reaches_setup_during_confirm(self):
        self.ui.settings.auto_start_awfc = False
        self.ui.frame = Mock(side_effect=[self.run_frame, self.prod])
        self.ui.control = Mock(side_effect=[1167, 30056])
        self.ui.redirect(self.guard, self.record)
        self.ui.click.assert_not_called()
        self.ui.start_awfc.assert_not_called()
        self.record.assert_called_once_with("AWFC Setup already open. No further clicks.")

    def test_auto_start_awfc_double_clicks_listbox_item(self):
        ui = Fluidmove(self.ui.settings)
        window, listbox = Mock(), Mock()
        frame = (window, "Production", 7)
        ui.frame = Mock(return_value=frame)
        ui.control = Mock(return_value=listbox)
        ui.desktop = Mock()
        listbox.find_item.return_value = 0
        listbox.custom_rows.return_value = False
        item_rect = listbox.item_rect.return_value
        item_rect.width.return_value, item_rect.height.return_value = 200, 20
        item_rect.mid_point.return_value = Mock(x=100, y=10)
        listbox.client_to_screen.return_value = (287, 311)
        listbox.rectangle.return_value = Mock(left=187, top=301, right=494, bottom=650)
        ui.desktop.from_point.return_value = listbox
        with patch("automation.windows._set_cursor_pos") as set_pos, \
                patch("automation.windows._get_cursor_pos", return_value=(287, 311)), \
                patch("automation.windows._mouse_event") as mouse_event, \
                patch("automation.windows.time.sleep"):
            ui.start_awfc(frame, self.guard, self.record)
            listbox.select.assert_called_once_with(0)
            set_pos.assert_called_with((287, 311))
            self.assertEqual([c.args[0] for c in mouse_event.call_args_list], [2, 4, 2, 4])

    def test_native_lookup_finds_reordered_row_without_reading_labels(self):
        # HWND_MESSAGE keeps the native test control off the desktop.
        create = _user32.CreateWindowExW
        create.restype = ctypes.c_void_p
        hwnd = create(0, "LISTBOX", "", 0x40000000, 0, 0, 320, 240,
                      ctypes.c_void_p(-3), ctypes.c_void_p(1167), None, None)
        self.assertTrue(hwnd)
        self.addCleanup(_user32.DestroyWindow, ctypes.c_void_p(hwnd))
        box = _Window(hwnd)
        name = "Auto Flux Flowrate Calibration"
        for row in ("Dispense Weight Verification", name):
            text = ctypes.create_unicode_buffer(row)
            box.send_message_timeout(0x0180, 0, ctypes.addressof(text))  # LB_ADDSTRING
        self.assertEqual([text for text, _ in list_labels(hwnd, 2)], ["Dispense Weight Verification", name])
        with patch.object(box, "item_texts", side_effect=AssertionError):
            self.assertEqual(box.find_item(name), 1)
        with self.assertRaisesRegex(ActionWarning, "2 of 2"):
            box.find_item("Auto Flux")

    def test_list_lookup_normalizes_spacing_but_not_other_scripts(self):
        box = _Window(1)
        box.send_message_timeout = Mock(return_value=-1)
        box.item_texts = Mock(return_value=["Auto Flux Flowrate Calibration Test",
                                            "Auto Flux  Flowrate\tCalibration "])
        with patch("automation.windows._user32.GetWindowLongW", return_value=0x40):
            self.assertEqual(box.find_item("Auto Flux Flowrate Calibration"), 1)

    def test_unreadable_list_never_defaults_to_first_row(self):
        box = _Window(1)
        box.send_message_timeout = Mock(return_value=-1)
        box.item_texts = Mock(return_value=["", ""])
        box.select = Mock()
        self.ui.control = Mock(return_value=box)
        frame = (Mock(), "Production", 7)
        self.ui.frame = Mock(return_value=frame)
        with patch("automation.windows._user32.GetWindowLongW", return_value=0x40), \
                patch.object(box, "is_enabled", return_value=True):
            with self.assertRaisesRegex(ActionWarning, "0 of 2"):
                Fluidmove.start_awfc(self.ui, frame, self.guard, self.record)
        box.select.assert_not_called()

    def test_top_level_modal_blocks_before_click(self):
        dialog = Mock()
        dialog.class_name.return_value = "#32770"
        dialog.window_text.return_value = "Fluidmove"
        self.ui.desktop = Mock()
        self.ui.desktop.windows.return_value = [dialog]
        with self.assertRaisesRegex(ActionWarning, MODAL):
            self.ui.redirect(self.guard, self.record)
        self.ui.click.assert_not_called()
        self.guard.assert_not_called()

    def test_timeout_no_repeat(self):
        self.ui.frame = Mock(return_value=self.run_frame)
        with patch("automation.windows.time.monotonic", side_effect=[0, 6]):
            with self.assertRaisesRegex(ActionWarning, "Production Window"):
                self.ui.redirect(self.guard, self.record)
        self.ui.click.assert_called_once()

    def test_return_to_run_from_production(self):
        self.ui.frame = Mock(side_effect=[self.prod, self.prod, self.run_frame])
        self.ui.run_menu_visible = Mock(side_effect=[False, True])
        self.ui.return_to_run(7, self.guard, self.record)
        self.assertEqual(self.ui.click.call_args_list, [
            call(self.prod, "run", self.guard),
            call(self.prod, "runProduction", self.guard),
        ])

    def test_return_to_run_skips_completed_steps(self):
        self.ui.frame = Mock(side_effect=[self.prod, self.run_frame, self.run_frame])
        self.ui.run_menu_visible = Mock(return_value=True)
        self.ui.return_to_run(7, self.guard, self.record)
        self.ui.return_to_run(7, self.guard, self.record)
        self.ui.click.assert_called_once_with(self.prod, "runProduction", self.guard)

    def test_run_menu_can_open_run_directly(self):
        self.ui.frame = Mock(side_effect=[self.prod, self.run_frame])
        self.ui.run_menu_visible = Mock(return_value=False)
        self.ui.return_to_run(7, self.guard, self.record)
        self.ui.click.assert_called_once_with(self.prod, "run", self.guard)

    def test_dialog_read_failure_is_not_operator_confirmation(self):
        detector = Detector(self.ui.settings, self.ui)
        dialog = Mock()
        dialog.class_name.return_value = "#32770"
        dialog.window_text.return_value = "Auto Calibration Results"
        self.ui.desktop = Mock()
        self.ui.desktop.windows.side_effect = [[dialog], OSError("unavailable")]
        self.ui.return_to_run = Mock()
        detector._watch_awfc_and_return(7, threading.Event(), threading.Event(), self.record)
        self.ui.return_to_run.assert_not_called()
        self.assertIn("Cannot inspect Fluidmove dialogs", self.record.call_args.args[0])

    def test_awfc_watcher_waits_for_operator_ok_then_returns(self):
        detector = Detector(self.ui.settings, Mock())
        stop = threading.Event()
        cancel = threading.Event()
        detector.ui.dialogs.side_effect = [
            ["FLUX VALVE FLOWRATE CALIBRATION"],
            ["AUTO CALIBRATION RESULTS"],
            ["AUTO CALIBRATION RESULTS"],
            [],
        ]
        with patch.object(stop, "wait", return_value=False):
            detector._watch_awfc_and_return(7, cancel, stop, self.record)
        detector.ui.return_to_run.assert_called_once()
        self.assertEqual(detector.ui.return_to_run.call_args.args[0], 7)

    def test_awfc_return_stops_on_blocked_foreground(self):
        detector = Detector(self.ui.settings, Mock())
        detector.ui.dialogs.side_effect = [["AUTO CALIBRATION RESULTS"], []]
        detector.ui.return_to_run.side_effect = NavigationBlocked("covered")
        stop = threading.Event()
        with patch.object(stop, "wait", return_value=False):
            detector._watch_awfc_and_return(7, threading.Event(), stop, self.record)
        detector.ui.return_to_run.assert_called_once()
        self.assertIn("covered", self.record.call_args.args[0])

    def test_awfc_watcher_ignores_cancel_without_results(self):
        detector = Detector(self.ui.settings, Mock())
        stop = threading.Event()
        cancel = threading.Event()
        calls = [["FLUX VALVE FLOWRATE CALIBRATION"], [], []]

        def next_dialogs(_pid):
            if calls:
                return calls.pop(0)
            cancel.set()
            return []

        detector.ui.dialogs.side_effect = next_dialogs
        with patch.object(stop, "wait", return_value=False):
            detector._watch_awfc_and_return(7, cancel, stop, self.record)
        detector.ui.return_to_run.assert_not_called()
