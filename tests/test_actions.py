import queue
import threading
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from reminder.__main__ import Application
from reminder.workflow import Node, END, run_action
from reminder.audit import Audit
from reminder.config import read_profile
from reminder.incidents import DEBUG, Incidents


class ActionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = next(Path("machines").glob("*/*.json"))
        self.profile = read_profile(self.source)
        self.audit = Audit(self.folder)

    def test_disabled_in_preview_and_demo(self):
        app = Application.__new__(Application)
        app.profile = self.profile
        app.controller = Mock()
        item = Incidents(self.profile, Node("start", action=Mock())).receive({}, 1, datetime.now())
        for demo in (False, True):
            self.profile.demo, self.profile.preview = demo, not demo
            self.assertFalse(app.dispatch_action("afterConfirmation", item))
        app.controller.submit.assert_not_called()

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
