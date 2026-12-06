"""The webcams Windows knows, in DirectShow's order, which is the numbering MariMapper's --device uses.

    for index, name, path in list_cameras(): ...

Talks to DirectShow's system device enumerator with ctypes, so no extra package is needed. The device path is the
same every time for a camera on the same USB port, so it can key a nickname even when the numbers change.
Returns an empty list where DirectShow isn't available.
"""
import ctypes
import sys
from ctypes import POINTER, byref, c_void_p, c_wchar_p, HRESULT
from ctypes import wintypes

CLSCTX_INPROC_SERVER = 1
VT_BSTR = 8


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(c_wchar_p(text), byref(self))


class VARIANT(ctypes.Structure):
    # only the BSTR case is read; 24 bytes covers the union on 64 bit
    _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.WORD), ("r2", wintypes.WORD), ("r3", wintypes.WORD),
                ("bstr", c_void_p), ("pad", c_void_p)]


def _method(obj, index, *argtypes):
    """Method number `index` of the COM object's vtable, callable with the object as first argument"""
    vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    return ctypes.WINFUNCTYPE(HRESULT, c_void_p, *argtypes)(vtable[index])


def _release(obj):
    if obj:
        vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(wintypes.ULONG, c_void_p)(vtable[2])(obj)


def _read(bag, name):
    var = VARIANT()
    try:
        _method(bag, 3, c_wchar_p, POINTER(VARIANT), c_void_p)(bag, name, byref(var), None)  # IPropertyBag::Read
    except OSError:
        return ""
    text = ctypes.wstring_at(var.bstr) if var.vt == VT_BSTR and var.bstr else ""
    ctypes.oledll.oleaut32.VariantClear(byref(var))
    return text


def list_cameras():
    """[(index, friendly name, device path)] in DirectShow order"""
    if sys.platform != "win32":
        return []
    ole32 = ctypes.oledll.ole32
    try:
        ole32.CoInitialize(None)
    except OSError:
        pass                          # already initialised on this thread, in another mode: still usable
    found = []
    dev_enum = c_void_p()
    enum = c_void_p()
    try:
        ole32.CoCreateInstance(byref(GUID("{62BE5D10-60EB-11d0-BD3B-00A0C911CE86}")), None, CLSCTX_INPROC_SERVER,
                               byref(GUID("{29840822-5B84-11D0-BD3B-00A0C911CE86}")), byref(dev_enum))
        # ICreateDevEnum::CreateClassEnumerator(video input devices); S_FALSE (1) and no enumerator when there are none
        _method(dev_enum, 3, POINTER(GUID), POINTER(c_void_p), wintypes.DWORD)(
            dev_enum, byref(GUID("{860BB310-5D01-11d0-BD3B-00A0C911CE86}")), byref(enum), 0)
        if not enum:
            return []
        iid_bag = GUID("{55272A00-42CB-11CE-8135-00AA004BB851}")
        next_moniker = _method(enum, 3, wintypes.ULONG, POINTER(c_void_p), POINTER(wintypes.ULONG))
        while True:
            moniker = c_void_p()
            fetched = wintypes.ULONG()
            if next_moniker(enum, 1, byref(moniker), byref(fetched)) != 0 or not fetched.value:
                break
            bag = c_void_p()
            try:
                # IMoniker::BindToStorage(no bind context, nothing to the left, IID_IPropertyBag)
                _method(moniker, 9, c_void_p, c_void_p, POINTER(GUID), POINTER(c_void_p))(
                    moniker, None, None, byref(iid_bag), byref(bag))
                found.append((len(found), _read(bag, "FriendlyName") or f"Camera {len(found)}",
                              _read(bag, "DevicePath")))
            except OSError:
                found.append((len(found), f"Camera {len(found)}", ""))
            finally:
                _release(bag)
                _release(moniker)
    except OSError:
        return found
    finally:
        _release(enum)
        _release(dev_enum)
    return found


def pretty_names(cameras, nicknames):
    """'2: Left tripod (USB Camera)' for every camera; models that appear more than once get a #number"""
    seen = {}
    for _, name, _ in cameras:
        seen[name] = seen.get(name, 0) + 1
    counter = {}
    out = []
    for index, name, path in cameras:
        model = name
        if seen[name] > 1:
            counter[name] = counter.get(name, 0) + 1
            model = f"{name} #{counter[name]}"
        nick = nicknames.get(path) if path else None
        out.append(f"{index}: {nick} ({model})" if nick else f"{index}: {model}")
    return out


if __name__ == "__main__":
    for row in list_cameras():
        print(row)
