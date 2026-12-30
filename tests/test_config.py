import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from reminder.config import adjacent, read_profile

PROFILES = sorted(Path("apps").glob("*/*.json"))


class ConfigTests(unittest.TestCase):
    def test_real_profiles(self):
        for file in PROFILES:
            profile = read_profile(file)
            self.assertEqual(profile.output(file.parent), file.parent)
            self.assertEqual(profile.logFile.pollIntervalMs, 200 if file.parent.name == "asymtek" else 500)
            self.assertFalse(profile.logFile.readExisting)
            self.assertTrue(profile.instructions)

    def test_compiled_app_settings_follow_json_not_folder(self):
        from apps.asymtek import Settings
        with TemporaryDirectory() as directory:
            path = Path(directory) / "machine.json"
            for source in PROFILES:
                path.write_bytes(source.read_bytes())
                profile = read_profile(path)
                if source.parent.name == "asymtek":
                    self.assertIsInstance(profile.app, Settings)
                else:
                    self.assertIsNone(profile.app)

    def test_one_file_and_overrides(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            with self.assertRaises(ValueError):
                adjacent(base)
            path = base / "a.json"
            data = json.loads(PROFILES[0].read_text())
            data.update(preview=False, logsDirectory="custom")
            path.write_text(json.dumps(data))
            p = read_profile(adjacent(base), demo=True, preview=True)
            self.assertEqual(p.output(base), base / "custom" / "demo")
            data["instruction"] = [{"id": "old", "checker": "old.dll"}]
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                read_profile(path)
            path.write_text("{")
            with self.assertRaises(ValueError):
                read_profile(path)
            (base / "b.json").touch()
            with self.assertRaises(ValueError):
                adjacent(base)

    def test_minimal_profile(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "app.json"
            data = {"title": "Check", "instruction": "Verify",
                    "logFile": {"directory": ".", "filePattern": "evt", "contains": "CHECK"}}
            path.write_text(json.dumps(data))
            p = read_profile(path)
            self.assertFalse(p.requireWwid or p.demo or p.preview or p.logFile.readExisting)
            for obsolete in ("confirmText", "next", "actions", "onError", "tasks"):
                path.write_text(json.dumps({**data, obsolete: "obsolete"}))
                with self.assertRaises(ValueError):
                    read_profile(path)
