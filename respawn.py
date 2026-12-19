"""Local screen-based respawn detection for Super Power Training Simulator."""

import ctypes as c
from ctypes.wintypes import POINT, RECT

SAMPLES = [4 * (y * 256 + x) for y in range(10, 250, 12) for x in range(10, 250, 12)]
# Water silhouette around the two islands and bridge, sampled in the
# central square. Ignore the edges and bottom HUD.
COAST = (
    "~~~~~~~~~~~~~~~~~~~~~~~~~~~~",
    "~~~~~~~...~~~~~~~~~~.~~~~~..",
    "~~~........~~~~~~~~~........",
    "~~..........~~~~~~~~........",
    "~~..........~~~.~~~.........",
    "~............~~......~~.....",
    ".................~~~~~~~....",
    "..............~.~~~~~~~~~...",
    "..............~~~~~~~~~~~~~.",
    "...............~~~~~~~~~~~~~",
    "................~~~~~~~~~~~~",
    "................~~~~~~~~~~~~",
    "................~~~~~~~~~~~~",
    ".................~~~~~~~~~~~",
    "..................~~~~~~~~~~",
    "....................~~~~~~~~",
    ".......................~~~~~",
    ".........................~~~",
    ".........................~~~",
    "..........................~~",
    "..........................~~",
    ".........................~~~",
    ".........................~~~",
    "...................~~~~~~~~~",
    "................~~~~~~~~~~~~",
    "~~............~~~~~~~~~~~~~~",
    "~~~~~.......~~~~~~~~~~~~~~~~",
)
POINTS = [(4 * ((16 + y*8)*256 + 16 + x*8), ch == "~")
          for y, row in enumerate(COAST) for x, ch in enumerate(row)]


def aerial(frame):
    # Require both water and land to match, even on mostly solid screens.
    for offset in (0, -8, 8, -2048, 2048):
        missed = extra = 0
        for i, water in POINTS:
            b, g, r = frame[i+offset:i+offset+3]
            if g-r > 32 and b-r > 40 and b >= g-5:
                extra += not water
            else:
                missed += water
            if missed > 45 or extra > 55:
                break
        else:
            return True
    return False


class Detector:
    def __init__(self):
        self.paused = False
        self.next_sample = 0
        self.latched = False
        self.clear_since = None

    def update(self, frame, now):
        visible = aerial(frame)
        if self.latched:
            if visible:
                self.clear_since = None
            elif self.clear_since is None:
                self.clear_since = now
            elif now - self.clear_since >= 0.5:
                self.latched = False
            return False
        if visible:
            self.paused = True
        elif self.paused:
            self.paused = False
            self.latched = True
            self.clear_since = now
            return True
        return False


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
