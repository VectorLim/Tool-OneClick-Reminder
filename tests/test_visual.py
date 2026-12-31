import unittest
from unittest.mock import Mock, patch

from automation import visual
from automation.windows import Navigation, _Rect, _Window
from reminder.workflow import ActionWarning


class VisualListTests(unittest.TestCase):
    def test_rendered_rows_require_one_complete_match(self):
        item = "Auto Flux Flowrate Calibration"
        font = visual._gdi.GetStockObject(visual.DEFAULT_GUI_FONT)
        rows = [(5, 0, 24), (6, 24, 48), (7, 48, 72)]
        with visual._surface(None, 360, 72) as (dc, _):
            self.assertTrue(visual._gdi.SelectObject(dc, font))
            for labels, matches in [
                (["Purge", item, item + " Test"], 1),
                (["Purge", item + " Test", "Flux Weight Verification"], 0),
                ([item, "Purge", item], 2),
            ]:
                self.assertTrue(visual._gdi.PatBlt(dc, 0, 0, 360, 72, visual.WHITENESS))
                for label, (_, top, _) in zip(labels, rows):
                    self.assertTrue(visual._gdi.TextOutW(dc, 3, top + 2, label, len(label)))
                if matches == 1:
                    self.assertEqual(visual._match(dc, 360, 72, font, item, rows), 6)
                else:
                    with self.assertRaisesRegex(ActionWarning, f"{matches} visual matches"):
                        visual._match(dc, 360, 72, font, item, rows)

    def test_custom_list_uses_visible_rows_not_string_messages(self):
        box = _Window(1)
        box.send_message_timeout = Mock(side_effect=[13, 2])
        with patch("automation.windows._user32.GetWindowLongW", return_value=0x10), \
                patch("automation.windows.list_labels", return_value=None), \
                patch("automation.windows.find_visible_item", return_value=4) as find:
            self.assertEqual(box.find_item("Calibration"), 4)
        find.assert_called_once_with(box, "Calibration", 13, 2)

    def test_accessible_labels_skip_pixels_and_require_matching_bounds(self):
        box = _Window(1)
        box.send_message_timeout = Mock(side_effect=[2, 0] * 3)
        box.item_rect = Mock(return_value=_Rect(0, 20, 200, 40))
        box.client_to_screen = Mock(return_value=(110, 40))
        labels = [("Purge", (10, 10, 200, 20)), ("Calibration", (10, 30, 200, 20))]
        with patch.object(box, "custom_rows", return_value=True), \
                patch("automation.windows.list_labels", return_value=labels), \
                patch("automation.windows.find_visible_item") as visual_match:
            self.assertEqual(box.find_item("Calibration"), 1)
            box.client_to_screen.return_value = (110, 20)
            with self.assertRaisesRegex(ActionWarning, "location"):
                box.find_item("Calibration")
            labels[0] = ("Calibration", (10, 10, 200, 20))
            with self.assertRaisesRegex(ActionWarning, "2 matches"):
                box.find_item("Calibration")
            visual_match.assert_not_called()

    def test_private_font_without_reported_handle(self):
        item = "Auto Flux Flowrate Calibration"
        for face, height, quality in (("Tahoma", 11, 0), ("Arial", 11, 3), ("Arial", 11, 4),
                                      ("MS Sans Serif", 12, 0), ("Segoe UI", 14, 5)):
            with self.subTest(face=face, quality=quality), visual._surface(None, 300, 32) as (dc, _):
                font = visual._gdi.CreateFontW(-height, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, quality, 0, face)
                self.assertTrue(font)
                self.addCleanup(visual._gdi.DeleteObject, font)
                self.assertTrue(visual._gdi.SelectObject(dc, font))
                self.assertTrue(visual._gdi.PatBlt(dc, 0, 0, 300, 32, visual.WHITENESS))
                self.assertTrue(visual._gdi.TextOutW(dc, 1, 1, item, len(item)))
                self.assertEqual(visual._match(dc, 300, 32, 0, item, [(0, 0, 16), (1, 16, 32)]), 0)

    def test_private_font_in_compact_and_scaled_layouts(self):
        item = "Auto Flux Flowrate Calibration"
        for width, row, size in [(240, 14, 9), (576, 34, 22)]:
            with self.subTest(size=size), visual._surface(None, width, row * 2) as (dc, _):
                font = visual._gdi.CreateFontW(-size, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Arial")
                self.assertTrue(font)
                self.addCleanup(visual._gdi.DeleteObject, font)
                self.assertTrue(visual._gdi.SelectObject(dc, font))
                self.assertTrue(visual._gdi.PatBlt(dc, 0, 0, width, row * 2, visual.WHITENESS))
                self.assertTrue(visual._gdi.TextOutW(dc, 3, row + 1, item, len(item)))
                rows = [(3, 0, row), (4, row, row * 2)]
                self.assertEqual(visual._match(dc, width, row * 2, 0, item, rows), 4)

    def test_blank_capture_reports_no_detail_instead_of_a_font_mismatch(self):
        with visual._surface(None, 300, 32) as (dc, _):
            self.assertTrue(visual._gdi.PatBlt(dc, 0, 0, 300, 32, visual.WHITENESS))
            with self.assertRaisesRegex(ActionWarning, "blank"):
                visual._match(dc, 300, 32, 0, "Calibration", [(0, 0, 16), (1, 16, 32)])

    def test_reordered_custom_row_blocks_click(self):
        ui = Navigation(Mock())
        box = Mock()
        box.custom_rows.return_value = True
        box.find_item.side_effect = [1, 2]
        box.item_rect.return_value = _Rect(0, 20, 100, 40)
        box.client_to_screen.return_value = (50, 30)
        box.rectangle.return_value = _Rect(0, 0, 100, 100)
        ui.control = Mock(return_value=box)
        frame = (Mock(), "Setup", 7)
        ui.frame = Mock(return_value=frame)
        with patch("automation.windows._set_cursor_pos"), patch("automation.windows._mouse_event") as mouse:
            with self.assertRaisesRegex(ActionWarning, "list changed"):
                ui.double_click_item(frame, "scripts", "Setup", "Calibration", Mock())
        box.select.assert_not_called()
        mouse.assert_not_called()

    def test_row_moves_between_clicks_on_offset_monitor(self):
        ui = Navigation(Mock())
        box = Mock()
        box.custom_rows.return_value = True
        box.find_item.return_value = 1
        box.item_rect.side_effect = [_Rect(0, 20, 100, 40)] * 2 + [_Rect(0, 0, 100, 20)]
        box.client_to_screen.side_effect = lambda p: (p[0] - 800, p[1] + 100)
        box.rectangle.return_value = _Rect(-800, 100, -700, 200)
        ui.control = Mock(return_value=box)
        frame = (Mock(), "Setup", 7)
        ui.frame = Mock(return_value=frame)
        ui.desktop = Mock()
        ui.desktop.from_point.return_value = box
        with patch("automation.windows._set_cursor_pos") as move, \
                patch("automation.windows._get_cursor_pos", return_value=(-750, 130)), \
                patch("automation.windows._mouse_event") as mouse, patch("automation.windows.time.sleep"):
            with self.assertRaisesRegex(ActionWarning, "list moved"):
                ui.double_click_item(frame, "scripts", "Setup", "Calibration", Mock())
        move.assert_called_once_with((-750, 130))
        self.assertEqual([c.args[0] for c in mouse.call_args_list], [2, 4])
