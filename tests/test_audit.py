import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from reminder.audit import Audit
from reminder.incidents import Incident


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.log = Audit(self.folder)
        self.item = Incident("Error", 2, datetime.now(), shown=datetime.now())

    def records(self):
        return "".join(p.read_text() for p in sorted(self.folder.glob("*.log")))

    def test_legacy_recovery_once(self):
        self.log.write("POPUP | " + self.item.identity, when=datetime.now() - timedelta(days=2))
        self.log.start("Started (test)")
        self.log.start("Started (test)")
        self.assertEqual(self.records().count("UNRESOLVED"), 1)
        self.assertIn("StoppedAt=UNKNOWN", self.records())

    def test_retry_on_save(self):
        with patch.object(self.log, "write", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.log.show(self.item)
        self.log.finish(self.item, "RESOLVED", "00123456", "00:00:02 (2.0s)", {"a": "manual"})
        self.log.start("Started (test)")
        self.assertEqual(self.records().count("State=ON"), 1)
        self.assertIn("RESOLVED | WWID=00123456", self.records())
        self.assertNotIn("UNRESOLVED", self.records())
