import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from build import EXE, package
from reminder.windows import task_xml


class PackageTests(unittest.TestCase):
    def test_two_files(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            exe = base / EXE
            exe.write_bytes(b"sample")
            profile = next(Path("machines").glob("*/*.json"))
            package(exe, profile, base)
            with ZipFile(next(base.glob("*.zip"))) as archive:
                self.assertEqual(archive.namelist(), [EXE, profile.name])
                self.assertEqual(archive.read(profile.name), profile.read_bytes())

    def test_schedule(self):
        exe = Path("C:/Operator & Maintenance") / EXE
        xml = ElementTree.fromstring(task_xml(exe, "S-1-5-21-1234"))
        for key, value in (("Command", str(exe)), ("Arguments", "--check"),
                           ("Interval", "PT1H"), ("LogonType", "InteractiveToken"),
                           ("ExecutionTimeLimit", "PT0S")):
            self.assertEqual(xml.findtext(".//{*}" + key), value)
        self.assertIsNotNone(xml.find(".//{*}LogonTrigger"))

    def test_built_releases(self):
        if not Path("build", EXE).exists():
            self.skipTest("Run build.py --all to check built ZIPs.")
        exe = Path("build", EXE).read_bytes()
        offset = struct.unpack_from("<I", exe, 60)[0]
        self.assertEqual(exe[offset:offset+6], b"PE\0\0\x4c\x01")
        for profile in Path("machines").glob("*/*.json"):
            with ZipFile(Path("dist") / f"OneClickReminder-{profile.parent.name}-win-x86.zip") as archive:
                self.assertEqual(archive.namelist(), [EXE, profile.name])
                self.assertEqual(archive.read(EXE), exe)
                self.assertEqual(archive.read(profile.name), profile.read_bytes())
