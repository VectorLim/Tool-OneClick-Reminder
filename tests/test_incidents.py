import unittest
from datetime import datetime
from unittest.mock import patch

from reminder.config import Profile
from reminder.incidents import DEBUG, Incidents
from reminder.formatting import runs, plain


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.q = Incidents(Profile("Test", ["Check", "Verify"], requireWwid=True))
        self.q.receive({}, 1, datetime.now())
        self.q.current.started = 0

    def test_pending_and_saving(self):
        self.q.receive({}, 2, datetime.now())
        self.assertEqual(self.q.current.count, 2)
        self.assertFalse(self.q.can_confirm("12345678", {0}))
        self.assertFalse(self.q.can_confirm("１２３４５６７８", {0, 1}))
        self.assertTrue(self.q.can_confirm(DEBUG, set()))
        self.q.begin("00123456", {0, 1})
        self.q.receive({}, 3, datetime.now())
        self.q.saved("00123456")
        self.assertEqual(self.q.current.number, 3)
        self.assertEqual(self.q.autofill, "00123456")
        self.q.saved(DEBUG)
        self.assertEqual(self.q.autofill, "")

    def test_fixed_expiry(self):
        with patch("reminder.incidents.time.monotonic") as clock:
            clock.return_value = 1
            self.q.saved("00123456")
            self.q.receive({}, 2, datetime.now())
            clock.return_value = 100
            self.q.saved("00123456")
            clock.return_value = 1801
            self.assertEqual(self.q.autofill, "")

    def test_formatting(self):
        parts = list(runs("A<br><strong><i>B &amp; C</i></strong>"))
        self.assertEqual("".join(t for t, _, _ in parts), "A\nB & C")
        self.assertIn(("B & C", None, {"bold", "italic"}), parts)

    def test_character_size_and_nested_style(self):
        value = "A<size=32><b><i>B</i>C</b></size>D"
        self.assertEqual(plain(value), "ABCD")
        self.assertEqual(list(runs(value, 12)), [
            ("A", 12, set()), ("B", 32, {"bold", "italic"}),
            ("C", 32, {"bold"}), ("D", 12, set())])
        with self.assertRaises(ValueError):
            Profile("Test", "<size=0>A</size>")
