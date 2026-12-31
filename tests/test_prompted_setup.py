"""Offline AWFC recovery tests using Fluidmove summary events."""
import json
import threading
import unittest
from unittest.mock import Mock, patch

from apps.asymtek import Detector, Settings, SCRIPT
from apps.asymtek.fluidmove import Fluidmove, PROMPTED, RUN_SCRIPT, _checked_rows
from reminder.workflow import ActionWarning
from tests.test_asymtek import GO, PROFILE, line


BUSY = "FLUX VALVE FLOWRATE CALIBRATION"
RESULTS = "AUTO CALIBRATION RESULTS"
FAILURE = ("Flux Flowrate Calibration,Flux calibration failed on Coat Grid instruction 1. "
           "The desired weight/unit of 13.00 mg could not be achieved.")


def settings(**changes):
    data = json.loads(PROFILE.read_text())["asymtek"]
    data.update(changes)
    return Settings(**data)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.ui.redirect.return_value = 7
        self.ui.open_prompted_setup.return_value = (Mock(), PROMPTED, 7)
        self.stop = threading.Event()
        self.record = Mock()
        self.config = settings()
        self.detector = Detector(self.config, self.ui)
        self.detector.caught_up.set()

    def run_cycle(self, events):
        events = iter(events)

        def dialogs(pid):
            self.assertEqual(pid, 7)
            signals, windows = next(events)
            for signal in signals:
                self.detector.consume(line(signal).strip())
            return windows

        self.ui.dialogs.side_effect = dialogs
        with patch.object(self.stop, "wait", return_value=False), \
                patch.object(self.detector, "_start_awfc_watcher", self.detector._watch_awfc_and_return):
            self.detector.on_confirm(Mock(), Mock(), self.record, self.stop)

    def test_failure_waits_for_clear_then_requires_script_completion(self):
        self.run_cycle([
            ([], [BUSY]),
            ([FAILURE], [BUSY, "FLUIDMOVE MESSAGE: 30480"]),
            ([FAILURE], ["FLUIDMOVE MESSAGE: 30480"]),
            ([], []), ([], []),
            (["Prompted Setup Script Loaded," + SCRIPT + ".pss", "Prompted Setup Finished"], [PROMPTED.upper()]),
            ([], ["RUN SCRIPT"]), ([], []),
        ])
        self.ui.open_prompted_setup.assert_called_once()
        self.ui.return_to_run.assert_called_once()
        self.assertEqual(self.ui.return_to_run.call_args.args[0], 7)
        self.assertEqual(self.ui.dialogs.call_count, 8)

    def test_exit_once_then_require_clean_finish(self):
        for finish in ("Prompted Setup Finished", "Prompted Setup Finished,Not All Tasks Performed"):
            self.ui.reset_mock()
            self.ui.exit_completed_setup.side_effect = [False, True]
            self.run_cycle([([FAILURE], [BUSY]), ([], []), ([], []),
                            (["Prompted Setup Script Loaded," + SCRIPT + ".pss"], [PROMPTED.upper()]),
                            ([], [PROMPTED.upper(), "WARNING"]), ([], [PROMPTED.upper()]),
                            ([], [PROMPTED.upper()]), ([finish], [])])
            self.assertEqual(self.ui.exit_completed_setup.call_count, 2)
            self.assertEqual(self.ui.return_to_run.call_count, int("," not in finish))

    def test_unrelated_script_cannot_release_return(self):
        self.run_cycle([([FAILURE], [BUSY]), ([], []), ([], []),
                        (["Prompted Setup Script Loaded,Syringe.pss", "Prompted Setup Finished"], [])])
        self.ui.exit_completed_setup.assert_not_called()
        self.ui.return_to_run.assert_not_called()

    def test_retry_or_results_supersede_intermediate_failure(self):
        for signal in ("Calibrating coat grid instruction 1.", "Flux calibration succeeded.  Details"):
            with self.subTest(signal=signal):
                self.ui.reset_mock()
                self.run_cycle([([FAILURE], [BUSY]), (["Flux Flowrate Calibration," + signal], [BUSY]),
                                ([], [RESULTS]), ([], [])])
                self.ui.open_prompted_setup.assert_not_called()
                self.ui.return_to_run.assert_called_once()
        self.ui.reset_mock()
        self.run_cycle([([FAILURE], [BUSY]), ([], []), ([], [RESULTS]), ([], [])])
        self.ui.open_prompted_setup.assert_not_called()
        self.ui.return_to_run.assert_called_once()

    def test_no_inference_from_missing_progress_cancel_or_unknown_outcome(self):
        abort = "Flux Flowrate Calibration,The flux flowrate calibration procedure was aborted by the operator."
        retry = "Flux Flowrate Calibration,Calibrating coat grid instruction 1."
        for sequence in [
            [([FAILURE], []), ([], [])],
            [([FAILURE], [BUSY]), ([abort], [])],
            [([], [BUSY]), ([], []), ([], [])],
            [([FAILURE], [BUSY]), ([retry], []), ([], [])],
            [(["Prompted Setup Script Loaded,Syringe.pss", FAILURE], [BUSY])],
            [([FAILURE], [BUSY]), ([GO], [])],
        ]:
            with self.subTest(sequence=sequence):
                self.run_cycle(sequence)
                self.ui.open_prompted_setup.assert_not_called()
                self.ui.return_to_run.assert_not_called()

    def test_retry_during_setup_navigation_blocks_remaining_clicks(self):
        def retry(pid, guard, record):
            self.detector.consume(line("Flux Flowrate Calibration,Calibrating coat grid instruction 1."))
            guard()
            self.fail("Retry should have blocked the next click")

        self.ui.open_prompted_setup.side_effect = retry
        self.run_cycle([([FAILURE], [BUSY]), ([], []), ([], [])])
        self.ui.open_prompted_setup.assert_called_once()
        self.ui.return_to_run.assert_not_called()

    def test_no_return_on_cancel_stale_success_incomplete_or_restart(self):
        for signals, windows in [([], []), (["Prompted Setup Finished"], ["FLUIDMOVE MESSAGE: 30487"]),
                                 (["Prompted Setup Finished,Not All Tasks Performed"], []),
                                 (["Prompted Setup Finished,Unknown status"], []),
                                 ([GO], []), ([FAILURE], [])]:
            with self.subTest(signals=signals, windows=windows):
                self.ui.reset_mock()
                self.detector = Detector(self.config, self.ui)
                self.detector.caught_up.set()
                self.run_cycle([(["Prompted Setup Finished", FAILURE], [BUSY]), ([], []), ([], []), (signals, windows)])
                self.ui.open_prompted_setup.assert_called_once()
                self.ui.return_to_run.assert_not_called()

    def test_disabled_return_stops_after_navigation(self):
        self.detector.settings = settings(return_to_run_after_awfc=False)
        self.run_cycle([([FAILURE], [BUSY]), ([], []), ([], [])])
        self.ui.open_prompted_setup.assert_called_once()
        self.ui.return_to_run.assert_not_called()

    def test_empty_rules_and_old_profile_preserve_normal_return(self):
        data = json.loads(PROFILE.read_text())["asymtek"]
        self.assertTrue(data.pop("awfcFailRegex"))
        for key in ("promptedSetup", "taskList", "scriptName", "setupExit"):
            del data["controlIds"][key]
        self.detector.settings = Settings(**data)
        self.run_cycle([([FAILURE], ["AUTO CALIBRATION RESULTS"]), ([], [])])
        self.ui.open_prompted_setup.assert_not_called()
        self.ui.return_to_run.assert_called_once()

    def test_unsafe_ids_and_regex_rejected(self):
        for role in ("setupScripts", "promptedSetup", "setupExit", "scriptName"):
            with self.assertRaises(ValueError):
                settings(controlIds={**self.config.controlIds, role: 2512})
        for pattern in ("[", ".*", "  ", False):
            with self.assertRaises(ValueError):
                settings(awfcFailRegex=pattern)


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.ui = Fluidmove(settings())
        self.ui.desktop = Mock()
        self.parent = Mock(hwnd=42)
        self.parent.class_name.return_value = "Afx"
        self.parent.window_text.return_value = "Fluidmove - Production Window"
        self.parent.is_enabled.return_value = False
        self.dialog = Mock()
        self.dialog.class_name.return_value = "#32770"
        self.dialog.window_text.return_value = RUN_SCRIPT
        self.dialog.owner.return_value = 42
        self.parent.process_id.return_value = self.dialog.process_id.return_value = 7
        self.ui.desktop.windows.return_value = [self.parent, self.dialog]

    def test_only_exit_on_original_checked_dialog_and_recheck_before_click(self):
        self.dialog.window_text.return_value = PROMPTED
        frame = (self.dialog, PROMPTED, 7)
        name, button, tasks = Mock(), Mock(), Mock()
        name.window_text.return_value = SCRIPT
        button.window_text.return_value = "E&xit"
        controls = {"scriptName": name, "setupExit": button, "taskList": tasks}
        self.ui.control = lambda frame, role, *args: controls[role]
        with patch("apps.asymtek.fluidmove._checked_rows", return_value=True) as checked, \
                patch.object(self.ui, "click", side_effect=lambda f, role, guard: guard() or True) as click:
            guard = Mock(return_value=None)
            button.window_text.return_value = "OK"
            self.assertFalse(self.ui.exit_completed_setup(frame, guard, Mock()))
            button.window_text.return_value = "E&xit"
            self.assertTrue(self.ui.exit_completed_setup(frame, guard, Mock()))
            self.assertEqual(click.call_args.args[:2], (frame, "setupExit"))
            checked.side_effect = [True, False]
            with self.assertRaises(ActionWarning):
                self.ui.exit_completed_setup(frame, guard, Mock())

    def test_every_task_must_have_a_complete_visible_check(self):
        box = Mock()
        box.send_message_timeout.side_effect = lambda msg: 2 if msg == 0x18B else 0
        box.item_rect.side_effect = lambda i: Mock(top=i * 20, bottom=(i + 1) * 20)
        # Independent row spans of the green mark in FmntEngRes bitmap 321.
        strip = bytearray(40 * 40 * 4)
        for y in range(14):
            for x in range(18):
                if (x >= 7 and 17 <= x + y <= 20) or (4 <= x <= 7 and 3 <= y - x <= 6):
                    offset = 4 * (40 * y + x)
                    strip[offset + 1] = 128
        with patch("apps.asymtek.fluidmove.visible_strip", return_value=strip):
            self.assertFalse(_checked_rows(box))
            strip[3200:] = strip[:3200]
            self.assertTrue(_checked_rows(box))
            strip[3200 + 17 * 4 + 1] = 0
            self.assertFalse(_checked_rows(box))

    def test_dialog_requires_exact_owner_title_and_no_extra_modal(self):
        self.assertEqual(self.ui.frame(7, dialog=RUN_SCRIPT), (self.dialog, RUN_SCRIPT, 7))
        with self.assertRaises(ActionWarning):
            self.ui.frame(7)
        self.dialog.owner.return_value = 99
        self.assertIsNone(self.ui.frame(7, dialog=RUN_SCRIPT))
        self.dialog.owner.return_value = 42
        self.dialog.window_text.return_value = PROMPTED
        self.assertIsNone(self.ui.frame(7, dialog=RUN_SCRIPT))
        self.ui.desktop.windows.return_value.append(self.dialog)
        self.assertIsNone(self.ui.frame(7, dialog=PROMPTED))

    def test_only_setup_scripts_then_prompted_setup(self):
        prod = (self.parent, "Production", 7)
        script = (self.dialog, RUN_SCRIPT, 7)
        prompted = (Mock(), PROMPTED, 7)
        self.ui.frame = Mock(side_effect=[prod, prod, script, prompted])
        self.ui.control = Mock(return_value=Mock())
        self.ui.control.return_value.window_text.return_value = SCRIPT
        guard = Mock()
        with patch.object(self.ui, "click") as click:
            self.ui.open_prompted_setup(7, guard, Mock())
        self.assertEqual([(c.args[0][1], c.args[1]) for c in click.call_args_list],
                         [("Production", "setupScripts"), (RUN_SCRIPT, "promptedSetup")])
        with self.assertRaises(ActionWarning):
            self.ui.click(prompted, "runToEnd", guard)
