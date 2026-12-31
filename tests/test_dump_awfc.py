import ctypes as c
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.asymtek import dump_awfc as inspector


class InspectorTests(unittest.TestCase):
    def test_same_timestamp_and_step_never_replace_a_dump(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(inspector, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "fixed"
            first = inspector.save(Path(tmp), 1, {"pid": 123})
            second = inspector.save(Path(tmp), 1, {"pid": 456})
            self.assertNotEqual(first, second)
            self.assertEqual(json.loads(first.read_text()), {"pid": 123, "step": 1})
            self.assertEqual(json.loads(second.read_text()), {"pid": 456, "step": 1})

    def test_native_button_on_isolated_test_window(self):
        user = inspector.USER
        create = user.CreateWindowExW
        create.restype = c.c_void_p
        create.argtypes = [c.c_uint, c.c_wchar_p, c.c_wchar_p, c.c_uint] + [c.c_int] * 4 + [c.c_void_p] * 4
        root = create(0, "Static", "Fluidmove - Production Window", 0x98000000,
                      -30000, -30000, 200, 100, None, None, None, None)
        self.assertTrue(root)
        self.addCleanup(user.DestroyWindow, c.c_void_p(root))
        button = create(0, "Button", "Run to End", 0x50000003, 5, 5, 120, 30, root, 987, None, None)
        self.assertTrue(button)
        native = inspector.windows
        with patch.object(inspector, "windows", lambda parent=None: [root] if parent is None else native(parent)):
            data = inspector.snapshot()
        self.assertEqual(data["pid"], os.getpid())
        item, = [row for row in data["windows"] if row["hwnd"] == button]
        self.assertEqual((item["parent_or_owner"], item["control_id"], item["text"]), (root, 987, "Run to End"))
        self.assertTrue(item["visible"] and item["enabled"])
        self.assertEqual(user.SendMessageW(c.c_void_p(button), 0x00F0, 0, 0), 0)  # BM_GETCHECK

    def test_native_prompt_retries_same_step_and_cancel_stops(self):
        with patch.object(inspector, "bind") as bind, patch.object(inspector.time, "sleep"), \
                patch.object(inspector, "snapshot") as snapshot, patch.object(inspector, "save") as save:
            prompt = bind.return_value
            prompt.side_effect = [1, 1, 2]
            snapshot.side_effect = [RuntimeError("missing window"), {"pid": 12, "windows": []}]
            save.return_value = Path("first.json")
            inspector.main()
            self.assertEqual(snapshot.call_count, 2)
            self.assertEqual(save.call_count, 1)
            self.assertEqual(save.call_args.args[1], 1)
            self.assertIn("missing window", prompt.call_args_list[1].args[1])
            self.assertIn("first.json", prompt.call_args.args[1])
            self.assertIn("step 2", prompt.call_args.args[1])

    def test_no_target(self):
        with patch.object(inspector, "windows", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "Show one Fluidmove"):
                inspector.snapshot()
