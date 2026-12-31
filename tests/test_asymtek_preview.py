"""Machine preview command routing. Never interact with the real desktop."""
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from apps.asymtek import SCRIPT
from apps.asymtek.fluidmove import Fluidmove, PROMPTED
from reminder.__main__ import main
from reminder.monitor import Reader
from reminder.workflow import ActionWarning
from tests.test_asymtek import PROFILE


class PreviewTests(unittest.TestCase):
    def test_separate_injector_and_monitor(self):
        with tempfile.TemporaryDirectory() as directory, patch("reminder.__main__.Path.cwd", return_value=Path(directory)):
            for flags in ([], ["--click-awfc"], ["--click-run-to-end"], ["--click-awfc", "--click-run-to-end"]):
                profile, one_shot = self.launch("--preview-log", *flags)
                self.assertFalse(one_shot)
                self.assertEqual(profile.app.auto_start_awfc, "--click-awfc" in flags)
                self.assertEqual(profile.app.preview_run_to_end, "--click-run-to-end" in flags)
            detector = profile.app.detector()
            detector.ui = Mock()
            detector.ui.normal_run.return_value = False
            reader = Reader(profile.logFile, detector)
            emit = Mock()

            def inject(kind):
                with patch("sys.argv", ["reminder", "--inject", kind]), \
                        patch("reminder.__main__.adjacent", return_value=PROFILE), \
                        patch("reminder.__main__.windows.claim") as claim, patch("reminder.__main__.Application") as app:
                    main()
                    claim.assert_not_called()
                    app.assert_not_called()
                reader.poll(emit)

            inject("fwm")  # already present at startup
            emit.assert_not_called()
            self.assertEqual(reader.path.parent, Path(directory) / "preview" / "fluidmove")
            inject("DMV")
            self.assertEqual(emit.call_args.args[0]["ShiftCounts"], "DWV: 1   FWM: 0")
            detector.ui.preview_start.return_value = (11, "Production", 7)
            detector.ui.redirect.return_value = 7
            detector.ui.dialogs.return_value = []
            detector.ui.open_prompted_setup.return_value = (12, "Prompted", 7)
            detector.caught_up.set()
            stop = threading.Event()
            self.addCleanup(stop.set)
            detector.on_confirm(Mock(), Mock(), Mock(), stop)
            inject("awfc-failure")
            self.assertTrue(detector._cancel_watch.wait(3))
            detector.ui.open_prompted_setup.assert_called_once()
            inject("fwm")
            self.assertEqual(emit.call_args.args[0]["Recovery"], "Prompted Setup")
            detector.on_confirm(Mock(), Mock(), Mock(), stop)
            self.assertTrue(detector._cancel_watch.wait(3))
            self.assertEqual(detector.ui.open_prompted_setup.call_count, 2)
            detector.ui.redirect.assert_called_once()
            inject("fwm")
            self.assertEqual(emit.call_args.args[0]["ReminderOnly"], "l2")
            self.assertEqual(emit.call_args.args[0]["ShiftCounts"], "DWV: 1   FWM: 2")
            self.assertEqual(emit.call_count, 3)
            detector.ui.abort_fwm.assert_not_called()
            detector.ui.return_to_run.assert_not_called()

    def launch(self, *flags):
        with patch("sys.argv", ["reminder", *flags]), patch("reminder.__main__.adjacent", return_value=PROFILE), \
                patch("reminder.__main__.windows.claim", return_value=1), patch("reminder.__main__.windows.kernel"), \
                patch("reminder.__main__.tk.Tk"), patch("reminder.__main__.Application") as app:
            main()
            return app.call_args.args[2], app.call_args.kwargs["preview_run"]

    def test_direct_routes_do_not_wait_for_a_log_or_dialog_result(self):
        for flags, expected, awfc, run in [
            (["--awfc-success"], "return_to_run", False, False),
            (["--preview", "--awfc-failure"], "open_prompted_setup", False, False),
            (["--preview-run", "--click-awfc"], "redirect", True, False),
            (["--preview", "--awfc-failure", "--click-run-to-end"], "open_prompted_setup", False, True),
            (["--click-run-to-end"], "open_prompted_setup", False, True),
        ]:
            with self.subTest(flags=flags):
                profile, live = self.launch(*flags)
                self.assertTrue(live)
                self.assertFalse(profile.preview)
                self.assertEqual((profile.app.auto_start_awfc, profile.app.preview_run_to_end), (awfc, run))
                detector = profile.app.detector()
                detector.ui = Mock()
                detector.ui.preview_start.return_value = (11, "Production", 7)
                action = detector.workflow(Mock(), threading.Event(), preview_run=True).action
                with patch.object(detector, "_start_awfc_watcher") as watcher:
                    action(Mock())
                    watcher.assert_not_called()
                self.assertEqual([c[0] for c in detector.ui.method_calls], ["preview_start", expected])

    def test_isolation_and_invalid_combinations(self):
        preview, live = self.launch("--preview")
        self.assertTrue(preview.preview)
        self.assertFalse(live)
        production, live = self.launch()
        self.assertFalse(live)
        self.assertTrue(production.app.auto_start_awfc)
        self.assertNotIn((PROMPTED, "runToEnd"), Fluidmove(production.app).allowed_buttons)
        for flags in [("--inject", "fwm", "--click-awfc"), ("--preview-log", "--awfc-success"),
                      ("--awfc-success", "--click-awfc"), ("--awfc-success", "--click-run-to-end"),
                      ("--click-awfc", "--click-run-to-end"), ("--demo", "--click-awfc"),
                      ("--check", "--awfc-failure"), ("--install", "--click-awfc")]:
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.launch(*flags)

    def test_active_run_blocks_preview(self):
        profile, _ = self.launch("--click-awfc")
        ui = Fluidmove(profile.app)
        ui.frame = Mock(return_value=(11, "Run", 7))
        ui.control = Mock()
        ui.control.return_value.is_enabled.return_value = False
        with self.assertRaises(ActionWarning):
            ui.preview_start()

    def test_run_to_end_requires_consent_and_rechecks_script(self):
        profile, _ = self.launch("--click-run-to-end")
        ui = Fluidmove(profile.app)
        self.assertIn((PROMPTED, "runToEnd"), ui.allowed_buttons)
        self.assertEqual(ui.ids["runToEnd"], 2512)
        frame = (Mock(), PROMPTED, 7)
        ui.frame = Mock(return_value=frame)
        controls = {role: Mock() for role in ("scriptName", "taskList", "runToEnd")}
        controls["scriptName"].window_text.return_value = SCRIPT
        controls["taskList"].send_message_timeout.return_value = 1
        controls["runToEnd"].window_text.return_value = "&Run to End"
        ui.control = lambda frame, role, *args: controls[role]
        ui.click = Mock()
        with patch("apps.asymtek.fluidmove.ctypes.windll.user32.MessageBoxW", return_value=7) as answer:
            ui._preview_run_to_end(frame, Mock(), Mock())
            ui.click.assert_not_called()
            answer.return_value = 6
            ui._preview_run_to_end(frame, Mock(), Mock())
            ui.click.assert_called_once()
            self.assertEqual(ui.click.call_args.args[:2], (frame, "runToEnd"))
            controls["scriptName"].window_text.return_value = "Other"
            with self.assertRaises(ActionWarning):
                ui.click.call_args.args[2]()
