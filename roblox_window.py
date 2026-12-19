"""Track the Roblox desktop player using standard Windows window APIs."""

import ctypes as c
import time
from ctypes.wintypes import POINT, RECT
from pathlib import Path

u = c.WinDLL("user32")
kernel = c.WinDLL("kernel32")
H = c.c_void_p
callback = c.WINFUNCTYPE(c.c_int, H, H)
u.EnumWindows.argtypes = [callback, H]
u.GetWindowThreadProcessId.argtypes = [H, c.POINTER(c.c_ulong)]
u.GetForegroundWindow.restype = H
u.GetWindowTextW.argtypes = [H, c.c_wchar_p, c.c_int]
u.ClientToScreen.argtypes = [H, c.POINTER(POINT)]
u.GetClientRect.argtypes = [H, c.POINTER(RECT)]
u.ShowWindowAsync.argtypes = [H, c.c_int]
for fn in (u.SetForegroundWindow, u.IsIconic, u.IsWindowVisible):
    fn.argtypes = [H]
kernel.OpenProcess.restype = H
kernel.OpenProcess.argtypes = [c.c_ulong, c.c_int, c.c_ulong]
kernel.QueryFullProcessImageNameW.argtypes = [
    H,
    c.c_ulong,
    c.c_wchar_p,
    c.POINTER(c.c_ulong),
]
kernel.CloseHandle.argtypes = [H]


def pid(hwnd):
    value = c.c_ulong()
    u.GetWindowThreadProcessId(hwnd, c.byref(value))
    return value.value


def player(hwnd):
    text = c.create_unicode_buffer(512)
    if (
        not u.IsWindowVisible(hwnd)
        or not u.GetWindowTextW(hwnd, text, len(text))
        or text.value != "Roblox"
    ):
        return False
    process = kernel.OpenProcess(0x1000, False, pid(hwnd))
    if not process:
        return False
    try:
        size = c.c_ulong(len(text))
        return (
            bool(kernel.QueryFullProcessImageNameW(process, 0, text, c.byref(size)))
            and Path(text.value).name.lower() == "robloxplayerbeta.exe"
        )
    finally:
        kernel.CloseHandle(process)


def find():
    matches = []

    @callback
    def visit(hwnd, _):
        if player(hwnd):
            matches.append(hwnd)
        return True

    u.EnumWindows(visit, None)
    if len(matches) > 1 and u.GetForegroundWindow() not in matches:
        raise RuntimeError("Focus the Roblox window you want to use.")
    return matches[0] if matches else None


def bounds(hwnd):
    p = POINT()
    r = RECT()
    if (
        not hwnd
        or u.IsIconic(hwnd)
        or not u.GetClientRect(hwnd, c.byref(r))
        or not u.ClientToScreen(hwnd, c.byref(p))
        or min(r.right, r.bottom) < 1
    ):
        raise RuntimeError("Open Roblox and restore the game window.")
    return p.x, p.y, r.right, r.bottom


def inside(box, xy):
    x, y, w, h = box
    return x <= xy[0] < x + w and y <= xy[1] < y + h


class Session:
    def __init__(self, auto, pause, close):
        self.auto, self.pause, self.close = auto, pause, close
        try:
            self.window = find()
        except RuntimeError:
            self.window = None
        self.process = pid(self.window) if self.window else None
        self.active = False
        self.retry = 0
        self.deadline = None
        self.stable = None
        self.box = None

    def poll(self):
        now = time.monotonic()
        if not self.window or pid(self.window) != self.process:
            self.stable = self.box = None
            self.window = None
            candidate = u.GetForegroundWindow()
            if not candidate or not player(candidate):
                return "Waiting for you to reopen and focus Roblox."
            self.window = candidate
            self.process = pid(candidate)
            self.deadline = None
        if u.GetForegroundWindow() != self.window or u.IsIconic(self.window):
            self.stable = None
            if self.pause and (self.active or not self.auto):
                return "Paused until you return to Roblox."
            if self.deadline is None:
                self.deadline = now + 6
            if now >= self.deadline:
                return "Waiting for Roblox focus."
            if self.auto and now >= self.retry:
                self.retry = now + 1
                if u.IsIconic(self.window):
                    u.ShowWindowAsync(self.window, 9)
                u.SetForegroundWindow(self.window)
            return "Waiting for Roblox to take focus."
        self.deadline = None
        box = bounds(self.window)
        if box != self.box or self.stable is None:
            self.box = box
            self.stable = now + 0.2
        if now < self.stable:
            return "Waiting for Roblox to settle."
        self.active = True
        return None
