"""Process and pointer coordination for a single Windows desktop."""

import ctypes as c

kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.CreateMutexW.argtypes = [c.c_void_p, c.c_int, c.c_wchar_p]
kernel.CreateMutexW.restype = c.c_void_p
kernel.CloseHandle.argtypes = [c.c_void_p]


class Claim:
    """Keep the Windows object alive for the lifetime of the claim."""

    def __init__(self, tag):
        self.name = "Local\\Pulse.Desktop." + tag
        self.handle = None

    def take(self):
        if self.handle:
            return True
        c.set_last_error(0)
        h = kernel.CreateMutexW(None, False, self.name)
        error = c.get_last_error()
        if not h:
            raise c.WinError(error)
        if error == 183:
            kernel.CloseHandle(h)
            return False
        self.handle = h
        return True

    def drop(self):
        if self.handle:
            kernel.CloseHandle(self.handle)
            self.handle = None
