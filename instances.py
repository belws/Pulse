"""Per-window configuration and coordination for a single Windows desktop."""

import ctypes as c
import hashlib
from itertools import count
from pathlib import Path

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


class Instance:
    def __init__(self, folder, preferred=None):
        folder = Path(folder)
        scope = hashlib.sha256(str(folder.resolve()).lower().encode()).hexdigest()[:20]
        for i in [preferred] if preferred else count(1):
            self.slot = Claim(f"{scope}.slot.{i}")
            if self.slot.take():
                self.number = i
                break
        else:
            raise RuntimeError(f"Pulse {preferred} is already open.")
        self.path = folder if i == 1 else folder / "profiles" / str(i)
        self.path.mkdir(exist_ok=True, parents=True)
        self.hotkeys = {}
        self.pointer = Claim("pointer")
        self.capture = Claim("binding")
        self.capture_probe = Claim("binding")

    def assign(self, index, key):
        if index in self.hotkeys and key == self.hotkeys[index][0]:
            return True
        claim = Claim(f"key.{key}")
        if not claim.take():
            return False
        if index in self.hotkeys:
            self.hotkeys[index][1].drop()
        self.hotkeys[index] = (key, claim)
        return True

    def configure(self, keys):
        # Resolve collisions before listening for global shortcuts.
        for index in (1, 2, 3):
            if self.assign(index, keys[index]):
                continue
            for key in (
                *range(117, 123),
                *range(112, 117),
                *range(96, 106),
                *range(123, 136),
            ):
                if key not in keys and self.assign(index, key):
                    keys[index] = key
                    break
            else:
                raise RuntimeError("No unused Pulse shortcut available.")

    def other_binding(self):
        if self.capture.handle:
            return False
        if self.capture_probe.take():
            self.capture_probe.drop()
            return False
        return True
