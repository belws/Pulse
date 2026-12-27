import ctypes as c
import json
import math
import random
import sys
import time
import tkinter as tk
import winsound
from copy import deepcopy
from ctypes.wintypes import POINT
from pathlib import Path
from tkinter import messagebox, simpledialog
from types import SimpleNamespace

import positions
import health
import respawn
import roblox_window as rw
from instances import Claim
from studio import Studio, either_wait, path_order

VERSION = "0.12.0-alpha"
if sys.platform != "win32" or c.sizeof(c.c_void_p) != 8:
    raise SystemExit("Pulse requires 64-bit Windows and 64-bit Python.")
u = c.WinDLL("user32", use_last_error=True)
u.SetProcessDPIAware()
u.GetAsyncKeyState.restype = c.c_short
base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent
testing = "--test" in sys.argv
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


def in_range(actual, goal, radius):
    return actual is not None and math.dist(actual, goal) <= radius


def glide_path(origin, target, bounds, seconds, curved, shake, rng=random):
    """Sample one route by elapsed time so frame rate doesn't affect its shape."""
    x0, y0 = origin
    dx, dy = target[0] - x0, target[1] - y0
    length = math.hypot(dx, dy)
    left, top, w, h = bounds
    right, bottom = left + w - 1, top + h - 1
    if curved and length:
        nx, ny = -dy / length, dx / length
        arc = rng.choice((-1, 1)) * min(80, length * rng.uniform(0.055, 0.135))
        skew = rng.uniform(-0.6, 0.6)
        amplitude = min(shake, length * 0.035)
        waves = [
            (
                weight,
                math.tau * min(24, seconds * rng.uniform(low, high)),
                rng.uniform(0, math.tau),
            )
            for weight, low, high in ((0.65, 3, 5), (0.35, 7, 10))
        ]

    def sample(t):
        if t <= 0:
            return origin
        if t >= 1 or not length:
            return target
        f = t * t * t * (10 + t * (-15 + 6 * t))
        x, y = x0 + dx * f, y0 + dy * f
        if curved:
            # Fade both the bend and tremor to zero at either end.
            envelope = 4 * f * (1 - f)
            wobble = sum(
                weight * math.sin(rate * t + phase) for weight, rate, phase in waves
            )
            offset = envelope * (arc * (1 + skew * (2 * f - 1)) + amplitude * wobble)
            x += nx * offset
            y += ny * offset
        return max(left, min(right, round(x))), max(top, min(bottom, round(y)))

    return sample


def move_step(api, x, y, bounds, direct=False):
    """Keep the original easing and switch only the remaining samples of this glide."""
    if not direct:
        left, top, width, height = bounds
        event = Input()
        event.data[0] = int((x - left + 0.5) * 65536 / width)
        event.data[1] = int((y - top + 0.5) * 65536 / height)
        event.data[3] = 0xC001
        c.set_last_error(0)
        if api.SendInput(1, c.byref(event), c.sizeof(Input)) == 1:
            return False
        if c.get_last_error() == 5:
            raise RuntimeError("Pointer access denied (5). Check window permissions.")
    c.set_last_error(0)
    if not api.SetCursorPos(x, y):
        code = c.get_last_error()
        detail = f" ({code})" if code else ""
        raise RuntimeError(f"Pointer unavailable{detail}. Check focus and mouse lock.")
    return True


def input_pair(k):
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
    return events


bg, panel, field, ink, muted, mint = (
    "#17181a",
    "#202124",
    "#303236",
    "#f5f5f1",
    "#b2b4ba",
    "#caf36c",
)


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


def build_profile(app, profile_id, profile_dir):
    root = tk.Frame(app.root, bg=bg)
    config = profile_dir / "settings.json"
    pointer = Claim("test.pointer" if testing else "pointer")
    due = None
    duration = None
    index = None
    period = None
    progress = None
    remaining = None
    settle = None
    total = None

    def tap(k):
        nonlocal pressed
        events = input_pair(k)
        if testing:
            raise AssertionError("Unexpected system input")
        if uses_points():
            if u.SendInput(1, c.byref(events[0]), c.sizeof(Input)) != 1:
                raise RuntimeError("Windows blocked the press.")
            try:
                time.sleep(min(0.075, period * 0.35))
            finally:
                if u.SendInput(1, c.byref(events[1]), c.sizeof(Input)) != 1:
                    pressed = k
                    raise RuntimeError("Retrying input release.")
        else:
            sent = u.SendInput(2, events, c.sizeof(Input))
            if sent != 2:
                if sent == 1:
                    pressed = k
                raise RuntimeError("Waiting for Windows to allow input.")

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
        left, top, width, height = [u.GetSystemMetrics(i) for i in range(76, 80)]
        if not (left <= x < left + width and top <= y < top + height):
            raise RuntimeError("Position outside the desktop. Record it again.")
        hwnd = target(x, y)
        if not hwnd or hwnd == u.GetAncestor(root.winfo_id(), 2):
            raise RuntimeError("Move Pulse away from the recorded position.")
        keyboard = keys[0] not in mouse
        switching = keyboard and hwnd != u.GetForegroundWindow()
        if pressed is not None and hwnd != press_window:
            raise RuntimeError("Held glides must stay inside one window.")
        if switching:
            u.SetForegroundWindow(hwnd)
        radius = 6 if tolerance.get() and not keyboard and hold_seconds is None else 0
        move_needed = not in_range(origin, (x, y), radius)
        if move_needed:
            status("Moving")
            bounds = (left, top, width, height)
            if (
                session
                and rw.inside(session.box, origin)
                and rw.inside(session.box, (x, y))
            ):
                bounds = session.box
            sample = glide_path(
                origin, (x, y), bounds, duration, curved.get(), shake.get()
            )
            begin = time.monotonic()
            direct = False
            last = origin
            while True:
                t = min(1.0, (time.monotonic() - begin) / duration)
                px, py = sample(t)
                if (px, py) != last:
                    direct = move_step(u, px, py, (left, top, width, height), direct)
                    last = px, py
                if t == 1:
                    break
                yield
            yield
            actual = cursor()
            if not radius and actual and 0 < math.dist(actual, (x, y)) <= 2:
                u.SetCursorPos(x, y)
        if move_needed or switching or remaining == points[index][2]:
            status("Waiting")
            ready = time.monotonic() + max(settle, 0.1 if switching else 0)
            yield
            while time.monotonic() < ready:
                yield
        actual = cursor()
        if not in_range(actual, (x, y), radius):
            raise RuntimeError("Pointer did not stay at the target. Check mouse lock.")
        if keyboard and u.GetForegroundWindow() != hwnd:
            raise RuntimeError("Focus the target window and use the start key.")
        if target(x, y) != hwnd or target(*actual) != hwnd:
            raise RuntimeError("Target moved. Check your recorded positions.")

    units = {"ms": 0.001, "s": 1, "min": 60, "h": 3600}
    key_only = tk.BooleanVar(value=False)
    hold_enabled = tk.BooleanVar(value=False)
    hold_unit = tk.StringVar(value="s")
    hold_text = "1"
    hold_seconds = None
    pressed = None
    release_at = 0
    press_window = None
    start_value, start_unit = "0", "s"
    countdown = False
    watch = None
    hp = None
    session = None
    focus_message = ""
    settings_open = False
    options = {
        key: tk.BooleanVar(value=False)
        for key in ("auto", "relative", "pause", "close")
    }
    desktop_points = points
    game_points = []
    marker_box = None
    detect = tk.BooleanVar(value=False)
    alert = tk.BooleanVar(value=False)
    motion = None
    curved = tk.BooleanVar(value=True)
    tolerance = tk.BooleanVar(value=True)
    shake = tk.IntVar(value=4)
    slide_ms, wait_ms = "350", "150"
    delay, limit = "100", "0"
    try:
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
                if positions.valid(r, True)
            ]
            if options["relative"].get():
                points = game_points
            advanced = bool(saved.get("advanced"))
            detect.set(saved.get("death_detection") is True)
            alert.set(saved.get("death_alert") is True)
            key_only.set(saved.get("key_only") is True)
            hold_enabled.set(saved.get("held") is True)
            hold_text = saved.get("hold_value", "1")
            if saved.get("hold_unit") in units:
                hold_unit.set(saved["hold_unit"])
            start_value = saved.get("start_in", "0")
            if saved.get("start_unit") in units:
                start_unit = saved["start_unit"]
            tolerance.set(saved.get("click_tolerance", True) is True)
            curved.set(saved.get("curved", True) is True)
            if type(saved.get("shake")) is int:
                shake.set(max(0, min(12, saved["shake"])))
            slide_ms, wait_ms = saved.get("slide", "350"), saved.get("wait", "150")
    except (OSError, ValueError, TypeError, KeyError):
        pass

    running = False
    capture = None
    count = 0
    previous = set()

    in_studio = False
    original = None
    path_index = 0
    path_pass = 1
    step_count = 0
    waiting = False
    path_ordered = []

    def chosen_hold():
        if not hold_enabled.get():
            return None
        try:
            seconds = float(hold_entry.get().replace(",", ".")) * units[hold_unit.get()]
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError
            return seconds
        except ValueError:
            raise ValueError(
                "Held duration must be zero or a positive number."
            ) from None

    def uses_points():
        # Studio always uses its saved preset, independent of the editor toggle.
        return advanced and bool(points) and (
            in_studio and running or keys[0] in mouse or not key_only.get()
        )

    def snapshot():
        data = {
            "key": keys[0],
            "hold": chosen_hold(),
            "hold_unit": hold_unit.get(),
            "ms": float(ms.get().replace(",", ".")),
            "limit": int(times.get()),
            "points": deepcopy(points) if uses_points() else [],
            "relative": uses_points() and options["relative"].get(),
            "slide": int(slide.get()) if uses_points() else 350,
            "wait": int(wait.get()) if uses_points() else 150,
        }
        if advanced and not points and keys[0] in mouse:
            raise ValueError("Record a position in Advanced before saving this preset.")
        validate(data)
        return data

    def validate(data):
        h = data.get("hold")
        if h is not None and (not math.isfinite(h) or h < 0):
            raise ValueError(
                "Held must be zero or a positive duration."
            )
        if data["key"] in keys[1:]:
            raise ValueError(
                "Preset input conflicts with a hotkey. Change the binding first."
            )
        if (
            not 0 < data["key"] < 255
            or not math.isfinite(data["ms"])
            or (
                data["ms"] < 10
                and not (data["ms"] == 0 and h is not None and (data["points"] or h == 0))
            )
            or not 0 <= data["limit"] <= 999999
        ):
            raise ValueError("Check the interval and repeat count before saving.")
        if not 50 <= data["slide"] <= 60000 or not 0 <= data["wait"] <= 60000:
            raise ValueError("Check pointer timing before saving.")
        if any(
            not positions.valid(p, data["relative"])
            for p in data["points"]
        ):
            raise ValueError("Invalid preset coordinates.")

    def load_preset(data):
        nonlocal points
        validate(data)
        keys[0] = data["key"]
        hold_enabled.set(data.get("hold") is not None)
        if hold_enabled.get():
            u_name = data.get("hold_unit", "s")
            hold_unit.set(u_name if u_name in units else "s")
            hold_entry.config(state="normal")
            hold_entry.delete(0, "end")
            hold_entry.insert(0, format(data["hold"] / units[hold_unit.get()], ".12g"))
        key_only.set(False)
        if data["points"]:
            options["relative"].set(data["relative"])
            points = game_points if data["relative"] else desktop_points
            points[:] = deepcopy(data["points"])
            refresh(0)
        for entry_widget, value in [
            (ms, data["ms"]),
            (times, data["limit"]),
            (slide, data["slide"]),
            (wait, data["wait"]),
        ]:
            entry_widget.delete(0, "end")
            entry_widget.insert(0, str(value))
        mode(bool(data["points"]))
        save()

    def launch():
        nonlocal hp
        if pressed is not None:
            return
        if not in_studio:
            start()
            return
        nonlocal \
            original, \
            path_ordered, \
            path_index, \
            path_pass, \
            count, \
            running, \
            session, \
            watch, \
            due, \
            progress
        if running or studio.modal or studio.drag or studio.error:
            return
        try:
            path_ordered = path_order(studio.nodes)
            use_hp = any(studio.nodes[k].get("low_hp") or studio.nodes[k].get("full_hp")
                         for k in path_ordered)
            until_death = any(
                studio.nodes[k]["kind"] == "preset"
                and studio.library[studio.nodes[k]["ref"]]["data"].get("hold") == 0
                for k in path_ordered
            )
            needs_game = use_hp or until_death
            for n in (studio.nodes[k] for k in path_ordered):
                if (
                    n.get("death")
                    or either_wait(n)
                    or (n["kind"] in ("preset", "wait") and not n["value"])
                ) and not (detect.get() or until_death):
                    raise ValueError(
                        "Enable Death detection in Advanced to run this path."
                    )
            for k in path_ordered:
                n = studio.nodes[k]
                if n["kind"] == "preset":
                    d = studio.library[n["ref"]]["data"]
                    validate(d)
                    needs_game |= d["relative"] or (d["key"] not in mouse and not testing)
            if (
                detect.get()
                or needs_game
                or any(options[k].get() for k in ("auto", "pause", "close"))
            ):
                session = rw.Session(
                    options["auto"].get(),
                    options["pause"].get(),
                    options["close"].get(),
                )
        except (RuntimeError, ValueError, TypeError, KeyError, OverflowError) as err:
            note.config(text=str(err))
            return
        hp = health.Health() if use_hp else None
        original = (advanced, points, keys[0], options["relative"].get())
        running = True
        count = 0
        progress = ""
        path_index = 0
        path_pass = 1
        due = time.monotonic() + 0.4
        if detect.get() or until_death:
            watch = respawn.Detector()
            watch.window = None
            watch.next_sample = due
        for w in [ms, times, go, *controls, *binds]:
            w.config(state="disabled")
        studio.lock(True)
        begin_step()

    def begin_step():
        nonlocal hold_seconds
        nonlocal \
            advanced, \
            points, \
            index, \
            remaining, \
            total, \
            period, \
            duration, \
            settle, \
            waiting, \
            due, \
            step_count, \
            progress
        k = path_ordered[path_index]
        n = studio.nodes[k]
        studio.active = k
        studio.draw()
        step_count = 0
        waiting = n["kind"] == "wait"
        if waiting:
            due = max(time.monotonic(), due) + n["value"] / 1000
            progress = "Wait"
            status("Waiting")
            return
        item = studio.library[n["ref"]]
        data = item["data"]
        points = data["points"]
        advanced = bool(points)
        options["relative"].set(data["relative"])
        keys[0] = data["key"]
        hold_seconds = data.get("hold")
        period = data["ms"] / 1000
        duration = data["slide"] / 1000
        settle = data["wait"] / 1000
        index = 0
        remaining = points[0][2] if advanced else 0
        total = 0 if hold_seconds == 0 else n["value"] * (sum(p[2] for p in points) if advanced else 1)
        progress = item["name"]
        status("Running")

    def advance_path():
        nonlocal path_index, path_pass, due
        dest = studio.nodes[studio.active]["next"]
        if dest:
            path_index = path_ordered.index(dest)
        else:
            if studio.repeat and path_pass >= studio.repeat:
                stop("Complete")
                return
            path_index = 0
            path_pass += 1
        if studio.nodes[path_ordered[path_index]]["kind"] == "wait" or waiting:
            due = time.monotonic()
        begin_step()

    def save():
        if original is not None:
            return
        try:
            temp = config.with_suffix(".json.tmp")
            temp.write_text(
                json.dumps(
                    {
                        "keys": keys,
                        "ms": ms.get(),
                        "limit": times.get(),
                        "points": desktop_points,
                        "game_points": game_points,
                        "roblox": {key: var.get() for key, var in options.items()},
                        "advanced": advanced,
                        "curved": curved.get(),
                        "shake": shake.get(),
                        "click_tolerance": tolerance.get(),
                        "slide": slide.get(),
                        "wait": wait.get(),
                        "start_in": start_in.get(),
                        "start_unit": unit.get(),
                        "held": hold_enabled.get(),
                        "key_only": key_only.get(),
                        "hold_value": hold_entry.get(),
                        "hold_unit": hold_unit.get(),
                        "death_detection": detect.get(),
                        "death_alert": alert.get(),
                    }
                )
            )
            temp.replace(config)
        except OSError:
            note.config(text="Couldn't save settings.")

    def status(s):
        badge.config(text="●  " + s, fg=mint if running else muted)
        if in_studio or (
            advanced and hold_enabled.get() and ms.get().strip() in ("0", "0.0")
        ):
            counter.config(text=f"{count:,} steps")
        else:
            counter.config(text="1 press" if count == 1 else f"{count:,} presses")
        if advanced and not running:
            draw()
        go.config(bg=field if running else mint)
        halt.config(bg="#ff937c" if running else field, fg=bg if running else ink)
        if in_studio:
            if running:
                node = studio.nodes[studio.active]
                desc = (
                    ("Waiting for death" if waiting_for_death() else "Waiting")
                    if waiting
                    else studio.library[node["ref"]]["name"]
                    + (f"   {step_count}/{total}" if total else "   ·   Until death")
                )
                note.config(
                    text=f"Pass {path_pass}    ·    Step {path_index + 1}/{len(path_ordered)}    ·    {desc}    ·    {name(keys[2])} to stop"
                )
            else:
                note.config(
                    text=f"Path {s.lower()}    ·    {count} steps"
                    if s != "Ready"
                    else studio_hint()
                )
        elif advanced and (running or s == "Complete"):
            note.config(
                text=progress
                + (
                    "   •   " + name(keys[2]) + " to stop"
                    if running
                    else "   •   Complete"
                )
            )

    def send_edge(key, up):
        event = input_pair(key)[int(up)]
        return u.SendInput(1, c.byref(event), c.sizeof(Input)) == 1

    def release_input():
        nonlocal pressed
        if pressed is None:
            return True
        if not send_edge(pressed, True):
            return False
        pressed = None
        return True

    def start_hold():
        nonlocal pressed, press_window, release_at
        key = keys[0]
        if key in held([key]):
            raise RuntimeError("Release the selected input before starting a hold.")
        press_window = u.GetForegroundWindow()
        if session and press_window != session.window:
            raise RuntimeError("Waiting for Roblox focus.")
        if not press_window or not send_edge(key, False):
            raise RuntimeError("Windows blocked the hold.")
        pressed = key
        release_at = next_deadline()
        status("Holding")
        show_hold()

    def joined_hold():
        return uses_points() and hold_seconds is not None and period == 0

    def final_step():
        return total > 0 and (step_count if in_studio else count) + 1 >= total

    def next_deadline():
        if hold_seconds == 0 and (in_studio or keys[0] not in mouse):
            return math.inf
        if hold_seconds:
            return time.monotonic() + hold_seconds
        if joined_hold() and len(points) > 1 and not final_step():
            return time.monotonic() + 0.05
        return math.inf

    def hold_tick():
        """With a zero release gap, advance logical steps under one physical press."""
        nonlocal motion, release_at, due
        if u.GetForegroundWindow() != press_window:
            recover("Return to the original window.", press_window)
            return
        if motion is not None:
            if next(motion, True) is not True:
                show_hold()
                return
            motion = None
            status("Holding")
        if time.monotonic() < release_at:
            show_hold()
            return
        due = time.monotonic()
        if not joined_hold() or final_step():
            if release_input():
                finish_press()
            else:
                recover("Retrying input release.")
            return
        previous_index = index
        finish_press()
        release_at = next_deadline()
        if index != previous_index:
            xy = screen_point(index, session.box if session else None)
            if target(*xy) != press_window:
                raise RuntimeError("Keep all held positions inside the same window.")
            if not in_studio:
                select(index)
            motion = glide(*xy)
        else:
            status("Holding")
        show_hold()

    def show_hold():
        left = release_at - time.monotonic()
        length = f"   ·   {max(0, left):.1f} s left" if math.isfinite(left) else ""
        if hold_seconds == 0 and watch and not math.isfinite(release_at):
            length = "   ·   Until death"
        prefix = f"Position {index + 1}/{len(points)}   ·   " if joined_hold() else ""
        if motion is not None and left <= 0:
            length = ""
        text = f"{prefix}Holding {name(pressed)}{length}   ·   {name(keys[2])} to release and stop"
        if note["text"] != text:
            note.config(text=text)

    retry_at = 0
    resume_window = None
    paused_at = None

    def recover(message, window=None):
        nonlocal retry_at, resume_window, paused_at, motion, focus_message
        now = time.monotonic()
        if paused_at is None:
            paused_at = now
        retry_at = now + 0.2
        resume_window = window
        motion = None
        if release_input():
            pointer.drop()
        else:
            message = "Retrying input release."
        if hp:
            hp.reset()
        if watch:
            watch.next_sample = 0
        if message != focus_message:
            focus_message = message
            status("Paused")
            note.config(text=message)
        return True

    def stop(reason="Stopped"):
        nonlocal hp
        hp = None
        nonlocal retry_at, resume_window, paused_at
        retry_at = 0
        resume_window = paused_at = None
        released = release_input()
        if released:
            pointer.drop()
        nonlocal running, capture, motion, countdown, watch, session, focus_message
        nonlocal original, advanced, points, waiting
        if original is not None:
            advanced, points, keys[0], relative = original
            options["relative"].set(relative)
            original = None
            waiting = False
            studio.lock(False)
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
        sync_hold()
        update_shake()
        status(reason)
        if not released:
            note.config(text="Windows blocked release. Tap the held input manually.")

    def waiting_for_death():
        return in_studio and waiting and not studio.nodes[studio.active]["value"]

    def on_respawn(now):
        nonlocal motion, due, path_index
        motion = None
        if not release_input():
            recover("Retrying input release.")
            return
        pointer.drop()
        if alert.get():
            winsound.MessageBeep()
        if waiting_for_death() or (
            in_studio
            and waiting
            and studio.nodes[studio.active].get("either")
            and not studio.nodes[studio.active].get("death")
        ):
            advance_path()
            return
        dest = studio.nodes[studio.active].get("death") if in_studio else None
        if (not dest and in_studio and not waiting and hold_seconds == 0
                and studio.nodes[studio.active]["next"]):
            due = now
            advance_path()
            return
        if not dest:
            stop("Respawn detected")
            note.config(text="Death camera detected. Playback stopped.")
            return
        path_index = path_ordered.index(dest)
        due = now
        begin_step()
        note.config(text="Death camera cleared. Following the coral wire.")

    def check_hp(now):
        nonlocal motion, path_index, due
        if now < hp.next_sample:
            return False
        hp.next_sample = now + 0.125
        node = studio.nodes[studio.active]
        hwnd = session.window
        if not watch and respawn.aerial(respawn.capture(hwnd)):
            hp.observe("unknown", node)
            return False
        state = health.read_bar(respawn.capture(hwnd, "right"))
        if state is None:
            state = "full_hp" if health.hud(respawn.capture(hwnd, "left")) else "unknown"
        if respawn.game_window() != hwnd:
            return recover("Waiting for Roblox focus.")
        edge = hp.observe(state, node)
        if not edge:
            return False
        if not release_input():
            return recover("Retrying input release.")
        pointer.drop()
        motion = None
        hp.latched = edge
        path_index = path_ordered.index(node[edge])
        due = now
        begin_step()
        return True

    def monitor():
        """Return True when the current tick must send no inputs."""
        nonlocal motion
        now = time.monotonic()
        try:
            watch.window = session.window
            if respawn.game_window() != watch.window:
                return recover("Waiting for Roblox focus.")
            # A death already detected before timeout keeps its route until respawn.
            if (
                in_studio
                and waiting
                and either_wait(studio.nodes[studio.active])
                and not watch.paused
                and now >= due
            ):
                advance_path()
                return True
            if now >= watch.next_sample:
                watch.next_sample = now + 0.125
                paused = watch.paused
                if watch.update(respawn.capture(watch.window), now):
                    if hp:
                        hp.reset()
                    on_respawn(now)
                    return True
                if watch.paused:
                    motion = None
                    status("Checking")
                    note.config(
                        text="Death detected. Waiting for the aerial view to clear…"
                    )
                elif paused:
                    status("Running")
            return watch.paused
        except (RuntimeError, OSError) as exc:
            return recover(f"{exc} Retrying…")

    def game_enabled():
        return any(options[k].get() for k in ("auto", "pause", "close")) or (
            advanced and options["relative"].get()
        )

    def playback_paused():
        nonlocal paused_at, due, focus_message, resume_window
        now = time.monotonic()
        if now < retry_at:
            return True
        if paused_at is not None and not release_input():
            return recover("Retrying input release.", resume_window)
        if resume_window and not session and u.GetForegroundWindow() != resume_window:
            return recover("Return to the original window.", resume_window)
        if session:
            try:
                message = session.poll()
            except (RuntimeError, OSError) as err:
                return recover(str(err))
            if message:
                return recover(message)
        if paused_at is not None:
            due += max(0, now - paused_at)
            paused_at = resume_window = None
            focus_message = ""
            status("Waiting" if waiting else "Running")
            if not advanced and not in_studio:
                note.config(text=f"Press {name(keys[2])} to stop.")
        if watch is not None and monitor():
            return True
        if hp:
            try:
                return check_hp(now)
            except (RuntimeError, OSError) as exc:
                return recover(f"{exc} Retrying…")
        return False

    def screen_point(i, box):
        x, y = points[i][:2]
        if options["relative"].get():
            if len(points[i]) == 3 and positions.bind_legacy(points, box):
                if in_studio and running:
                    studio.save()
                else:
                    save()
            dx, dy = positions.offset(points[i], box[2:])
            x, y = box[0] + dx, box[1] + dy
        if box and not rw.inside(box, (x, y)):
            raise RuntimeError("Position outside Roblox. Check your targets.")
        return x, y

    def start():
        nonlocal session, hold_seconds
        if settings_open:
            return
        nonlocal running, count, due, period, total, index, remaining
        nonlocal duration, settle, progress, countdown, watch
        if running or capture is not None:
            return
        try:
            hold_seconds = chosen_hold()
        except ValueError as err:
            note.config(text=str(err))
            return
        try:
            period = float(ms.get().replace(",", ".")) / 1000
            total = int(times.get())
            zero_gap = period == 0 and (hold_seconds == 0 or (
                uses_points() and hold_seconds is not None
            ))
            if (
                not math.isfinite(period)
                or (period < 0.01 and not zero_gap)
                or total < 0
            ):
                raise ValueError
        except ValueError:
            note.config(
                text="Use 0 or at least 10 ms and a whole loop count."
                if advanced and hold_enabled.get()
                else "Enter at least 10 ms and a whole repeat count of 0 or more."
            )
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
            if not points and keys[0] in mouse:
                note.config(text="Record at least one mouse position first.")
                return
        if uses_points():
            try:
                duration = int(slide.get()) / 1000
                settle = int(wait.get()) / 1000
                if not (0.05 <= duration <= 60 and 0 <= settle <= 60):
                    raise ValueError
            except (ValueError, OverflowError):
                note.config(text="Glide 50–60000 ms. Wait 0–60000 ms.")
                return
            index = 0
            remaining = points[0][2]
            total *= sum(pt[2] for pt in points)
        watch_death = (advanced and detect.get()) or (keys[0] not in mouse and hold_seconds == 0)
        if game_enabled() or watch_death or (keys[0] not in mouse and not testing):
            try:
                session = rw.Session(
                    options["auto"].get(),
                    options["pause"].get(),
                    options["close"].get(),
                )
            except RuntimeError as err:
                note.config(text=str(err))
                return
        hide_targets()
        click_info.config(text="")
        save()
        root.focus_set()
        running = True
        count = 0
        progress = f"Position 1   •   0 / {points[0][2]} sent" if uses_points() else "Key only" if keys[0] not in mouse else ""
        countdown = seconds > 0
        due = time.monotonic() + (seconds if countdown else 0.4)
        if watch_death:
            watch = respawn.Detector()
            watch.window = None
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
        nonlocal capture, previous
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

    def finish_press():
        nonlocal count, remaining, index, progress, due, step_count
        if pressed is None:
            pointer.drop()
        count += 1
        if uses_points():
            remaining -= 1
            n = points[index][2]
            progress = f"Position {index + 1}   •   {n - remaining} / {n} sent"
            if remaining == 0:
                index = (index + 1) % len(points)
                remaining = points[index][2]
        due += period
        if due < time.monotonic():
            due = time.monotonic() + period
        if in_studio:
            step_count += 1
            if total and step_count >= total:
                advance_path()
            else:
                status("Running")
        elif total and count >= total:
            stop("Complete")
        else:
            status("Running")

    def tick():
        try:
            playback_tick()
        except Exception as exc:
            if not running:
                raise
            recover(f"Playback paused. Retrying… {exc}")
            root.after(100, tick)

    def playback_tick():
        """Poll bindings and advance playback by at most one press."""
        nonlocal previous, due, motion, progress, countdown, session
        if pressed is None and motion is None:
            pointer.drop()
        visible = app.current == profile_id
        if not visible and not running and pressed is None:
            root.after(50, tick)
            return
        down = (
            held(range(1, 255) if capture is not None else keys[1:])
            if visible and (not app.editing or app.last)
            else set()
        )
        fresh = down - previous
        previous = down
        if capture is not None and root.focus_displayof() is None:
            stop("Ready")
        elif capture is not None:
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
            if keys[2] in fresh or running:
                app.stop_all()
        elif pressed is not None and not running:
            if not release_input():
                note.config(text="Release blocked. Tap the held input manually.")
        elif (
            settings_open
            or (in_studio and studio.modal)
            or drag is not None
            or (app.editing and not running)
        ):
            pass
        elif not in_studio and advanced and not running and keys[3] in fresh:
            record()
        elif keys[1] in fresh and not running and not app.editing:
            app.start_current()
        elif countdown and time.monotonic() < due:
            show_time_left()
        elif running and playback_paused():
            countdown = False
            if not release_input():
                recover("Retrying input release.")
        elif running and pressed is not None:
            try:
                hold_tick()
            except (RuntimeError, OSError) as err:
                recover(str(err))
        elif running and waiting_for_death():
            pass  # Only on_respawn can advance this step.
        elif running and in_studio and waiting:
            left = due - time.monotonic()
            if left <= 0:
                advance_path()
            else:
                suffix = " or death" if either_wait(studio.nodes[studio.active]) else ""
                text = f"Pass {path_pass}    ·    Step {path_index + 1}/{len(path_ordered)}    ·    Wait {left:.1f} s{suffix}    ·    {name(keys[2])} to stop"
                if note["text"] != text:
                    note.config(text=text)
        elif running and time.monotonic() >= due:
            if app.busy(profile_id, keys[0]) or (
                (uses_points() or keys[0] in mouse) and not pointer.take()
            ):
                if badge["text"] != "●  Waiting":
                    status("Waiting")
                    note.config(
                        text="Waiting for another profile to release the input."
                    )
                root.after(12, tick)
                return
            countdown = False
            try:
                if uses_points():
                    xy = screen_point(index, session.box if session else None)
                    if session and target(*xy) != session.window:
                        raise RuntimeError(
                            "Keep the target inside the visible Roblox window."
                        )
                    if motion is None:
                        if remaining == points[index][2]:
                            progress = (
                                f"Position {index + 1}   •   0 / {remaining} sent"
                            )
                            if not in_studio:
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
                    respawn.game_window() != watch.window
                    or (uses_points() and target(*xy) != watch.window)
                ):
                    raise RuntimeError(
                        "Keep the target inside the visible Roblox window."
                    )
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
                if hold_seconds is None:
                    point = None
                    if uses_points() and keys[0] in mouse and not testing:
                        point = cursor()
                        if (
                            not in_range(point, xy, 6 if tolerance.get() else 0)
                            or target(*point) != target(*xy)
                            or (session and target(*point) != session.window)
                        ):
                            raise RuntimeError("Pointer moved before the click.")
                    tap(keys[0])
                    if point:
                        x, y = point
                        if session and options["relative"].get():
                            x -= session.box[0]
                            y -= session.box[1]
                        click_info.config(text=f"Sent at {x}, {y}")
                else:
                    start_hold()
            except (RuntimeError, OSError) as err:
                recover(str(err))
            else:
                if pressed is None:
                    finish_press()
        root.after(5 if running or capture is not None else 12, tick)

    import itertools
    from tkinter import ttk

    def rule(p):
        frame(p, field).configure(height=1)

    def studio_hint():
        if studio.error:
            return studio.error
        if any(n["kind"] == "preset" and studio.library[n["ref"]]["data"].get("hold") == 0
               for n in studio.nodes.values()):
            return "Held 0 waits for death. Coral takes priority, then green. With no exit, playback stops."
        if any(
            n.get("death")
            or either_wait(n)
            or (n["kind"] in ("preset", "wait") and not n["value"])
            for n in studio.nodes.values()
        ):
            if not detect.get():
                return "Enable Death detection in Advanced to use this path."
            if any(either_wait(n) for n in studio.nodes.values()):
                return f"{name(keys[1])} to run   ·   {name(keys[2])} to stop   ·   Timer or death, whichever comes first"
            if any(
                n["kind"] == "wait" and not n["value"] for n in studio.nodes.values()
            ):
                return f"{name(keys[1])} to run   ·   {name(keys[2])} to stop   ·   Wait for death continues once per confirmed respawn"
            return f"{name(keys[1])} to run   ·   {name(keys[2])} to stop   ·   Select a preset to edit its On death route"
        guard = "   ·   Death detection on" if detect.get() else ""
        return f"{name(keys[1])} to run   ·   {name(keys[2])} to stop   ·   Use Wait instead of Start in{guard}"

    def open_studio():
        nonlocal in_studio
        if in_studio or running:
            return
        if settings_open:
            mode(advanced)
        hide_targets()
        stop("Ready")
        save()
        in_studio = True
        app.refresh()
        body.pack_forget()
        studio.pack(fill="both", padx=16, before=note)
        go.config(text="▶   Run path")
        for i, w in enumerate(tabs):
            w.config(bg="#30392b" if i == 3 else bg, fg=mint if i == 3 else muted)
        note.config(text=studio_hint())
        studio.fit()
        if studio.chosen == "start":
            chosen = next(
                (
                    k
                    for k, n in studio.nodes.items()
                    if n.get("death") or either_wait(n)
                ),
                None,
            )
            if chosen:
                studio.chosen = chosen
                studio.refresh(studio.nodes[chosen].get("ref"))

    def leave_studio():
        nonlocal in_studio
        if in_studio:
            studio.pack_forget()
            in_studio = False
            app.refresh()
            go.config(text="▶   Start")
            body.pack(fill="x", padx=16, before=note)

    def preferences():
        leave_studio()
        nonlocal settings_open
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
        nonlocal points
        if options["relative"].get():
            if points is desktop_points and not game_points and desktop_points:
                try:
                    box = rw.bounds(rw.find())
                    if all(rw.inside(box, p) for p in desktop_points):
                        game_points.extend(
                            [[x - box[0], y - box[1], n, *box[2:]] for x, y, n in desktop_points]
                        )
                        note.config(text="Copied your positions relative to Roblox.")
                    else:
                        note.config(
                            text="Record new positions inside Roblox in Advanced."
                        )
                except RuntimeError:
                    note.config(text="Open Roblox to record new window positions.")
            points = game_points
        else:
            points = desktop_points
        refresh(0)
        save()

    def mode(value):
        leave_studio()
        nonlocal advanced, settings_open
        if settings_open:
            settings_open = False
            prefs.pack_forget()
            body.pack(fill="x", padx=16, before=note)
            foot.pack(fill="x", padx=14, pady=(0, 16))
        if not value:
            hide_targets()
        advanced = value
        for i, w in enumerate(tabs):
            w.config(
                bg="#30392b" if i == value else bg, fg=mint if i == value else muted
            )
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
        button(head, "Studio", open_studio, 9),
    ]
    # A non-interactive preview. Never enable this during playback cleanup.
    preview = tk.Label(
        head, text="AI Supervisor  ·  Coming soon", font=("Segoe UI Semibold", 9),
        fg=muted, bg=field, padx=10, pady=7, takefocus=False
    )
    preview.pack(side="left", padx=4)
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
    hold_row = frame(timing, pady=3)
    hold_toggle = tk.Checkbutton(
        hold_row,
        text="Held",
        variable=hold_enabled,
        bg=panel,
        fg=ink,
        selectcolor=field,
        activebackground=panel,
        activeforeground=mint,
        font=("Segoe UI", 10),
        cursor="hand2",
        highlightthickness=0,
    )
    hold_toggle.pack(side="left")
    hold_group = tk.Frame(hold_row, bg=panel)
    hold_group.pack(side="right")
    hold_entry = entry(hold_group, hold_text)
    hold_menu = tk.OptionMenu(hold_group, hold_unit, *units)
    hold_menu.config(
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
    hold_menu["menu"].configure(
        bg=field, fg=ink, activebackground=mint, activeforeground=bg
    )
    hold_menu.pack(side="left")
    hold_help = tk.Label(
        timing, text="0 holds until Stop", bg=panel, fg=muted, font=("Segoe UI", 9)
    )
    interval_label, ms = number(timing, "Interval", delay)

    def sync_hold():
        state = "normal" if hold_enabled.get() and not running else "disabled"
        hold_entry.configure(state=state)
        hold_menu.configure(state=state)
        interval_label.configure(
            text="After release" if hold_enabled.get() else "Interval"
        )
        if hold_enabled.get():
            hold_help.config(text="0 holds until death or Stop" if keys[0] not in mouse else "0 holds until Stop or a Studio death")
            hold_help.pack(after=hold_row, anchor="e")
        else:
            hold_help.pack_forget()
        if advanced and hold_enabled.get():
            gap_hint.pack(after=interval_label.master, anchor="e")
        else:
            gap_hint.pack_forget()

    gap_hint = tk.Label(
        timing,
        text="0 ms keeps holding through glides",
        bg=panel,
        fg=mint,
        font=("Segoe UI", 9),
    )
    hold_toggle.configure(command=sync_hold)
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

    key_only_check = check(titlebar, "Key only", key_only)
    key_only_check.configure(command=save)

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
        text="Roblox only • Super Power Training Simulator\nExperimental. Other games may be added on request.\nKeep Roblox visible and focused. Detects the aerial death camera.",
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
    marker_color = mint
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

    marker_timer = None
    marker_hwnd = None

    def hide_targets(event=None):
        nonlocal drag, marker_timer, marker_box
        if marker_timer is not None:
            root.after_cancel(marker_timer)
            marker_timer = None
        marker_box = None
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
        nonlocal drag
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
            points[i][:] = [x, y, points[i][2], w, h]
        else:
            points[i][:2] = [x, y]
        position_marker(i)
        lst.item(str(i), values=(f"{i + 1:02}", x, y, points[i][2]))
        draw()
        note.config(
            text=f"Target {i + 1}     X {x}     Y {y}     •     Release to save"
        )

    def finish_drag(e):
        nonlocal drag
        if drag is None:
            return
        move_marker(e)
        e.widget.grab_release()
        drag = None
        note.config(text="Position updated. Right-click a marker to hide all targets.")
        save()

    def follow_targets():
        nonlocal marker_box, marker_timer
        marker_timer = None
        if not markers or not marker_box:
            return
        if drag is None:
            try:
                box = rw.bounds(marker_hwnd)
            except RuntimeError as err:
                hide_targets()
                note.config(text=str(err))
                return
            if box != marker_box:
                marker_box = box
                for j in range(len(markers)):
                    position_marker(j)
                update_rows(box[2:])
                draw()
        marker_timer = root.after(150, follow_targets)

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
        nonlocal marker_box, marker_hwnd
        try:
            marker_hwnd = rw.find() if options["relative"].get() else None
            marker_box = rw.bounds(marker_hwnd) if options["relative"].get() else None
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
            for color, width in [(bg, 6), (marker_color, 2)]:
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
            cv.create_oval(50, 3, 77, 30, fill=marker_color, outline=bg, width=2)
            cv.create_text(
                64, 16, text=str(i + 1), font=("Segoe UI", 10, "bold"), fill=bg
            )
            cv.bind("<ButtonPress-1>", lambda e, j=i: begin_drag(e, j))
            cv.bind("<B1-Motion>", move_marker)
            cv.bind("<ButtonRelease-1>", finish_drag)
            cv.bind("<Button-3>", hide_targets)
            win.protocol("WM_DELETE_WINDOW", lambda: hide_targets(True))
            markers.append(win)
            win.deiconify()
            win.update_idletasks()
            position_marker(i)
        if marker_box:
            update_rows(marker_box[2:])
            draw()
            follow_targets()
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
                text="Keyboard inputs need no position" if keys[0] not in mouse else f"Press {name(keys[3])} at your first position",
                fill=muted,
                font=("Segoe UI", 11),
            )
            return
        size = preview_size()
        projected = [positions.offset(p, size) for p in points]
        xs, ys = zip(*projected)
        scale = min(
            (w - 70) / max(1, max(xs) - min(xs)), (h - 50) / max(1, max(ys) - min(ys))
        )
        coords = [
            (
                w / 2 + (x - (min(xs) + max(xs)) / 2) * scale,
                h / 2 + (y - (min(ys) + max(ys)) / 2) * scale,
            )
            for x, y in projected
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
                x - 13,
                y - 13,
                x + 13,
                y + 13,
                fill=mint if on else "#44484b",
                outline="",
            )
            chart.create_text(
                x,
                y,
                text=str(j + 1),
                fill=bg if on else ink,
                font=("Segoe UI", 10, "bold"),
            )
            for item in chart.find_all()[-2:]:
                chart.tag_bind(
                    item,
                    "<Button-1>",
                    lambda e, i=j: select(i) if not running else None,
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
        "Treeview",
        background=[("selected", "#39432e")],
        foreground=[("selected", mint)],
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

    def preview_size():
        if marker_box:
            return marker_box[2:]
        if session and getattr(session, "box", None):
            return session.box[2:]
        return next((p[3:] for p in reversed(points) if len(p) == 5), None)

    def update_rows(size):
        for j, p in enumerate(points):
            x, y = positions.offset(p, size)
            lst.item(str(j), values=(f"{j + 1:02}", x, y, p[2]))

    def refresh(i):
        visible = bool(markers)
        if visible:
            hide_targets()
        lst.delete(*lst.get_children())
        size = preview_size()
        for j, p in enumerate(points):
            x, y = positions.offset(p, size)
            n = p[2]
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
            if options["relative"].get():
                points.append([*xy, n, *box[2:]])
            else:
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
    movement = frame(travel, pady=(8, 0))
    curve_toggle = check(movement, "Curved glide", curved)
    label(movement, "Shake", 10, muted, side="left", padx=(18, 4))
    slider = tk.Scale(
        movement,
        from_=0,
        to=12,
        variable=shake,
        orient="horizontal",
        length=116,
        bg=panel,
        troughcolor=field,
        fg=ink,
        activebackground=mint,
        highlightthickness=0,
        sliderlength=13,
        width=12,
        showvalue=False,
        bd=0,
        relief="flat",
        cursor="hand2",
    )
    slider.pack(side="left", fill="x", expand=True, padx=5)
    readout = label(movement, "", 10, muted, side="left")

    def update_shake(*args):
        readout.config(text=f"{shake.get()} px" if curved.get() else "Off")
        slider.config(state="normal" if curved.get() and not running else "disabled")

    shake.trace_add("write", update_shake)
    curve_toggle.config(command=update_shake)
    update_shake()
    accuracy = frame(travel, pady=(4, 0))
    allow_drift = check(accuracy, "Allow 6 px drift on clicks", tolerance)
    click_info = label(accuracy, "", 9, muted, side="right")
    controls = [
        key_only_check,
        allow_drift,
        curve_toggle,
        slider,
        hold_toggle,
        hold_entry,
        hold_menu,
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
    go = button(foot, "▶   Start", app.start_current, 14, mint)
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
            "Saved targets move and scale with the Roblox window.",
        ),
        (
            "pause",
            "Pause on focus loss",
            "After playback starts, wait for you to return instead of refocusing.",
        ),
        (
            "close",
            "Wait for Roblox to reopen",
            "Enable Roblox tracking. Playback resumes when you focus the player.",
        ),
    ]:
        rule(settings_card)
        line = frame(settings_card, pady=(9, 1))
        cb = check(line, title, options[key])
        cb.configure(command=update_options)
        label(
            settings_card, help_text, 9, muted, anchor="w", padx=(24, 0), pady=(0, 10)
        )
    studio = Studio(
        root, profile_dir / "studio.json", snapshot, load_preset, name, note
    )
    mode(advanced)

    def deselect():
        nonlocal previous
        hide_targets()
        tip.withdraw()
        if capture is not None:
            stop("Ready")
        save()
        previous = set()
        root.pack_forget()

    def show_profile():
        nonlocal previous
        previous = held(keys[1:]) if not testing else set()
        root.pack(fill="both", expand=True)

    def simulate():
        nonlocal save, held, tap, glide, cursor, due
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

        return sent

    def simulate_waits():
        nonlocal due
        assert testing
        studio.chosen = "start"
        timed = studio.nodes["start"]["next"]
        studio.insert({"kind": "wait", "value": 10000, "either": True})
        gate = studio.chosen
        launch()
        assert not running and "Death detection" in note["text"]
        detect.set(True)
        launch()
        assert running and waiting
        on_respawn(time.monotonic())
        assert studio.active == timed
        stop()
        studio.chosen = gate
        studio.insert({"kind": "preset", "ref": "test", "value": 1}, "death")
        fallback = studio.chosen
        assert studio.nodes[gate]["next"] == timed
        launch()
        due = 0
        tick()
        assert studio.active == timed
        stop()
        launch()
        watch.paused = True
        watch.next_sample = float("inf")
        due = 0
        tick()
        assert studio.active == gate
        on_respawn(time.monotonic())
        assert studio.active == fallback
        stop()
        studio.connect(gate, timed, "death")
        assert (
            studio.nodes[gate]["value"] == 10000 and studio.nodes[gate]["next"] == timed
        )
        studio.connect(gate, fallback, "death")
        studio.save()

    return SimpleNamespace(
        simulate_waits=simulate_waits,
        show=show_profile,
        deselect=deselect,
        save=save,
        stop=stop,
        release=release_input,
        active=lambda: running,
        studio_mode=lambda: in_studio,
        open_studio=open_studio,
        launch=launch,
        pressed=lambda: pressed,
        tick=tick,
        studio=studio,
        keys=keys,
        note=note,
        simulate=simulate,
        locked=lambda: studio.modal or capture is not None,
    )


class Pulse:
    def __init__(self, root, folder):
        self.root = root
        self.editing = False
        self.folder = folder
        self.file = folder / "profiles" / "index.json"
        self.players = {}
        self.current = None
        root.title(f"Pulse   /   v{VERSION}")
        root.configure(bg=bg)
        root.resizable(False, False)
        root.iconbitmap(str(Path(__file__).with_name("pulse.ico")))
        try:
            state = json.loads(self.file.read_text(encoding="utf8"))
        except FileNotFoundError:
            state = {}
        ids = [1] + sorted(
            int(p.name)
            for p in self.file.parent.glob("*")
            if p.is_dir()
            and p.name.isdecimal()
            and int(p.name) > 1
            and str(int(p.name)) == p.name
        )
        self.names = {
            i: state.get("names", {}).get(str(i), "Main" if i == 1 else f"Profile {i}")
            for i in ids
        }
        self.group = {i: tk.BooleanVar(value=i in state.get("group", [])) for i in ids}
        bar = frame(root, panel, padx=12, pady=7)

        def dropdown():
            w = tk.Menubutton(
                bar,
                bg=field,
                fg=ink,
                font=("Segoe UI Semibold", 10),
                activebackground=mint,
                activeforeground=bg,
                bd=0,
                padx=12,
                pady=6,
                cursor="hand2",
            )
            w.pack(side="left", padx=4)
            w.menu = tk.Menu(
                w,
                tearoff=False,
                bg=field,
                fg=ink,
                activebackground=mint,
                activeforeground=bg,
                font=("Segoe UI", 10),
            )
            w.config(menu=w.menu)
            return w

        self.pick = dropdown()
        button(bar, "+ New", lambda: self.edit_name(True), 8)
        self.together = dropdown()
        self.run_group = button(bar, "Run selected", self.start_group, 14, mint)
        self.status = label(bar, "", 10, mint, side="right", padx=8)
        self.halt = button(bar, "Stop all", self.stop_all, 10)
        self.halt.pack_configure(side="right")
        self.last = None
        self.select(state.get("current") if state.get("current") in ids else 1)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self.error
        self.poll()

    def persist(self):
        self.file.parent.mkdir(exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "names": self.names,
                    "current": self.current,
                    "group": [i for i, v in self.group.items() if v.get()],
                },
                indent=2,
            ),
            encoding="utf8",
        )
        tmp.replace(self.file)

    def player(self, i):
        if i not in self.players:
            folder = self.folder if i == 1 else self.file.parent / str(i)
            folder.mkdir(parents=True, exist_ok=True)
            p = self.players[i] = build_profile(self, i, folder)
            if not testing:
                self.root.after(1, p.tick)
        return self.players[i]

    def select(self, i):
        old = self.players.get(self.current)
        studio = old.studio_mode() if old else "--studio" in sys.argv
        if old:
            old.deselect()
        p = self.player(i)
        self.current = i
        p.show()
        if studio and not p.active():
            p.open_studio()
        self.refresh()
        self.persist()

    def edit_name(self, new):
        self.editing = True
        try:
            value = simpledialog.askstring(
                "New profile" if new else "Rename profile",
                "Profile name",
                initialvalue="" if new else self.names[self.current],
                parent=self.root,
            )
        finally:
            self.editing = False
        if not value or not value.strip():
            return
        i = max(self.names) + 1 if new else self.current
        value = value.strip()
        if len(value) > 20 or any(
            k != i and n.casefold() == value.casefold() for k, n in self.names.items()
        ):
            messagebox.showinfo(
                "Pulse", "Choose a unique name up to 20 characters.", parent=self.root
            )
            return
        self.names[i] = value
        if new:
            self.group[i] = tk.BooleanVar(value=False)
            self.select(i)
        else:
            self.persist()
            self.refresh()

    def busy(self, i, key):
        return any(j != i and p.pressed() == key for j, p in self.players.items())

    def poll(self):
        active = tuple(i for i, p in self.players.items() if p.active())
        if active != self.last:
            self.refresh()
        self.root.after(150, self.poll)

    def refresh(self):
        if self.current is None:
            return
        p = self.players[self.current]
        self.last = tuple(i for i, v in self.players.items() if v.active())
        self.halt.config(state="normal" if self.last else "disabled")
        self.status.config(
            text=f"{len(self.last)} running  ·  {name(p.keys[2])} stops all"
            if self.last
            else ""
        )
        self.pick.config(text=self.names[self.current] + "   ▾")
        menu = self.pick.menu
        menu.delete(0, "end")
        for i, n in self.names.items():
            menu.add_command(
                label=("●  " if i in self.last else "    ")
                + n
                + ("   ✓" if i == self.current else ""),
                command=lambda i=i: self.select(i),
            )
        menu.add_separator()
        menu.add_command(label="Rename profile…", command=lambda: self.edit_name(False))
        if not p.studio_mode():
            self.together.pack_forget()
            self.run_group.pack_forget()
            return
        self.together.pack(side="left", padx=4)
        self.run_group.pack(side="left", padx=4)
        self.update_selection(save=False)
        menu = self.together.menu
        menu.delete(0, "end")
        self.together.config(text="Run together   ▾")
        for i, n in self.names.items():
            menu.add_checkbutton(
                label=n,
                variable=self.group[i],
                command=self.update_selection,
                selectcolor=bg,
            )

    def update_selection(self, save=True):
        count = sum(v.get() for v in self.group.values())
        self.run_group.config(
            text=f"Run selected ({count})", state="normal" if count else "disabled"
        )
        if save:
            self.persist()

    def start_current(self):
        p = self.players[self.current]
        if not p.active() and not p.locked():
            p.launch()
        self.refresh()

    def start_group(self):
        current = self.players[self.current]
        ids = [i for i, v in self.group.items() if v.get()]
        if not ids:
            current.note.config(text="Choose profiles in Run together first.")
            return
        started = []
        for i in ids:
            p = self.player(i)
            if p.active() and p.studio_mode():
                continue
            if p.active() or p.locked():
                reason = "Finish editing or stop playback first."
            else:
                p.open_studio()
                p.launch()
                if p.active():
                    started.append(p)
                    continue
                reason = p.note["text"]
            for other in started:
                other.stop()
            current.note.config(text=f"{self.names[i]} — {reason}")
            break
        self.refresh()

    def stop_all(self):
        for p in self.players.values():
            if p.active() or p.pressed() is not None:
                p.stop()
        self.refresh()

    def error(self, kind, exc, tb):
        import traceback

        traceback.print_exception(kind, exc, tb)
        self.stop_all()
        self.players[self.current].note.config(text=f"Playback stopped. {exc}")

    def close(self):
        self.stop_all()
        for p in self.players.values():
            if not p.release():
                return
            p.save()
        self.persist()
        self.root.destroy()


def test(root):
    import tempfile

    assert in_range((106, 100), (100, 100), 6)
    assert not in_range((105, 105), (100, 100), 6)
    assert not in_range((101, 100), (100, 100), 0)
    assert not in_range(None, (100, 100), 6)
    rng = random.Random(72)
    routes = set()
    for _ in range(60):
        route = glide_path(
            (-500, 100), (500, 100), (-600, 0, 1200, 201), 1, True, 4, rng
        )
        assert route(0) == (-500, 100) and route(1) == (500, 100)
        assert abs(route(0.5)[1] - 100) > 40
        routes.add(route(0.5))
        assert all(0 <= route(i / 100)[1] <= 200 for i in range(101))
    assert len(routes) > 10
    assert glide_path((0, 0), (100, 0), (0, 0, 101, 101), 1, False, 4)(0.5) == (50, 0)
    moves = []
    bounds = (-1920, 0, 3840, 1080)
    api = SimpleNamespace(
        SendInput=lambda *args: 1, SetCursorPos=lambda x, y: moves.append((x, y)) or 1
    )
    assert not move_step(api, -50, 60, bounds) and not moves
    api.SendInput = lambda *args: 0
    direct = move_step(api, -48, 62, bounds)
    api.SendInput = None
    assert direct and move_step(api, -46, 64, bounds, direct)
    assert moves == [(-48, 62), (-46, 64)]
    api.SetCursorPos = lambda x, y: 0
    try:
        move_step(api, 10, 20, bounds, True)
    except RuntimeError as err:
        assert "Pointer unavailable" in str(err)
    else:
        raise AssertionError("Failed movement accepted")

    with tempfile.TemporaryDirectory() as tmp:
        app = Pulse(root, Path(tmp))
        a = app.players[1]
        assert not {"astra", "ai_panel", "supervisor", "monitoring"}.intersection(sys.modules)
        first = a.simulate()
        first.clear()
        app.names[2] = "Second"
        app.group[2] = tk.BooleanVar(value=True)
        app.group[1].set(True)
        app.select(2)
        b = app.players[2]
        second = b.simulate()
        second.clear()
        b.open_studio()
        for p in (a, b):
            p.studio.library["test"] = {"name": "Test", "data": p.studio.snapshot()}
            p.studio.insert({"kind": "preset", "ref": "test", "value": 1})
        b.studio.library["test"]["data"].update(key=82, points=[[37, 41, 1]])
        app.start_group()
        assert a.active() and b.active(), b.note["text"]
        app.select(1)
        assert a.active() and b.active()
        time.sleep(0.42)
        a.tick()
        b.tick()
        assert first == [(-50, 10), 1] and second == [(37, 41), 82], (first, second)
        assert a.active() and not b.active()
        app.start_group()
        assert a.active() and b.active()
        app.stop_all()
        assert not a.active() and not b.active()
        b.studio.nodes["start"]["next"] = None
        app.start_group()
        assert not a.active() and not b.active()
        old_session, old_window = rw.Session, respawn.game_window
        try:
            rw.Session = lambda *_: SimpleNamespace(window=123, poll=lambda: None)
            respawn.game_window = lambda: 123
            a.simulate_waits()
            restored = build_profile(app, 3, Path(tmp))
            assert not restored.studio.error
            restored.open_studio()
            assert either_wait(restored.studio.nodes[restored.studio.chosen])
        finally:
            rw.Session, respawn.game_window = old_session, old_window
        app.close()
        print("Profiles, loops, timeout and death routes passed")


if __name__ == "__main__":
    u.FindWindowW.restype = c.c_void_p
    u.ShowWindow.argtypes = [c.c_void_p, c.c_int]
    u.SetForegroundWindow.argtypes = [c.c_void_p]
    claim = Claim("app")
    if not testing and not claim.take():
        hwnd = u.FindWindowW(None, f"Pulse   /   v{VERSION}")
        if hwnd:
            u.ShowWindow(hwnd, 9)
            u.SetForegroundWindow(hwnd)
        raise SystemExit
    window = tk.Tk()
    if testing:
        window.withdraw()
        test(window)
    else:
        app = Pulse(window, base)
        try:
            window.mainloop()
        finally:
            for p in app.players.values():
                p.release()
