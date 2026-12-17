import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path

from reminder.config import read_profile
from reminder.incidents import Incidents
from reminder.popup import Popup


class PopupTests(unittest.TestCase):
    def test_manual_confirmation_and_expiry(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        for path in Path("machines").glob("*/*.json"):
            q = Incidents(read_profile(path))
            calls = []
            popup = Popup(root, q, lambda code, tasks: calls.append(code))
            q.receive({}, 1, datetime.now())
            popup.sync()
            root.update()
            self.assertTrue(popup.window.attributes("-topmost"))
            self.assertTrue(popup.entry.winfo_ismapped())
            popup.entry.insert(0, "0012345")
            popup.entry.insert("end", "A")
            popup.entry.insert("end", "６")
            self.assertEqual(popup.value.get(), "0012345")
            self.assertEqual(popup.button["state"], "disabled")
            popup.entry.event_generate("<Return>")
            popup.button.invoke()
            self.assertFalse(calls)
            popup.entry.insert("end", "6")
            popup.entry.insert("end", "7")
            self.assertEqual(popup.value.get(), "00123456")
            popup.entry.delete(7)
            self.assertEqual(popup.button["state"], "disabled")
            popup.entry.delete(0, "end")
            popup.entry.insert(0, "123456789")
            popup.entry.insert(0, "12345a78")
            self.assertEqual(popup.value.get(), "")
            popup.entry.insert(0, "00123456")
            self.assertEqual(popup.button["state"], "normal")
            popup.button.invoke()
            self.assertEqual(calls, ["00123456"])
            q.saved(calls[0])
            q.receive({}, 2, datetime.now())
            popup.sync()
            self.assertEqual(popup.value.get(), "00123456")
            q.expires = 0
            popup.sync()
            self.assertEqual(popup.value.get(), "")
            popup.value.set("12")
            popup.sync()
            self.assertEqual(popup.value.get(), "12")
            popup.window.withdraw()
