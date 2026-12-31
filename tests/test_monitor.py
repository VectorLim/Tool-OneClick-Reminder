import ctypes as ct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from reminder.config import LogFile, read_profile
from reminder.monitor import Reader, _create


class MonitorTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "EVENT.DAT"
        self.matches = []
        self.reader = Reader(LogFile(str(self.folder), "EVENT.DAT", "Screen unloaded"))

    def poll(self):
        self.reader.poll(lambda fields, n, when: self.matches.append(fields["Line"]))

    def append(self, data):
        with self.file.open("ab") as f:
            f.write(data)

    def test_partial_truncate_replace(self):
        with self.assertRaises(FileNotFoundError):
            self.poll()
        self.file.write_bytes(Path("tests/fixtures/EVENT.DAT").read_bytes())
        self.poll()
        self.append(b"\xc3")
        self.poll()
        self.append(b"\xa9 Screen Unloaded\r")
        self.poll()
        self.assertFalse(self.matches)
        self.append(b"\nScreen unloaded\n")
        self.poll()
        self.poll()
        self.assertEqual(self.matches, ["é Screen Unloaded", "Screen unloaded"])
        self.file.write_bytes(b"screen unloaded\n")
        self.poll()
        other = self.folder / "other"
        other.write_bytes(b"replacement Screen unloaded\n")
        other.replace(self.file)
        self.poll()
        self.assertEqual(len(self.matches), 4)

    def test_limit_resets_on_success_and_fires_once_per_streak(self):
        self.reader = Reader(LogFile(str(self.folder), "EVENT.DAT", "fail",
                                     failureLimit=2, resetContains="pass"))
        self.file.touch()
        self.poll()
        self.append(b"FAIL 1\nPASS\nfail 2\nnoise\n")
        self.poll()
        self.assertEqual(self.matches, [])
        self.append(b"fail 3\nfail 4\nfail 5\npass\nfail 6\nfail 7\n")
        self.poll()
        self.assertEqual(self.matches, ["fail 3", "fail 7"])

    def test_limit_without_success_marker_repeats_and_resets_on_replacement(self):
        self.reader = Reader(LogFile(str(self.folder), "EVENT.DAT", "fail", failureLimit=2))
        self.file.touch()
        self.poll()
        self.append(b"fail 1\n")
        self.poll()
        other = self.folder / "new"
        other.write_bytes(b"fail 2\nfail 3\nfail 4\nfail 5\n")
        other.replace(self.file)
        self.poll()
        self.assertEqual(self.matches, ["fail 3", "fail 5"])

    def test_invalid_limits_and_reset_markers(self):
        for value in (0, -1, True, 1.5, "2"):
            with self.assertRaisesRegex(ValueError, "failureLimit"):
                LogFile(".", "file", "fail", failureLimit=value)
        for value in ("", "pass\nnext", False):
            with self.assertRaises(ValueError):
                LogFile(".", "file", "fail", resetContains=value)
        with self.assertRaisesRegex(ValueError, "contains"):
            LogFile(".", "file", failureLimit=2)

    def test_exclusive_lock(self):
        self.file.touch()
        self.poll()
        self.append(b"Screen unloaded\n")
        handle = _create(str(self.file), 0x40000000, 0, None, 3, 0, None)
        self.assertNotEqual(handle, ct.c_void_p(-1).value)
        try:
            with self.assertRaises(PermissionError):
                self.poll()
        finally:
            ct.windll.kernel32.CloseHandle(ct.c_void_p(handle))
        self.poll()
        self.assertEqual(self.matches, ["Screen unloaded"])

    def test_feeder_rotation(self):
        cfg = read_profile(next(Path("apps/special-material-manager").glob("*.json"))).logFile
        cfg.directory = str(self.folder)
        self.reader = Reader(cfg)
        for name in ("20261216120000", "bad", "20261216120100"):
            path = self.folder / f"SpecialMaterialManagerAUTOLOG_{name}.LOG"
            path.write_text(cfg.contains + "\n")
            self.poll()
        self.assertEqual(self.matches, [cfg.contains])

    def test_read_existing_last_write(self):
        self.reader = Reader(LogFile(str(self.folder), "*", "A", selectLatestBy="lastWrite",
                                     readExisting=True, encoding="iso-8859-1"))
        self.file.write_bytes(b"A\xe9\n")
        self.poll()
        self.assertEqual(self.matches, ["Aé"])
