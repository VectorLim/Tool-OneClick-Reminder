import tkinter as tk
from tkinter.font import Font
import unittest
from unittest.mock import patch
from datetime import datetime
from pathlib import Path

from reminder.config import Profile, read_profile
from reminder.incidents import Incidents
from reminder.popup import Popup


class PopupTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        for timer in self.root.tk.call("after", "info"):
            self.root.after_cancel(timer)
        self.root.destroy()

    def test_match_fields_in_heading_and_checklist(self):
        profile = Profile("<i>{Station}</i>: {Failure|Unknown}", [
            "Check <b>{Station}</b> at {Path}", "{Line}<br>{Missing}"])
        q = Incidents(profile)
        popup = Popup(self.root, q, self.fail)
        fields = {"Station": "A", "Path": "tool.log", "Line": "<b>&amp; {Station}"}
        first = q.receive(fields, 1, datetime.now())
        fields["Station"] = "B"
        q.receive(fields, 2, datetime.now())
        popup.sync()
        self.root.update()
        self.assertEqual(first.title, "A: Unknown")
        self.assertEqual(popup.title.text.get("1.0", "end-1c"), first.title)
        self.assertEqual([label.text.get("1.0", "end-1c") for _, label in popup.rows],
                         ["Check A at tool.log", "<b>&amp; {Station}\n{Missing}"])

    @patch("reminder.popup.high_contrast", return_value=False)
    def test_banner_and_character_formatting(self, contrast):
        profile = Profile("Test", "A<size=34><b><i>B</i></b></size>C")
        q = Incidents(profile)
        popup = Popup(self.root, q, self.fail)
        q.receive({}, 1, datetime.now())
        popup.sync()
        self.root.update()
        self.assertFalse(popup.entry.winfo_ismapped())
        self.assertEqual(popup.button["state"], "normal")
        banner = popup.banner
        for background, foreground in ((popup.red, popup.white), (popup.white, popup.red)):
            self.assertEqual(banner["bg"], background)
            triangles = [i for i in banner.find_all() if banner.type(i) == "polygon"]
            self.assertEqual(len(triangles), 2)
            for i in banner.find_all():
                mark = banner.type(i) == "text" and banner.itemcget(i, "text") == "!"
                self.assertEqual(banner.itemcget(i, "fill"), background if mark else foreground)
            popup.flash()
        text = popup.rows[0][1].text
        def font_at(index):
            tag, = text.tag_names(index)
            return Font(root=self.root, font=text.tag_cget(tag, "font")).actual()
        a, b, c = map(font_at, ("1.0", "1.1", "1.2"))
        self.assertEqual(a, c)
        self.assertGreater(b["size"], a["size"])
        self.assertEqual((b["weight"], b["slant"]), ("bold", "italic"))
        self.assertEqual(text.yview(), (0.0, 1.0))

    def test_manual_confirmation_and_expiry(self):
        root = self.root
        for path in Path("apps").glob("*/*.json"):
            q = Incidents(read_profile(path))
            calls = []
            popup = Popup(root, q, lambda code, tasks: calls.append(code))
            q.receive({}, 1, datetime.now())
            popup.sync()
            root.update()
            self.assertTrue(popup.window.attributes("-topmost"))
            if path.parent.name == "asymtek":
                self.assertFalse(popup.entry.winfo_ismapped())
                popup.button.invoke()
                self.assertEqual(calls, [""])
                popup.window.withdraw()
                continue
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
