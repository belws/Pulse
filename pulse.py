import ctypes as c
import json
import math
import sys
import time
import tkinter as tk
import winsound
from ctypes.wintypes import POINT
from pathlib import Path

import respawn
import roblox_window as rw

VERSION = "0.4.0-alpha"
if sys.platform != "win32" or c.sizeof(c.c_void_p) != 8:
    raise SystemExit("Pulse requires 64-bit Windows and 64-bit Python.")
u = c.WinDLL("user32", use_last_error=True)
u.SetProcessDPIAware()
u.GetAsyncKeyState.restype = c.c_short
base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent
config = base / "settings.json"
mouse = {
    1: "Left click",
    2: "Right click",
    4: "Middle click",
    5: "Mouse 4",
    6: "Mouse 5",
}


def name(k):
    if k in mouse:
        return mouse[k]
    if 112 <= k <= 135:
        return "F" + str(k - 111)
    buf = c.create_unicode_buffer(80)
    scan = u.MapVirtualKeyW(k, 0)
    if k in (*range(33, 41), 45, 46, 91, 92, 111, 163, 165):
        scan |= 256
    if scan:
        u.GetKeyNameTextW(scan << 16, buf, 80)
    return buf.value or f"Key {k}"


# Win32 INPUT on x64, with space for the largest union member (MOUSEINPUT).
class Input(c.Structure):
    _fields_ = [("kind", c.c_uint), ("padding", c.c_uint), ("data", c.c_uint * 8)]


def tap(k):
    events = (Input * 2)()
    for i, e in enumerate(events):
        if k in mouse:
            e.data[2] = max(0, k - 4)
            e.data[3] = {1: 2, 2: 8, 4: 32, 5: 128, 6: 128}[k] << i
        else:
            e.kind = 1
            e.data[0] = k | ((u.MapVirtualKeyW(k, 0) & 255) << 16)
            e.data[1] = 2 * i + int(
                k in (*range(33, 41), 45, 46, 91, 92, 111, 163, 165)
            )
    if advanced:
        if u.SendInput(1, c.byref(events[0]), c.sizeof(Input)) != 1:
            raise RuntimeError("Windows blocked the press.")
        try:
            time.sleep(min(0.075, period * 0.35))
        finally:
            if u.SendInput(1, c.byref(events[1]), c.sizeof(Input)) != 1:
                raise RuntimeError("Release blocked. Tap the key manually.")
    elif u.SendInput(2, events, c.sizeof(Input)) != 2:
        raise RuntimeError("Windows blocked this input. Check the target window.")


bg, panel, field, ink, muted, mint = (
    "#17181a",
    "#202124",
    "#303236",
    "#f5f5f1",
    "#b2b4ba",
    "#caf36c",
)
root = tk.Tk()
root.title(f"Pulse   /   v{VERSION}")
root.configure(bg=bg)
root.resizable(False, False)
root.iconbitmap(str(Path(__file__).with_name("pulse.ico")))


def frame(parent, color=panel, **opts):
    f = tk.Frame(parent, bg=color)
    f.pack(fill="x", **opts)
    return f


def label(p, s, size=10, color=ink, bold=False, **opts):
    w = tk.Label(
        p,
        text=s,
        bg=p["bg"],
        fg=color,
        font=("Segoe UI", size, "bold" if bold else "normal"),
    )
    w.pack(**opts)
    return w


def button(p, s, fn, width=12, color=field):
    w = tk.Button(
        p,
        text=s,
        command=fn,
        bg=color,
        fg=ink if color == field else bg,
        activebackground="#e2fba3",
        activeforeground=bg,
        disabledforeground="#929598",
        font=("Segoe UI Semibold", 10),
        bd=0,
        pady=6,
        width=width,
        cursor="hand2",
        highlightthickness=0,
    )
    w.pack(side="left", padx=4)
    return w


def entry(p, value):
    w = tk.Entry(
        p,
        width=7,
        font=("Consolas", 12),
        justify="center",
        relief="flat",
        bg=field,
        fg=ink,
        insertbackground=mint,
        disabledbackground=panel,
        disabledforeground=muted,
    )
    w.insert(0, value)
    w.pack(side="left", ipady=5, padx=4)
    return w


keys = [1, 119, 120, 117]
points = []
advanced = False
u.WindowFromPoint.argtypes = [POINT]
u.GetAncestor.argtypes = [c.c_void_p, c.c_uint]
u.SetForegroundWindow.argtypes = [c.c_void_p]
for fn in (u.WindowFromPoint, u.GetAncestor, u.GetForegroundWindow):
    fn.restype = c.c_void_p


def target(x, y):
    return u.GetAncestor(u.WindowFromPoint(POINT(x, y)), 2)


def cursor():
    pt = POINT()
    if u.GetCursorPos(c.byref(pt)):
        return pt.x, pt.y


def glide(x, y):
    """Yield between pointer updates so the stop key stays responsive."""
    origin = cursor()
    if not origin:
        raise RuntimeError("Cannot read the pointer position.")
    x0, y0 = origin
    left, top, width, height = [u.GetSystemMetrics(i) for i in range(76, 80)]
    if not (left <= x < left + width and top <= y < top + height):
        raise RuntimeError("Position outside the desktop. Record it again.")
    hwnd = target(x, y)
    if not hwnd or hwnd == u.GetAncestor(root.winfo_id(), 2):
        raise RuntimeError("Move Pulse away from the recorded position.")
    keyboard = keys[0] not in mouse
    switching = keyboard and hwnd != u.GetForegroundWindow()
    if switching:
        u.SetForegroundWindow(hwnd)
    if origin != (x, y):
        status("Moving")
        begin = time.monotonic()
        last = origin
        while True:
            t = min(1.0, (time.monotonic() - begin) / duration)
            f = t * t * t * (10 + t * (-15 + 6 * t))
            px, py = round(x0 + (x - x0) * f), round(y0 + (y - y0) * f)
            if (px, py) != last:
                event = Input()
                event.data[0] = int((px - left + 0.5) * 65536 / width)
                event.data[1] = int((py - top + 0.5) * 65536 / height)
                event.data[3] = 0xC001  # absolute move across the virtual desktop
                if u.SendInput(1, c.byref(event), c.sizeof(Input)) != 1:
                    raise RuntimeError("Windows blocked pointer movement.")
                last = px, py
            if t == 1:
                break
            yield
        yield
        actual = cursor()
        if actual and 0 < math.dist(actual, (x, y)) <= 2:
            u.SetCursorPos(x, y)
    if origin != (x, y) or switching or remaining == points[index][2]:
        status("Waiting")
        ready = time.monotonic() + max(settle, 0.1 if switching else 0)
        yield
        while time.monotonic() < ready:
            yield
    if cursor() != (x, y):
        raise RuntimeError("Pointer did not stay at the target. Check mouse lock.")
    if keyboard and u.GetForegroundWindow() != hwnd:
        raise RuntimeError("Focus the target window and use the start key.")
    if target(x, y) != hwnd:
        raise RuntimeError("Target moved. Check your recorded positions.")


units = {"ms": 0.001, "s": 1, "min": 60, "h": 3600}
start_value, start_unit = "0", "s"
countdown = False
watch = None
session = None
focus_message = ""
settings_open = False
options = {
    key: tk.BooleanVar(value=False) for key in ("auto", "relative", "pause", "close")
}
desktop_points = points
game_points = []
marker_box = None
detect = tk.BooleanVar(value=False)
alert = tk.BooleanVar(value=False)
motion = None
slide_ms, wait_ms = "350", "150"
delay, limit = "100", "0"
try:
    if "--test" in sys.argv:
        raise FileNotFoundError
    saved = json.loads(config.read_text())
    ks = saved["keys"]
    if len(ks) == 3:
        ks.append(next(k for k in range(117, 124) if k not in ks))
    if (
        len(ks) == 4
        and len(set(ks)) == 4
        and all(type(k) == int and 0 < k < 255 for k in ks)
        and min(ks[1:]) > 6
    ):
        keys = ks
        delay, limit = saved["ms"], saved["limit"]
        points = [
            list(r)
            for r in saved.get("points", [])
            if len(r) == 3 and all(type(v) == int for v in r) and r[2] > 0
        ]
        desktop_points = points
        for key, var in options.items():
            var.set(saved.get("roblox", {}).get(key) is True)
        game_points = [
            list(r)
            for r in saved.get("game_points", [])
            if len(r) == 3 and all(type(v) == int for v in r) and r[2] > 0
        ]
        if options["relative"].get():
            points = game_points
        advanced = bool(saved.get("advanced"))
        detect.set(saved.get("death_detection") is True)
        alert.set(saved.get("death_alert") is True)
        start_value = saved.get("start_in", "0")
        if saved.get("start_unit") in units:
            start_unit = saved["start_unit"]
        slide_ms, wait_ms = saved.get("slide", "350"), saved.get("wait", "150")
except (OSError, ValueError, TypeError, KeyError):
    pass
running = False
capture = None
count = 0
previous = set()


def save():
    try:
        config.write_text(
            json.dumps(
                {
                    "keys": keys,
                    "ms": ms.get(),
                    "limit": times.get(),
                    "points": desktop_points,
                    "game_points": game_points,
                    "roblox": {key: var.get() for key, var in options.items()},
                    "advanced": advanced,
                    "slide": slide.get(),
                    "wait": wait.get(),
                    "start_in": start_in.get(),
                    "start_unit": unit.get(),
                    "death_detection": detect.get(),
                    "death_alert": alert.get(),
                }
            )
        )
    except OSError:
        note.config(text="Couldn't save settings.")


def status(s):
    badge.config(text="●  " + s, fg=mint if running else muted)
    counter.config(text="1 press" if count == 1 else f"{count:,} presses")
    if advanced and not running:
        draw()
    go.config(bg=field if running else mint)
    halt.config(bg="#ff937c" if running else field, fg=bg if running else ink)
    if advanced and (running or s == "Complete"):
        note.config(
            text=progress
            + ("   •   " + name(keys[2]) + " to stop" if running else "   •   Complete")
        )


def stop(reason="Stopped"):
    global running, capture, motion, countdown, watch, session, focus_message
    session = None
    focus_message = ""
    watch = None
    countdown = False
    motion = None
    running = False
    capture = None
    for i, b in enumerate(binds):
        b.config(text=name(keys[i]), state="normal")
    for w in [ms, times, go, *controls]:
        w.config(state="normal")
    note.config(
        text=f"Hover and press {name(keys[3])} to add a position."
        if advanced
        else "Clicks follow the pointer. Keys go to the active window."
    )
    sync_alert()
    status(reason)


def monitor():
    """Return True when the current tick must send no inputs."""
    global motion
    now = time.monotonic()
    try:
        if watch.window is None:
            watch.window = respawn.game_window()
            if not watch.window:
                if now < watch.focus_deadline:
                    note.config(text="Focus Roblox to begin. No inputs sent.")
                    return True
                raise RuntimeError("Focus Roblox and use the start key.")
        if respawn.game_window() != watch.window:
            raise RuntimeError("Roblox lost focus. Playback stopped.")
        if now >= watch.next_sample:
            watch.next_sample = now + 0.125
            paused = watch.paused
            if watch.update(respawn.capture(watch.window), now):
                stop("Respawn detected")
                note.config(text="Respawn shield confirmed. Playback stopped.")
                if alert.get():
                    winsound.MessageBeep()
                return True
            if watch.paused:
                motion = None
                status("Checking")
                note.config(text="Scene changed. Checking for a respawn shield…")
            elif paused:
                status("Running")
        return watch.paused
    except (RuntimeError, OSError) as exc:
        stop("Stopped")
        note.config(text=str(exc))
        return True


def game_enabled():
    return any(options[k].get() for k in ("auto", "pause", "close")) or (
        advanced and options["relative"].get()
    )


def check_focus():
    global motion, focus_message, due
    try:
        message = session.poll() or ""
    except RuntimeError as err:
        stop("Stopped")
        note.config(text=str(err))
        return True
    if message:
        motion = None
        if message != focus_message:
            focus_message = message
            status("Paused")
            note.config(text=message)
        return True
    if focus_message:
        focus_message = ""
        status("Running")
        if not advanced:
            note.config(text=f"Press {name(keys[2])} to stop.")
        due = max(due, time.monotonic())
    return False


def screen_point(i, box):
    x, y = points[i][:2]
    if options["relative"].get():
        x += box[0]
        y += box[1]
    if box and not rw.inside(box, (x, y)):
        raise RuntimeError("Position outside Roblox. Check your targets.")
    return x, y


def start():
    global session
    if settings_open:
        return
    global running, count, due, period, total, index, remaining
    global duration, settle, progress, countdown, watch
    if running or capture is not None:
        return
    try:
        period = float(ms.get().replace(",", ".")) / 1000
        total = int(times.get())
        if not math.isfinite(period) or period < 0.01 or total < 0:
            raise ValueError
    except ValueError:
        note.config(text="Enter at least 10 ms and a whole repeat count of 0 or more.")
        return
    seconds = 0
    if advanced:
        try:
            seconds = float(start_in.get().replace(",", ".")) * units[unit.get()]
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError
        except ValueError:
            note.config(text="Start in must be zero or a positive number.")
            return
        try:
            duration = int(slide.get()) / 1000
            settle = int(wait.get()) / 1000
            if not (0.05 <= duration <= 60 and 0 <= settle <= 60):
                raise ValueError
        except (ValueError, OverflowError):
            note.config(text="Glide 50–60000 ms. Wait 0–60000 ms.")
            return
        if not points:
            note.config(text="Record at least one position first.")
            return
        index = 0
        remaining = points[0][2]
        total *= sum(pt[2] for pt in points)
    if game_enabled():
        try:
            session = rw.Session(
                options["auto"].get(), options["pause"].get(), options["close"].get()
            )
        except RuntimeError as err:
            note.config(text=str(err))
            return
    hide_targets()
    save()
    root.focus_set()
    running = True
    count = 0
    progress = f"Position 1   •   0 / {points[0][2]} sent" if advanced else ""
    countdown = seconds > 0
    due = time.monotonic() + (seconds if countdown else 0.4)
    if advanced and detect.get():
        watch = respawn.Detector()
        watch.window = None
        watch.focus_deadline = due + 8
        watch.next_sample = due
    for w in [ms, times, go, *controls, *binds]:
        w.config(state="disabled")
    note.config(text=f"Press {name(keys[2])} to stop from any window.")
    status("Scheduled" if countdown else "Running")
    if countdown:
        show_time_left()


def show_time_left():
    left = max(0, due - time.monotonic())
    if left < 60:
        display = f"{left:.1f} s"
    else:
        hours, remainder = divmod(math.ceil(left), 3600)
        minutes, seconds = divmod(remainder, 60)
        display = f"{hours:02}:{minutes:02}:{seconds:02}"
    text = f"Starting in {display}   •   {name(keys[2])} to cancel"
    if note["text"] != text:
        note.config(text=text)


def bind(i):
    global capture, previous
    if running:
        return
    stop("Binding")
    root.focus_set()
    capture = i
    previous = held(range(1, 255))
    binds[i].config(text="Listening…")
    note.config(
        text=(
            "Press a key or click a mouse button."
            if i == 0
            else "Press a keyboard key."
        )
        + ""
    )


def held(codes):
    return {k for k in codes if u.GetAsyncKeyState(k) & 32768}


def tick():
    """Poll bindings and advance playback by at most one press."""
    global previous, due, count, index, remaining, motion, progress, countdown, session
    down = held(range(1, 255) if capture is not None else keys[1:])
    fresh = down - previous
    previous = down
    if capture is not None:
        candidates = fresh - {16, 17, 18}
        if candidates:
            k = min(candidates)
            if (capture and k <= 6) or k in keys[:capture] + keys[capture + 1 :]:
                note.config(
                    text="Choose a different key. Start and stop need keyboard keys."
                )
            else:
                keys[capture] = k
                stop("Ready")
                save()
    elif keys[2] in down:
        if running:
            stop()
    elif settings_open:
        pass
    elif running and session and rw.pid(session.window) != session.process:
        if session.close:
            stop("Stopped")
            note.config(text="Roblox closed. Playback stopped.")
        elif keys[1] in fresh:
            try:
                session = rw.Session(session.auto, session.pause, session.close)
                if watch:
                    watch.window = None
            except RuntimeError:
                stop("Stopped")
                note.config(text="Open Roblox first.")
        else:
            check_focus()
    elif drag is not None:
        pass
    elif advanced and not running and keys[3] in fresh:
        record()
    elif keys[1] in fresh:
        start()
    elif countdown and time.monotonic() < due:
        show_time_left()
    elif (
        running
        and session
        and (session.active or time.monotonic() >= due)
        and check_focus()
    ) or (
        running
        and watch is not None
        and (watch.window or time.monotonic() >= due)
        and monitor()
    ):
        countdown = False
    elif running and time.monotonic() >= due:
        countdown = False
        try:
            if advanced:
                xy = screen_point(index, session.box if session else None)
                if session and target(*xy) != session.window:
                    raise RuntimeError(
                        "Keep the target inside the visible Roblox window."
                    )
                if motion is None:
                    if remaining == points[index][2]:
                        progress = f"Position {index + 1}   •   0 / {remaining} sent"
                        select(index)
                    if watch and target(*xy) != watch.window:
                        raise RuntimeError(
                            "Target outside Roblox. Check your positions."
                        )
                    motion = glide(*xy)
                if next(motion, True) is not True:
                    root.after(7, tick)
                    return
                motion = None
                due = time.monotonic()
            if watch and (
                respawn.game_window() != watch.window or target(*xy) != watch.window
            ):
                raise RuntimeError("Keep the target inside the visible Roblox window.")
            if session:
                if (
                    u.GetForegroundWindow() != session.window
                    or rw.bounds(session.window) != session.box
                ):
                    motion = None
                    root.after(10, tick)
                    return
                if keys[0] in mouse:
                    here = cursor()
                    if (
                        not here
                        or not rw.inside(session.box, here)
                        or target(*here) != session.window
                    ):
                        raise RuntimeError(
                            "Move the pointer inside Roblox before clicking."
                        )
            tap(keys[0])
        except RuntimeError as err:
            stop("Blocked")
            note.config(text=str(err))
        else:
            count += 1
            if advanced:
                remaining -= 1
                n = points[index][2]
                progress = f"Position {index + 1}   •   {n - remaining} / {n} sent"
                if remaining == 0:
                    index = (index + 1) % len(points)
                    remaining = points[index][2]
            due += period
            if due < time.monotonic():
                due = time.monotonic() + period
            if total and count >= total:
                stop("Complete")
            else:
                status("Running")
    root.after(5 if running or capture is not None else 12, tick)


import itertools
from tkinter import ttk


def rule(p):
    frame(p, field).configure(height=1)


def preferences():
    global settings_open
    hide_targets()
    stop("Idle")
    settings_open = True
    body.pack_forget()
    foot.pack_forget()
    prefs.pack(fill="both", padx=16, before=note)
    for i, w in enumerate(tabs):
        w.config(bg="#30392b" if i == 2 else bg, fg=mint if i == 2 else muted)
    note.config(text="Saved automatically. Choose Simple or Advanced to play.")


def update_options():
    global points
    if options["relative"].get():
        if points is desktop_points and not game_points and desktop_points:
            try:
                box = rw.bounds(rw.find())
                if all(rw.inside(box, p) for p in desktop_points):
                    game_points.extend(
                        [[x - box[0], y - box[1], n] for x, y, n in desktop_points]
                    )
                    note.config(text="Copied your positions relative to Roblox.")
                else:
                    note.config(text="Record new positions inside Roblox in Advanced.")
            except RuntimeError:
                note.config(text="Open Roblox to record new window positions.")
        points = game_points
    else:
        points = desktop_points
    refresh(0)
    save()


def mode(value):
    global advanced, settings_open
    if settings_open:
        settings_open = False
        prefs.pack_forget()
        body.pack(fill="x", padx=16, before=note)
        foot.pack(fill="x", padx=14, pady=(0, 16))
    if not value:
        hide_targets()
    advanced = value
    for i, w in enumerate(tabs):
        w.config(bg="#30392b" if i == value else bg, fg=mint if i == value else muted)
    positions_title.config(
        text="Roblox positions" if options["relative"].get() else "Positions"
    )
    repeat_label.config(text="Loops" if value else "Repeats")
    if value:
        area.pack(side="left", fill="both", expand=True, padx=(10, 0))
        extras.pack(fill="x")
        motionbox.pack(fill="x")
    else:
        area.pack_forget()
        extras.pack_forget()
        motionbox.pack_forget()
    stop("Ready")


head = frame(root, bg, padx=20, pady=15)
logo = tk.Canvas(head, width=33, height=32, bg=bg, highlightthickness=0)
logo.pack(side="left")
for i, h in enumerate([8, 19, 30, 16, 8]):
    logo.create_line(
        3 + i * 6,
        16 - h / 2,
        3 + i * 6,
        16 + h / 2,
        width=4,
        fill=mint,
        capstyle="round",
    )
label(head, "Pulse", 17, ink, True, side="left", padx=(6, 22))
tabs = [
    button(head, "Simple", lambda: mode(False), 9),
    button(head, "Advanced", lambda: mode(True), 11),
    button(head, "Settings", preferences, 10),
]
badge = label(head, "", 10, muted, True, side="right", padx=(16, 0))
body = frame(root, bg, padx=16)
left = tk.Frame(body, bg=panel)
left.pack(side="left", fill="both", expand=True)
card = frame(left, padx=16, pady=12)


def section(p, title):
    label(p, title, 9, muted, True, anchor="w", pady=(4, 6))


def setting(p, title):
    row = frame(p, pady=3)
    caption = label(row, title, 10, ink, side="left", padx=(0, 12))
    group = tk.Frame(row, bg=panel)
    group.pack(side="right")
    return caption, group


def number(p, title, v, unit="ms"):
    caption, g = setting(p, title)
    e = entry(g, v)
    label(g, unit, 9, muted, side="left").config(width=7, anchor="w")
    return caption, e


section(card, "KEY BINDINGS")
binds = []


def keyrow(p, title, i):
    _, g = setting(p, title)
    binds.append(button(g, name(keys[i]), lambda: bind(i), 15))


for i, title in enumerate(["Repeat input", "Start", "Stop"]):
    keyrow(card, title, i)
extras = tk.Frame(card, bg=panel)
keyrow(extras, "Add position", 3)
timing = frame(left, padx=16, pady=(0, 12))
rule(timing)
section(timing, "PLAYBACK")
_, ms = number(timing, "Interval", delay)
repeat_label, times = number(timing, "Loops", limit, "×")
label(timing, "0 = continuous", 9, muted, anchor="e", pady=(0, 4))
motionbox = tk.Frame(timing, bg=panel)
_, start_group = setting(motionbox, "Start in")
start_in = entry(start_group, start_value)
unit = tk.StringVar(value=start_unit)
unit_menu = tk.OptionMenu(start_group, unit, *units)
unit_menu.configure(
    width=3,
    font=("Segoe UI", 9),
    relief="flat",
    bg=field,
    fg=ink,
    activebackground=mint,
    activeforeground=bg,
    bd=0,
    highlightthickness=0,
    cursor="hand2",
)
unit_menu["menu"].configure(
    bg=field, fg=ink, activebackground=mint, activeforeground=bg
)
unit_menu.pack(side="left")

area = tk.Frame(body, bg=panel)
inner = frame(area, padx=16, pady=12)
titlebar = frame(inner)
positions_title = label(titlebar, "Positions", 13, ink, True, side="left")


def sync_alert():
    sound_check.configure(
        state="normal" if detect.get() and not running else "disabled",
        disabledforeground="#797d84",
    )


def check(p, title, var):
    w = tk.Checkbutton(
        p,
        text=title,
        variable=var,
        bg=panel,
        fg=ink,
        selectcolor=field,
        activebackground=panel,
        activeforeground=mint,
        font=("Segoe UI", 10),
        cursor="hand2",
        highlightthickness=0,
    )
    w.pack(side="left")
    return w


game = frame(motionbox, pady=(12, 0))
rule(game)
game_title = frame(game, pady=(8, 4))
label(game_title, "ROBLOX", 9, muted, True, side="left")
guard = frame(game)
guard_check = check(guard, "Death detection", detect)
hint = label(game_title, " ? ", 10, mint, True, side="right")
hint.config(cursor="question_arrow")
tip = tk.Toplevel(root)
tip.withdraw()
tip.overrideredirect(True)
tip.attributes("-topmost", True)
tk.Label(
    tip,
    text="Roblox only • Super Power Training Simulator\nExperimental. Other games may be added on request.\nKeep Roblox visible and focused. Stops on a confirmed respawn shield.",
    justify="left",
    bg=field,
    fg=ink,
    padx=12,
    pady=10,
).pack()


def show_hint(e):
    tip.geometry(f"+{e.x_root + 12}+{e.y_root + 12}")
    tip.deiconify()


hint.bind("<Enter>", show_hint)
hint.bind("<Leave>", lambda e: tip.withdraw())
alerts = frame(game)
sound_check = check(alerts, "Play sound on death", alert)
guard_check.configure(command=sync_alert)
markers = []
drag = None
u.SetWindowPos.argtypes = [
    c.c_void_p,
    c.c_void_p,
    c.c_int,
    c.c_int,
    c.c_int,
    c.c_int,
    c.c_uint,
]


def hide_targets(event=None):
    global drag
    drag = None
    for win in markers:
        win.destroy()
    markers.clear()
    show.config(text="Show targets", bg=field, fg=ink)
    if event is not None:
        note.config(text="Targets hidden.")


def position_marker(i):
    x, y = screen_point(i, marker_box)
    win = markers[i]
    handle = u.GetAncestor(win.winfo_id(), 2)
    u.SetWindowPos(handle, -1, x - 40, y - 40, 81, 81, 0x10)


def begin_drag(e, i):
    global drag
    if running or capture is not None:
        return
    select(i)
    x, y = screen_point(i, marker_box)
    drag = (i, e.x_root - x, e.y_root - y)
    e.widget.grab_set()


def move_marker(e):
    if drag is None:
        return
    i, dx, dy = drag
    left, top, w, h = [u.GetSystemMetrics(k) for k in range(76, 80)]
    x = max(left, min(left + w - 1, e.x_root - dx))
    y = max(top, min(top + h - 1, e.y_root - dy))
    if marker_box:
        left, top, w, h = marker_box
        x = max(0, min(w - 1, x - left))
        y = max(0, min(h - 1, y - top))
    points[i][:2] = [x, y]
    position_marker(i)
    lst.item(str(i), values=(f"{i + 1:02}", x, y, points[i][2]))
    draw()
    note.config(text=f"Target {i + 1}     X {x}     Y {y}     •     Release to save")


def finish_drag(e):
    global drag
    if drag is None:
        return
    move_marker(e)
    e.widget.grab_release()
    drag = None
    note.config(text="Position updated. Right-click a marker to hide all targets.")
    save()


def show_targets():
    if running or capture is not None:
        return
    if markers:
        hide_targets()
        note.config(text="Targets hidden.")
        return
    if not points:
        note.config(text=f"Press {name(keys[3])} to record a position first.")
        return
    global marker_box
    try:
        marker_box = rw.bounds(rw.find()) if options["relative"].get() else None
        for j in range(len(points)):
            screen_point(j, marker_box)
    except RuntimeError as err:
        note.config(text=str(err))
        return
    show.config(text="Hide targets", bg=mint, fg=bg)
    for i, pt in enumerate(points):
        win = tk.Toplevel(root)
        win.withdraw()
        win.overrideredirect(True)
        win.geometry(f"81x81+{max(0, pt[0] - 40)}+{max(0, pt[1] - 40)}")
        win.attributes("-topmost", True)
        clear = "#fe00fe"
        win.attributes("-transparentcolor", clear)
        win.configure(bg=clear)
        cv = tk.Canvas(
            win, width=81, height=81, highlightthickness=0, bg=clear, cursor="fleur"
        )
        cv.pack()
        for color, width in [(bg, 6), (mint, 2)]:
            cv.create_oval(19, 19, 61, 61, outline=color, width=width)
            for x, y in [(1, 0), (0, 1)]:
                cv.create_line(
                    40 - x * 28,
                    40 - y * 28,
                    40 + x * 28,
                    40 + y * 28,
                    fill=color,
                    width=width,
                )
        cv.create_oval(50, 3, 77, 30, fill=mint, outline=bg, width=2)
        cv.create_text(64, 16, text=str(i + 1), font=("Segoe UI", 10, "bold"), fill=bg)
        cv.bind("<ButtonPress-1>", lambda e, j=i: begin_drag(e, j))
        cv.bind("<B1-Motion>", move_marker)
        cv.bind("<ButtonRelease-1>", finish_drag)
        cv.bind("<Button-3>", hide_targets)
        win.protocol("WM_DELETE_WINDOW", lambda: hide_targets(True))
        markers.append(win)
        win.deiconify()
        win.update_idletasks()
        position_marker(i)
    note.config(text="Drag a crosshair or number. Right-click to hide all targets.")


show = button(titlebar, "Show targets", show_targets, 12)
show.pack_configure(side="right", padx=(14, 0))
summary = label(titlebar, "", 9, muted, side="right")
chart = tk.Canvas(inner, width=410, height=148, bg=bg, highlightthickness=0)
chart.pack(fill="x", pady=(9, 10))


def draw(event=None):
    chart.delete("all")
    w = max(410, chart.winfo_width())
    h = 148
    total_presses = sum(p[2] for p in points)
    summary.config(
        text=f"{total_presses} {'press' if total_presses == 1 else 'presses'} per loop"
    )
    for x in range(10, w, 16):
        for y in range(8, h, 16):
            chart.create_line(x, y, x + 2, y, fill="#36383b")
    if not points:
        chart.create_text(
            w / 2,
            h / 2,
            text=f"Press {name(keys[3])} at your first position",
            fill=muted,
            font=("Segoe UI", 11),
        )
        return
    xs, ys, _ = zip(*points)
    scale = min(
        (w - 70) / max(1, max(xs) - min(xs)), (h - 50) / max(1, max(ys) - min(ys))
    )
    coords = [
        (
            w / 2 + (x - (min(xs) + max(xs)) / 2) * scale,
            h / 2 + (y - (min(ys) + max(ys)) / 2) * scale,
        )
        for x, y, _ in points
    ]
    for a, b in itertools.pairwise(coords):
        chart.create_line(*a, *b, fill="#98ac78", width=2, dash=(5, 4))
    if len(coords) > 2:
        chart.create_line(*coords[-1], *coords[0], fill="#60645b", dash=(2, 5))
    active = lst.curselection()
    for j, (x, y) in enumerate(coords):
        on = j in active
        if on:
            chart.create_oval(
                x - 18, y - 18, x + 18, y + 18, outline="#778d4d", width=1
            )
        chart.create_oval(
            x - 13, y - 13, x + 13, y + 13, fill=mint if on else "#44484b", outline=""
        )
        chart.create_text(
            x, y, text=str(j + 1), fill=bg if on else ink, font=("Segoe UI", 10, "bold")
        )
        for item in chart.find_all()[-2:]:
            chart.tag_bind(
                item, "<Button-1>", lambda e, i=j: select(i) if not running else None
            )
            chart.tag_bind(item, "<Enter>", lambda e: chart.config(cursor="hand2"))
            chart.tag_bind(item, "<Leave>", lambda e: chart.config(cursor=""))


chart.bind("<Configure>", draw)
style = ttk.Style()
style.theme_use("clam")
style.configure(
    "Treeview",
    background=panel,
    fieldbackground=panel,
    foreground=ink,
    borderwidth=0,
    rowheight=32,
    font=("Consolas", 11),
)
style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
style.configure(
    "Treeview.Heading",
    background=panel,
    foreground=muted,
    relief="flat",
    borderwidth=0,
    font=("Segoe UI Semibold", 9),
)
style.map("Treeview.Heading", background=[("active", panel)])
style.map(
    "Treeview", background=[("selected", "#39432e")], foreground=[("selected", mint)]
)


class Table(ttk.Treeview):
    def curselection(self):
        return tuple(int(k) for k in self.selection())


lst = Table(
    inner,
    columns=("Order", "X", "Y", "Presses"),
    show="headings",
    height=4,
    selectmode="browse",
)
for col in lst["columns"]:
    lst.heading(col, text=col)
    lst.column(col, width=94, anchor="center")
lst.pack(fill="x")


def select(i):
    lst.selection_set(str(i))
    lst.see(str(i))


def refresh(i):
    visible = bool(markers)
    if visible:
        hide_targets()
    lst.delete(*lst.get_children())
    for j, (x, y, n) in enumerate(points):
        lst.insert("", "end", iid=str(j), values=(f"{j + 1:02}", x, y, n))
    if points:
        select(min(i, len(points) - 1))
    else:
        draw()
    if visible and points:
        show_targets()


rule(inner)
row = frame(inner, pady=(10, 0))
label(row, "Presses", side="left")
amount = entry(row, "1")


def quantity():
    try:
        n = int(amount.get())
        if n > 0:
            return n
    except ValueError:
        pass
    note.config(text="Enter a positive whole number of sends.")


def record():
    xy = cursor()
    n = quantity()
    if xy and n:
        if options["relative"].get():
            try:
                hwnd = rw.find()
                box = rw.bounds(hwnd)
                if not rw.inside(box, xy) or target(*xy) != hwnd:
                    raise RuntimeError("Hover inside Roblox to record a position.")
                xy = (xy[0] - box[0], xy[1] - box[1])
            except RuntimeError as err:
                note.config(text=str(err))
                return
        points.append([*xy, n])
        refresh(len(points) - 1)
        save()
        note.config(
            text=f"Added position {len(points)} at {xy}. Press {name(keys[3])} to add another."
        )


def edit(action):
    if not lst.curselection():
        return
    i = lst.curselection()[0]
    if action == "remove":
        points.pop(i)
    elif action == "update":
        n = quantity()
        if not n:
            return
        points[i][2] = n
    else:
        j = i + action
        if not 0 <= j < len(points):
            return
        points[i], points[j] = points[j], points[i]
        i = j
    refresh(i)
    save()


def load_count(event):
    if not running and lst.curselection():
        amount.delete(0, "end")
        amount.insert(0, str(points[lst.curselection()[0]][2]))
    draw()


lst.bind("<<TreeviewSelect>>", load_count)
lst.bind("<Button-1>", lambda e: "break" if running else None)
refresh(0)
if points:
    load_count(None)
travel = frame(inner, pady=(14, 0))
rule(travel)
section(travel, "POINTER TIMING")
pair = frame(travel)
for title, value in [("Glide", slide_ms), ("After arrival", wait_ms)]:
    group = tk.Frame(pair, bg=panel)
    group.pack(side="left" if title == "Glide" else "right")
    label(group, title, side="left", padx=(0, 6))
    editor = entry(group, value)
    label(group, "ms", 9, muted, side="left")
    if title == "Glide":
        slide = editor
    else:
        wait = editor
controls = [
    guard_check,
    sound_check,
    start_in,
    unit_menu,
    show,
    *tabs,
    slide,
    wait,
    amount,
    button(row, "Apply", lambda: edit("update"), 9),
    button(row, "↑", lambda: edit(-1), 4),
    button(row, "↓", lambda: edit(1), 4),
    button(row, "Remove", lambda: edit("remove"), 12),
]
amount.bind("<Return>", lambda e: edit("update") if not running else None)
note = label(root, "", 10, muted, pady=11, padx=16)
foot = frame(root, bg, padx=14, pady=(0, 16))
go = button(foot, "▶   Start", start, 14, mint)
halt = button(foot, "■   Stop", stop, 14)
halt.configure(activebackground="#ffac98")
counter = label(foot, "", 11, ink, True, side="right", padx=6)
prefs = tk.Frame(root, bg=panel)
settings_card = frame(prefs, padx=20, pady=16)
label(settings_card, "Roblox", 15, ink, True, anchor="w")
label(
    settings_card,
    "Uses your desktop mouse and keyboard during playback.",
    10,
    muted,
    anchor="w",
    pady=(3, 14),
)
for key, title, help_text in [
    (
        "auto",
        "Auto-focus Roblox",
        "Bring Roblox forward at playback and restore focus if lost.",
    ),
    (
        "relative",
        "Window-relative positions",
        "Advanced uses a separate list that moves with the game window.",
    ),
    (
        "pause",
        "Pause on focus loss",
        "After playback starts, wait for you to return instead of refocusing.",
    ),
    (
        "close",
        "Stop if Roblox closes",
        "When off, reconnect by pressing Start after reopening Roblox.",
    ),
]:
    rule(settings_card)
    line = frame(settings_card, pady=(9, 1))
    cb = check(line, title, options[key])
    cb.configure(command=update_options)
    label(settings_card, help_text, 9, muted, anchor="w", padx=(24, 0), pady=(0, 10))
mode(advanced)
root.protocol("WM_DELETE_WINDOW", lambda: (save(), root.destroy()))
if "--test" in sys.argv:
    root.update()
    assert c.sizeof(Input) == 40
    sent = []
    save = lambda: None
    held = lambda codes: set()
    tap = sent.append

    def glide(x, y):
        sent.append((x, y))
        return iter(())

    mode(True)
    points.clear()
    cursor = lambda: (-50, 10)
    amount.delete(0, "end")
    amount.insert(0, "2")
    record()
    cursor = lambda: (400, 200)
    record()
    amount.delete(0, "end")
    amount.insert(0, "1")
    edit("update")
    times.delete(0, "end")
    times.insert(0, "2")
    start()
    for _ in range(8):
        due = 0
        tick()
    assert (
        sent == [(-50, 10), keys[0], (-50, 10), keys[0], (400, 200), keys[0]] * 2
        and not running
    ), sent
    print("Loop test passed")
else:
    tick()
    root.mainloop()
