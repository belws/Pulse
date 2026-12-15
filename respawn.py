"""Local screen-based respawn detection for Super Power Training Simulator."""

import ctypes as c
from ctypes.wintypes import POINT, RECT
import math

SAMPLES = [4 * (y * 256 + x) for y in range(10, 250, 12) for x in range(10, 250, 12)]
ANGLES = [(math.cos(i * math.pi / 8), math.sin(i * math.pi / 8)) for i in range(16)]
RINGS = [
    [
        (
            4 * (round(y * r) * 256 + round(x * r)),
            4 * (round(y * (r * 1.35 + 1)) * 256 + round(x * (r * 1.35 + 1))),
        )
        for x, y in ANGLES
    ]
    for r in range(5, 32)
]


def shield(frame):
    # Compare the blue rim against the scenery immediately outside it.
    def blue(i):
        b, g, r = frame[i : i + 3]
        return min(b - r, b - g)

    for y in range(126, 143, 2):
        for x in (128, 130, 126, 132, 124):
            center = 4 * (256 * y + x)
            for ring in RINGS:
                hits = 0
                for j, (inner, outer) in enumerate(ring):
                    b = blue(center + inner)
                    if b > 23 and b - max(0, blue(center + outer)) > 18:
                        hits += 1
                        if hits >= 11:
                            return True
                    if j - hits >= 5:
                        break
    return False


class Detector:
    def __init__(self):
        self.last = None
        self.until = 0
        self.hits = 0
        self.paused = False
        self.next_sample = 0

    def update(self, frame, now):
        sample = [frame[i : i + 3] for i in SAMPLES]
        if self.last is not None:
            changed = sum(
                max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2])) > 38
                for a, b in zip(sample, self.last)
            )
            if changed > len(sample) * 0.44:
                self.until = now + 5.5
        self.last = sample
        self.paused = now < self.until
        self.hits = self.hits + 1 if self.paused and shield(frame) else 0
        return self.hits >= 3


user = c.WinDLL("user32")
gdi = c.WinDLL("gdi32")
handle = c.c_void_p
for fn in (
    user.GetDC,
    user.GetForegroundWindow,
    gdi.CreateCompatibleDC,
    gdi.CreateCompatibleBitmap,
    gdi.SelectObject,
):
    fn.restype = handle
user.GetClientRect.argtypes = [handle, c.POINTER(RECT)]
user.ClientToScreen.argtypes = [handle, c.POINTER(POINT)]
user.GetWindowTextW.argtypes = [handle, c.c_wchar_p, c.c_int]
user.GetDC.argtypes = [handle]
user.ReleaseDC.argtypes = [handle, handle]
gdi.CreateCompatibleDC.argtypes = [handle]
gdi.CreateCompatibleBitmap.argtypes = [handle, c.c_int, c.c_int]
gdi.SetStretchBltMode.argtypes = [handle, c.c_int]
gdi.DeleteObject.argtypes = [handle]
gdi.DeleteDC.argtypes = [handle]
gdi.SelectObject.argtypes = [handle, handle]
gdi.GetDIBits.argtypes = [handle, handle, c.c_uint, c.c_uint, handle, handle, c.c_uint]
gdi.StretchBlt.argtypes = [handle, *([c.c_int] * 4), handle, *([c.c_int] * 4), c.c_uint]


def game_window():
    hwnd = user.GetForegroundWindow()
    title = c.create_unicode_buffer(256)
    if hwnd and user.GetWindowTextW(hwnd, title, 256) and title.value == "Roblox":
        return hwnd
    return None


def capture(hwnd):
    """Downsample the visible central square of the Roblox client into BGRA."""
    rect = RECT()
    origin = POINT()
    if (
        not hwnd
        or game_window() != hwnd
        or not user.GetClientRect(hwnd, c.byref(rect))
        or not user.ClientToScreen(hwnd, c.byref(origin))
    ):
        raise RuntimeError("Focus Roblox and use the start key.")
    size = min(rect.right, rect.bottom)
    if size < 256:
        raise RuntimeError("Enlarge the Roblox window.")
    x = origin.x + (rect.right - size) // 2
    y = origin.y + (rect.bottom - size) // 2
    screen = user.GetDC(None)
    dc = gdi.CreateCompatibleDC(screen)
    bitmap = gdi.CreateCompatibleBitmap(screen, 256, 256)
    old = gdi.SelectObject(dc, bitmap)
    try:
        gdi.SetStretchBltMode(dc, 4)
        ok = gdi.StretchBlt(dc, 0, 0, 256, 256, screen, x, y, size, size, 0xCC0020)
        gdi.SelectObject(dc, old)
        info = (c.c_uint * 10)(40, 256, (-256) & 0xFFFFFFFF, 1 | (32 << 16))
        buf = c.create_string_buffer(256 * 256 * 4)
        if not ok or gdi.GetDIBits(dc, bitmap, 0, 256, buf, info, 0) != 256:
            raise RuntimeError("Could not capture Roblox.")
        frame = buf.raw
        if not any(frame[i : i + 3] != bytes(3) for i in SAMPLES):
            raise RuntimeError("Empty frame. Try windowed Roblox.")
        return frame
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        user.ReleaseDC(None, screen)
