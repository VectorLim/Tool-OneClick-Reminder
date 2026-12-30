import json
import tempfile
import time
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from reminder.__main__ import Application
from reminder.audit import Audit
from reminder.config import read_profile
from reminder.incidents import Incidents
from reminder.workflow import END, Node


class ChainTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.path = self.base / "test.json"
        self.data = {
            "title": "Inspect", "instruction": "Inspect station", "requireWwid": True,
            "logFile": {"directory": str(self.base), "filePattern": "sample.log", "contains": "START"},
            "steps": {"verify": {"title": "Verify", "instruction": "Check result"},
                      "retry": {"title": "Retry", "instruction": "Try again"}},
        }
        self.start = Node("start")
        check = Mock(side_effect=[RuntimeError("Simulated failure"), self.start, END])
        retry = Node("retry", action=check)
        retry.on_error = retry
        self.start.next = Node("verify", action=check, on_error=retry)

    def profile(self):
        self.path.write_text(json.dumps(self.data))
        return read_profile(self.path)

    def test_invalid_link(self):
        del self.data["steps"]["retry"]
        with self.assertRaisesRegex(ValueError, "Missing popup text"):
            Incidents(self.profile(), self.start)

    def test_confirm_only_keeps_checklist(self):
        del self.data["requireWwid"]
        self.data["instruction"] = ["Check A", "Check B"]
        q = Incidents(self.profile())
        q.receive({}, 1, datetime.now())
        self.assertFalse(q.can_confirm("", {0}))
        self.assertTrue(q.can_confirm("", {0, 1}))
        self.assertFalse(q.can_confirm("19570831", {0, 1}))

    def test_popup_action_retry_loop_and_finish(self):
        p = self.profile()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        def cancel_callbacks():
            for timer in root.tk.call("after", "info"):
                root.after_cancel(timer)
        self.addCleanup(cancel_callbacks)
        audit = Audit(self.base)
        with patch("reminder.__main__.Tray"), patch("reminder.__main__.follow"):
            app = Application(root, "Test", p, audit, "Started (test)", self.start)
            self.addCleanup(app.controller.shutdown)
            popup = app.popup

            def wait(predicate):
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    root.update()
                    if predicate():
                        return
                    time.sleep(.01)
                self.fail(f"Timed out, status={app.status}, warning={app.warning}")

            def step(name):
                wait(lambda: popup.active and popup.active.step == name and not popup.active.resolved)
                return popup.active

            app.send("match", ({"Line": "test"}, 1, datetime.now()))
            first = step("start")
            popup.entry.insert(0, "00123456")
            popup.button.invoke()
            step("verify")
            self.assertFalse(popup.entry.winfo_ismapped())
            self.assertFalse(popup.instruction.winfo_ismapped())
            self.assertEqual(popup.value.get(), "")
            popup.button.invoke()
            retry = step("retry")
            self.assertEqual(popup.button["text"], "Confirm")
            self.assertEqual(retry.chain, first.key)
            popup.button.invoke()
            again = step("start")
            self.assertNotEqual(again.key, first.key)
            self.assertTrue(popup.entry.winfo_ismapped())
            self.assertEqual(popup.value.get(), "00123456")
            popup.button.invoke()
            step("verify")
            popup.button.invoke()
            wait(lambda: not app.incidents.current)
            app.send("stop")
            wait(lambda: "Exited" in next(self.base.glob("*.log")).read_text())
            records = next(self.base.glob("*.log")).read_text()
            self.assertEqual(records.count("POPUP |"), 5)
            self.assertEqual(records.count("RESOLVED | WWID=NONE"), 3)
            self.assertEqual(records.count("ACTION_FAILED"), 1)
            self.assertEqual(records.count("ACTION_DONE"), 2)
            self.assertEqual(records.count("State=OFF"), 5)
