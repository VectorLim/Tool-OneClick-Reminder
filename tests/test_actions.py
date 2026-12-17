import json
import queue
import threading
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from zipfile import ZipFile

from build import package
from reminder.__main__ import Application
from reminder.actions import Actions, local_functions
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
        self.profile.actions = {"onDetection": "controls.py:detect",
                                "afterConfirmation": "controls.py:confirm"}
        self.module = self.folder / "controls.py"
        self.audit = Audit(self.folder)

    def test_adjacent_module_and_package(self):
        self.module.write_text(
            "def detect(ctx):\n    assert ctx.line == 'test'\nconfirm = detect\n")
        actions = Actions(self.profile, local_functions(self.folder))
        q = Incidents(self.profile)
        item = q.receive({"Line": "test"}, 1, datetime.now())
        actions.run("onDetection", item, self.audit)
        self.assertIn("ACTION_DONE", next(self.folder.glob("*.log")).read_text())
        data = json.loads(self.source.read_text())
        data["actions"] = self.profile.actions
        profile = self.folder / "test.json"
        profile.write_text(json.dumps(data))
        exe = self.folder / "test.exe"
        exe.touch()
        package(exe, profile, self.folder)
        with ZipFile(next(self.folder.glob("*.zip"))) as archive:
            self.assertEqual(archive.namelist(), ["OneClickReminder.exe", "test.json", "controls.py"])

    def test_disabled_in_preview_and_demo(self):
        resolve = Mock()
        for demo in (False, True):
            self.profile.demo, self.profile.preview = demo, not demo
            self.assertFalse(Actions(self.profile, resolve).handlers)
        resolve.assert_not_called()

    def test_invalid_and_missing(self):
        with self.assertRaises(FileNotFoundError):
            Actions(self.profile, local_functions(self.folder))
        for invalid in ("../controls.py:click", "os.system", "C:/a.py:f"):
            self.profile.actions = {"onDetection": invalid}
            with self.assertRaises(ValueError):
                Actions(self.profile, local_functions(self.folder))

    def test_failure_logged_without_retry(self):
        handler = Mock(side_effect=RuntimeError("sensitive machine details"))
        actions = Actions(self.profile, lambda file, name: handler)
        item = Incidents(self.profile).receive({}, 1, datetime.now())
        with self.assertRaisesRegex(ValueError, "ACTION_FAILED"):
            actions.run("onDetection", item, self.audit)
        handler.assert_called_once()
        self.assertNotIn("sensitive", next(self.folder.glob("*.log")).read_text())
        handler.side_effect = SystemExit(1)
        with self.assertRaisesRegex(ValueError, "ACTION_FAILED"):
            actions.run("onDetection", item, self.audit)

    def test_dispatch_only_once_and_after_save(self):
        from concurrent.futures import ThreadPoolExecutor
        app = Application.__new__(Application)
        app.controller = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(app.controller.shutdown)
        app.incidents = Incidents(self.profile)
        app.stop = threading.Event()
        app.audit = self.audit
        app.events = queue.Queue()
        app.popup = Mock()
        calls = []
        app.actions = Actions(self.profile, lambda file, name: lambda ctx: calls.append(ctx.event))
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
