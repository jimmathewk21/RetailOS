import ctypes
import json
import os
from ctypes import wintypes

from .synthetic_workspace import safe_path


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data, protect):
    if os.name != "nt":
        raise OSError("The Store credential vault requires Windows DPAPI")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    function = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    function.argtypes = (ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob))
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel.LocalFree.restype = ctypes.c_void_p
    source = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    output = DataBlob()
    try:
        if not function(ctypes.byref(DataBlob(len(data), source)), None, None, None, None, 1, ctypes.byref(output)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(source, 0, len(data))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            kernel.LocalFree(output.data)


class Vault:
    def __init__(self, directory, *, filename="network-device.dpapi"):
        self.path = directory / filename

    def load(self):
        if not safe_path(self.path):
            return None
        if self.path.stat().st_size > 8192:
            raise ValueError("Invalid Store credential file")
        return json.loads(dpapi(self.path.read_bytes(), protect=False))

    def save(self, data):
        pending = self.path.with_suffix(".pending")
        safe_path(self.path)
        safe_path(pending)
        protected = dpapi(json.dumps(data, separators=(",", ":")).encode(), protect=True)
        with pending.open("wb") as stream:
            stream.write(protected)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, self.path)
