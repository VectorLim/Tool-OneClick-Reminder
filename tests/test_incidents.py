import unittest
from datetime import datetime
from unittest.mock import patch

from reminder.config import Profile
from reminder.incidents import DEBUG, Incidents, runs


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.q = Incidents(Profile("Test", [{"id": "a", "instruction": "Check"},
                                            {"id": "b", "instruction": "Verify"}]))
        self.q.receive({}, 1, datetime.now())
        self.q.current.started = 0

    def test_pending_and_saving(self):
        self.q.receive({}, 2, datetime.now())
        self.assertEqual(self.q.current.count, 2)
        self.assertFalse(self.q.can_confirm("12345678", {"a"}))
        self.assertFalse(self.q.can_confirm("１２３４５６７８", {"a", "b"}))
        self.assertTrue(self.q.can_confirm(DEBUG, set()))
        self.q.begin("00123456", {"a", "b"})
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
        self.assertEqual("".join(t for t, _ in parts), "A\nB & C")
        self.assertIn(("B & C", {"strong", "i"}), parts)
