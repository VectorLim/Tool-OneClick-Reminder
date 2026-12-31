import queue
import threading
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from automation import Automation
from reminder.__main__ import Application, main
from reminder.workflow import Node, END, run_action
from reminder.audit import Audit
from reminder.config import LogFile, Profile, read_profile
from reminder.monitor import Reader
from reminder.incidents import DEBUG, Incidents


class ActionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = next(Path("apps").glob("*/*.json"))
        self.profile = read_profile(self.source)
        self.audit = Audit(self.folder)

    def test_limit_delays_both_popup_and_detection_action(self):
        cfg = LogFile(str(self.folder), "event.log", "FAIL", failureLimit=2, resetContains="PASS")
        app = Application.__new__(Application)
        app.profile = Profile("Failure", "Check", logFile=cfg)
        app.stop = threading.Event()
        app.controller = Mock()
        app.incidents = Incidents(app.profile, Node("start", on_detection=Mock()))
        reader = Reader(cfg)
        path = self.folder / "event.log"
        path.touch()
        reader.poll(app.match)
        with path.open("a") as stream:
            for number in range(1, 4):
                stream.write(f"FAIL {number}\n")
                stream.flush()
                reader.poll(app.match)
                if number == 1:
                    self.assertIsNone(app.incidents.current)
                    app.controller.submit.assert_not_called()
        self.assertEqual(app.incidents.current.line, "FAIL 2")
        self.assertEqual(app.incidents.current.count, 1)
        app.controller.submit.assert_called_once_with(app.run_action, "onDetection",
                                                      app.incidents.current, app.incidents.start.on_detection)

    def test_disabled_in_preview_and_demo(self):
        app = Application.__new__(Application)
        app.profile = self.profile
        app.controller = Mock()
        item = Incidents(self.profile, Node("start", action=Mock())).receive({}, 1, datetime.now())
        for demo in (False, True):
            self.profile.demo, self.profile.preview = demo, not demo
            self.assertFalse(app.dispatch_action("afterConfirmation", item))
        app.controller.submit.assert_not_called()

    def test_preview_run_uses_shared_confirmation_without_monitor(self):
        ui = Mock()
        ui.redirect.side_effect = lambda guard, record: guard()
        stop = threading.Event()
        automation = Automation(self.profile.app, ui)
        start = automation.workflow(self.audit, stop, preview_run=True)
        app = Application.__new__(Application)
        app.preview_run = True
        app.warning = ""
        app.incidents = Incidents(self.profile, start)
        app.dispatch_action = Mock()
        with patch("reminder.__main__.follow") as monitor:
            app.handle("started", "")
        monitor.assert_not_called()
        item = app.incidents.current
        app.dispatch_action.assert_called_once_with("onDetection", item)
        self.assertIs(run_action("afterConfirmation", item, start.action, self.audit, self.profile), END)
        ui.redirect.assert_called_once()
        stop.set()
        with self.assertRaisesRegex(ValueError, "stopping"):
            start.action(Mock())

    def test_preview_run_rejects_ui_only_mode(self):
        with patch("sys.argv", ["reminder", "--preview", "--preview-run"]), \
                patch("reminder.__main__.adjacent", return_value=self.source):
            with self.assertRaisesRegex(ValueError, "real actions"):
                main()

    def test_failure_logged_without_retry(self):
        handler = Mock(side_effect=RuntimeError("sensitive machine details"))
        item = Incidents(self.profile).receive({}, 1, datetime.now())
        with self.assertRaisesRegex(ValueError, "ACTION_FAILED"):
            run_action("onDetection", item, handler, self.audit, self.profile)
        handler.assert_called_once()
        self.assertNotIn("sensitive", next(self.folder.glob("*.log")).read_text())
        handler.side_effect = SystemExit(1)
        with self.assertRaisesRegex(ValueError, "ACTION_FAILED"):
            run_action("onDetection", item, handler, self.audit, self.profile)

    def test_dispatch_only_once_and_after_save(self):
        from concurrent.futures import ThreadPoolExecutor
        app = Application.__new__(Application)
        app.controller = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(app.controller.shutdown)
        app.profile = self.profile
        app.stop = threading.Event()
        app.audit = self.audit
        app.events = queue.Queue()
        app.popup = Mock()
        calls = []
        def record(context):
            calls.append(context.event)
        app.incidents = Incidents(self.profile, Node("start", END, action=record, on_detection=record))
        event = ({"Line": "test"}, 1, datetime.now())
        app.handle("match", event)
        app.handle("match", event)
        app.submitted = "12345678"
        app.handle("saved", "write failed")
        app.incidents.current.saving = True
        app.handle("saved", "")
        for _ in range(2):
            app.handle(*app.events.get(timeout=3))
        self.assertIsNone(app.incidents.current)
        app.handle("match", event)
        app.submitted = DEBUG
        app.handle("saved", "")
        app.controller.shutdown()
        self.assertEqual(calls, ["onDetection", "afterConfirmation", "onDetection"])
