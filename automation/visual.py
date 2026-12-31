"""Match a complete visible ListBox label using the control's Windows font."""
import ctypes as ct
from contextlib import contextmanager
from ctypes import wintypes as w
from itertools import product

from reminder.workflow import ActionWarning

_user = ct.WinDLL("user32", use_last_error=True)
_gdi = ct.WinDLL("gdi32", use_last_error=True)
_user.GetDC.argtypes = [w.HWND]
_user.GetDC.restype = w.HDC
_user.ReleaseDC.argtypes = [w.HWND, w.HDC]
_user.GetClientRect.argtypes = [w.HWND, ct.POINTER(w.RECT)]
_gdi.CreateCompatibleDC.argtypes = [w.HDC]
_gdi.CreateCompatibleDC.restype = w.HDC
_gdi.CreateDIBSection.argtypes = [w.HDC, ct.c_void_p, w.UINT, ct.POINTER(ct.c_void_p), w.HANDLE, w.DWORD]
_gdi.CreateDIBSection.restype = w.HBITMAP
_gdi.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
_gdi.SelectObject.restype = w.HGDIOBJ
_gdi.DeleteObject.argtypes = [w.HGDIOBJ]
_gdi.DeleteDC.argtypes = [w.HDC]
_gdi.GetStockObject.argtypes = [ct.c_int]
_gdi.GetStockObject.restype = w.HGDIOBJ
_gdi.CreateFontW.argtypes = [ct.c_int] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]
_gdi.CreateFontW.restype = w.HFONT
_gdi.BitBlt.argtypes = [w.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int, w.HDC, ct.c_int, ct.c_int, w.DWORD]
_gdi.PatBlt.argtypes = [w.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int, w.DWORD]
_gdi.TextOutW.argtypes = [w.HDC, ct.c_int, ct.c_int, w.LPCWSTR, ct.c_int]
_gdi.GetTextExtentPoint32W.argtypes = [w.HDC, w.LPCWSTR, ct.c_int, ct.POINTER(w.SIZE)]

WM_GETFONT = 0x0031
DEFAULT_GUI_FONT = 17
SRCCOPY = 0x00CC0020
WHITENESS = 0x00FF0062
FONT_FACES = ("Arial", "MS Sans Serif", "Microsoft Sans Serif", "Tahoma", "Segoe UI")
FONT_QUALITIES = (0, 3, 4, 5)  # Default, non-antialiased, antialiased, ClearType.


@contextmanager
def _surface(source, width, height):
    # Top-down 32-bit BI_RGB bitmap. Only the list client area is held in memory.
    header = (w.DWORD * 10)(40, width, -height, (32 << 16) | 1)
    bits = ct.c_void_p()
    dc = _gdi.CreateCompatibleDC(source)
    if not dc:
        raise ct.WinError(ct.get_last_error())
    bitmap = _gdi.CreateDIBSection(source, header, 0, ct.byref(bits), None, 0)
    try:
        if not bitmap or not _gdi.SelectObject(dc, bitmap):
            raise ct.WinError(ct.get_last_error())

        def pixels(lines=height, *, bgra=False):
            if not _gdi.GdiFlush():
                raise RuntimeError("Cannot read list pixels.")
            raw = ct.string_at(bits, width * lines * 4)
            return raw if bgra else raw[1::4]

        yield dc, pixels
    finally:
        _gdi.DeleteDC(dc)
        if bitmap:
            _gdi.DeleteObject(bitmap)


def visible_strip(box, width):
    """Capture the left edge of the list client area in top-down BGRA order."""
    rect = w.RECT()
    if not _user.GetClientRect(box.hwnd, ct.byref(rect)) or rect.right < width or rect.bottom <= 0:
        raise ActionWarning("Cannot locate the task list.")
    source = _user.GetDC(box.hwnd)
    if not source:
        raise ActionWarning("Cannot read the task list.")
    try:
        with _surface(source, width, rect.bottom) as (dc, pixels):
            if not _gdi.BitBlt(dc, 0, 0, width, rect.bottom, source, 0, 0, SRCCOPY):
                raise ActionWarning("Cannot capture the task list.")
            return pixels(bgra=True)
    finally:
        _user.ReleaseDC(box.hwnd, source)


def _mask(pixels, width):
    # Ignore padding and selection colour, but retain every glyph and its spacing.
    dark = pixels.translate(bytes([1] * 128 + [0] * 128))
    if dark.count(1) > len(dark) // 2:
        dark = dark.translate(bytes.maketrans(b"\x00\x01", b"\x01\x00"))
    lines = [dark[i:i + width] for i in range(0, len(dark), width)]
    ink = [i for i, line in enumerate(lines) if 1 in line]
    if not ink:
        return ()
    left = min(lines[i].index(1) for i in ink)
    right = max(lines[i].rindex(1) for i in ink) + 1
    return tuple(line[left:right] for line in lines[ink[0]:ink[-1] + 1])


def _templates(dc, pixels, width, height, font, item, row_height):
    def render(handle):
        old = _gdi.SelectObject(dc, handle)
        if not old:
            return ()
        try:
            size = w.SIZE()
            if not _gdi.GetTextExtentPoint32W(dc, item, len(item), ct.byref(size)):
                raise ActionWarning(f"Cannot measure {item} for comparison.")
            if size.cx > width or size.cy > height:
                return ()
            if (not _gdi.PatBlt(dc, 0, 0, width, size.cy, WHITENESS)
                    or not _gdi.TextOutW(dc, 0, 0, item, len(item))):
                raise ActionWarning(f"Cannot render {item} for comparison.")
            return _mask(pixels(size.cy), width)
        finally:
            _gdi.SelectObject(dc, old)

    # A custom control may use a private font rather than its WM_GETFONT value.
    masks = {render(_gdi.GetStockObject(DEFAULT_GUI_FONT))}
    if font:
        masks.add(render(font))
    # Allow smaller layouts and up to 150% of the original 16 px font.
    sizes = range(8, min(24, row_height) + 1)
    for face, size, quality in product(FONT_FACES, sizes, FONT_QUALITIES):
        handle = _gdi.CreateFontW(-size, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, quality, 0, face)
        if handle:
            try:
                masks.add(render(handle))
            finally:
                _gdi.DeleteObject(handle)
    masks.discard(())
    if not masks:
        raise ActionWarning(f"Cannot render {item} in the visible list.")
    return masks


def _match(source, width, height, font, item, rows):
    row_height = max(bottom - top for _, top, bottom in rows)
    with _surface(source, width, height) as (dc, pixels):
        expected = _templates(dc, pixels, width, height, font, item, row_height)
        if not _gdi.BitBlt(dc, 0, 0, width, height, source, 0, 0, SRCCOPY):
            raise ActionWarning("Cannot read the visible list. Uncover it and click Confirm.")
        visible = pixels()
        labels = [(index, _mask(visible[top * width:bottom * width], width)) for index, top, bottom in rows]
        readable = sum(bool(mask) for _, mask in labels)
        if not readable:
            raise ActionWarning(f"List capture blank ({width}x{height}, {len(rows)} rows). "
                                "Uncover the list and click Confirm.")
    matches = [index for index, mask in labels if mask in expected]
    if len(matches) != 1:
        sizes = ", ".join(f"{len(mask[0])}x{len(mask)}" if mask else "blank" for _, mask in labels[:3])
        raise ActionWarning(f"Cannot verify {item}: {len(matches)} visual matches. "
                            f"Detail in {readable}/{len(rows)} rows, height {row_height}px. First labels: {sizes}.")
    return matches[0]


def find_visible_item(box, item, count, first):
    rect = w.RECT()
    if not _user.GetClientRect(box.hwnd, ct.byref(rect)) or rect.right <= 0 or rect.bottom <= 0:
        raise ActionWarning("Cannot locate the visible list.")
    rows = []
    for index in range(first, count):
        row = box.item_rect(index)
        if row.bottom > rect.bottom:
            break
        if 0 <= row.top < row.bottom:
            rows.append((index, row.top, row.bottom))
    if not rows:
        raise ActionWarning("No complete list rows are visible. Check the list and click Confirm.")
    font = box.send_message_timeout(WM_GETFONT)
    source = _user.GetDC(box.hwnd)
    if not source:
        raise ActionWarning("Cannot read the visible list.")
    try:
        return _match(source, rect.right, rect.bottom, font, item, rows)
    finally:
        _user.ReleaseDC(box.hwnd, source)
