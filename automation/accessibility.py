"""Read simple ListBox children exposed by a Windows MSAA provider."""
import ctypes as ct
from ctypes import wintypes as w
from uuid import UUID

from reminder.workflow import ActionWarning

_ole = ct.WinDLL("ole32")
_acc = ct.WinDLL("oleacc")
_auto = ct.WinDLL("oleaut32")
_ole.CoInitializeEx.argtypes = [ct.c_void_p, w.DWORD]
_ole.CoUninitialize.argtypes = []
_ole.CoUninitialize.restype = None
_acc.AccessibleObjectFromWindow.argtypes = [w.HWND, w.DWORD, ct.c_void_p, ct.POINTER(ct.c_void_p)]
_auto.SysFreeString.argtypes = [ct.c_void_p]
_auto.SysFreeString.restype = None
_IID_ACCESSIBLE = UUID("618736e0-3c3d-11cf-810c-00aa00389b71").bytes_le
_OBJID_CLIENT = -4
_RPC_E_CHANGED_MODE = -2147417850


class _Child(ct.Structure):
    # VARIANT passed by value: VT_I4, reserved words, and a pointer-pair-sized union.
    _fields_ = [("vt", w.WORD), ("reserved", w.WORD * 3), ("data", ct.c_size_t * 2)]


def _method(obj, slot, *args):
    table = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    return ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *args)(table[slot])


def list_labels(hwnd, count):
    """Return labels and screen bounds, or None for a missing/incomplete provider."""
    status = _ole.CoInitializeEx(None, 2)
    if status < 0 and status != _RPC_E_CHANGED_MODE:
        raise ActionWarning("Cannot initialize Windows accessibility.")
    obj = ct.c_void_p()
    try:
        if _acc.AccessibleObjectFromWindow(hwnd, _OBJID_CLIENT, _IID_ACCESSIBLE, ct.byref(obj)) != 0:
            return None
        child_count = _method(obj, 8, ct.POINTER(w.LONG))
        name = _method(obj, 10, _Child, ct.POINTER(ct.c_void_p))
        location = _method(obj, 22, *([ct.POINTER(w.LONG)] * 4), _Child)
        size = w.LONG()
        if child_count(obj, ct.byref(size)) != 0 or size.value != count:
            return None
        labels = []
        child = _Child(vt=3)
        for index in range(count):
            child.data[0] = index + 1
            value = ct.c_void_p()
            try:
                if name(obj, child, ct.byref(value)) != 0 or not value:
                    return None
                text = ct.wstring_at(value).strip()
            finally:
                _auto.SysFreeString(value)
            x, y, width, height = w.LONG(), w.LONG(), w.LONG(), w.LONG()
            if not text or location(obj, x, y, width, height, child) != 0:
                return None
            labels.append((text, (x.value, y.value, width.value, height.value)))
        return labels
    finally:
        if obj:
            _method(obj, 2)(obj)  # IUnknown::Release
        if status >= 0:
            _ole.CoUninitialize()
