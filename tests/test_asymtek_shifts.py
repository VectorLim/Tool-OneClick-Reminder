"""Offline shift escalation and production reader-to-popup checks."""
import json
import tempfile
import threading
import time
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from apps.asymtek import Detector
from apps.asymtek.shifts import ShiftCounter
from reminder.__main__ import Application, workflow
from reminder.audit import Audit
from reminder.config import read_profile
from tests.test_asymtek import PROFILE, GO, END, MISS, DWV, FWM, PRESSURE, line


class ShiftTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.audit = Audit(self.base)
        self.profile = read_profile(PROFILE)
        self.profile.logFile.directory = folder.name

    def test_overnight_restart_and_boundary_reset(self):
        with patch("apps.asymtek.shifts.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 31, 18, 59, 59)
            shift = ShiftCounter(self.profile.app, self.audit)
            self.assertEqual(shift.start, datetime(2026, 12, 31, 7))
            shift.record("DWV")
            clock.now.return_value = datetime(2026, 12, 31, 19)
            shift.record("FWM")
            self.assertFalse(shift.direct())
            shift.record("Prompted Setup")
            clock.now.return_value = datetime(2027, 1, 1, 0, 2)
            restored = ShiftCounter(self.profile.app, self.audit)
            self.assertEqual((restored.failures, restored.setups), (1, 1))
            self.assertEqual(restored.summary, "DWV: 0   FWM: 1")
            restored.record("DWV")
            self.assertTrue(restored.direct())
            restored.record("Prompted Setup")
            clock.now.return_value = datetime(2027, 1, 1, 6, 59, 59)
            self.assertTrue(ShiftCounter(self.profile.app, self.audit).locked())
            clock.now.return_value = datetime(2027, 1, 1, 7)
            self.assertFalse(restored.locked())
            self.assertEqual(restored.summary, "DWV: 0   FWM: 0")
            self.assertFalse(restored.direct())
            self.assertFalse(ShiftCounter(self.profile.app, self.audit).locked())

    def test_json_limits_and_invalid_values(self):
        profile = self.base / PROFILE.name
        data = json.loads(PROFILE.read_text())
        data["asymtek"].update(fwmFailureLimit=4, shiftStart="06:30", shiftHours=8,
                               shiftFailureLimit=3, promptedSetupLimit=1)
        profile.write_text(json.dumps(data))
        shift = ShiftCounter(read_profile(profile).app)
        self.assertEqual(shift.shift_start(datetime(2026, 12, 1, 6, 29)), datetime(2026, 11, 30, 22, 30))
        for _ in range(2):
            shift.record("DWV")
        self.assertFalse(shift.direct())
        shift.record("FWM")
        self.assertTrue(shift.direct())
        shift.record("Prompted Setup")
        self.assertTrue(shift.locked())
        for field, value in [("shiftStart", "24:00"), ("shiftStart", "07:60"), ("shiftStart", 7),
                             ("shiftHours", 5), ("shiftHours", 0), ("shiftFailureLimit", False),
                             ("promptedSetupLimit", -1), ("shiftLimit", 3)]:
            modified = {**data, "asymtek": {**data["asymtek"], field: value}}
            profile.write_text(json.dumps(modified))
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                read_profile(profile)

    def test_first_awfc_fallback_counts_and_l2_stops_abort(self):
        ui = Mock()
        ui.open_prompted_setup.return_value = (Mock(), "Prompted", 7)
        d = Detector(self.profile.app, ui, self.audit)
        d.caught_up.set()
        d.match(line(GO))
        d.match(line(PRESSURE))
        self.assertIsNone(d.match(line(FWM)))
        d.match(line(END))
        self.assertEqual(d.shift.failures, 1)
        ui.dialogs.side_effect = [["FLUX VALVE FLOWRATE CALIBRATION"], [], []]
        d._phase = "failed"
        d.settings.return_to_run_after_awfc = False
        d._watch_awfc_and_return(7, threading.Event(), threading.Event(), Mock())
        self.assertEqual(d.shift.setups, 1)
        d.match(line(GO))
        d.match(line(DWV))
        d.match(line(END))
        with patch.object(d, "_start_awfc_watcher"):
            d.on_confirm(Mock(), Mock(), Mock(), threading.Event())
        self.assertEqual(ui.open_prompted_setup.call_count, 2)
        d.match(line(GO))
        for _ in range(2):
            self.assertIsNone(d.match(line(MISS)))
        self.assertEqual(d.match(line(MISS))["ReminderOnly"], "l2")
        self.assertIsNone(d.take_action())
        self.assertIsNone(d.match(line(PRESSURE)))
        self.assertIsNone(d.match(line(END)))
        ui.abort_fwm.assert_not_called()

    def test_live_reader_combined_failures_and_popup_only(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        path = self.base / datetime.now().strftime("%Y%m%d.log")
        path.touch()

        def wait(check):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                root.update()
                if check():
                    return
                time.sleep(.01)
            self.fail((app.status, app.warning, app.popup.error["text"]))

        with patch("reminder.__main__.Tray"), patch("apps.asymtek.fluidmove.Fluidmove") as factory:
            ui = factory.return_value
            ui.normal_run.return_value = False
            ui.redirect.return_value = None
            ui.open_prompted_setup.return_value = (Mock(), "Prompted", 7)
            ui.dialogs.return_value = []
            app = Application(root, "Test", self.profile, self.audit, "Started (test)", workflow(PROFILE.name))
            try:
                wait(lambda: app.status.startswith("Listening"))
                for index, event in enumerate([DWV, FWM, DWV, FWM, DWV], 1):
                    with path.open("ab") as stream:
                        for entry in (GO, event, END):
                            stream.write(line(entry, f"09:0{index}:00").encode())
                    wait(app.popup.window.winfo_ismapped)
                    self.assertIn(f"DWV: {(index+1)//2}   FWM: {index//2}", app.popup.timestamp["text"])
                    text = app.popup.rows[0][1].text.get("1.0", "end-1c")
                    if index >= 4:
                        self.assertEqual(app.popup.active.title, "L2 ASSISTANCE REQUIRED")
                        self.assertIn("troubleshoot repeated DWV/FWM failures", text)
                        self.assertIn("Suggest to down the tool for checking.", text)
                        self.assertIsNone(app.incidents.current.node.action)
                    else:
                        self.assertIn("AWFC" if index == 1 else "Prompted Setup", text)
                    app.popup.button.invoke()
                    wait(lambda: not app.incidents.pending)
                    self.assertEqual(ui.redirect.call_count, 1)
                    self.assertEqual(ui.open_prompted_setup.call_count, min(index - 1, 2))
                self.assertEqual((app.detector.shift.failures, app.detector.shift.setups), (5, 2))
                ui.abort_fwm.assert_not_called()
                ui.return_to_run.assert_not_called()
            finally:
                app.send("stop")
                wait(lambda: any("Exited" in p.read_text() for p in self.base.glob("oneclick-*.log")))
                for timer in root.tk.call("after", "info"):
                    root.after_cancel(timer)
