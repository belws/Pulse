import ctypes as c
import json
import math
import sys
import time
import tkinter as tk
from ctypes.wintypes import POINT
from pathlib import Path

VERSION = "0.3.0-alpha"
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
        advanced = bool(saved.get("advanced"))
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
                    "points": points,
                    "advanced": advanced,
                    "slide": slide.get(),
                    "wait": wait.get(),
                }
            )
        )
    except OSError:
        note.config(text="Couldn't save settings.")


def status(s):
    badge.config(text="●  " + s, fg=mint if running else muted)
    counter.config(text=f"{count:,} presses")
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
    global running, capture, motion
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
    status(reason)


def start():
    global running, count, due, period, total, index, remaining
    global duration, settle, progress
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
    if advanced:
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
    hide_targets()
    save()
    root.focus_set()
    running = True
    count = 0
    progress = f"Position 1   •   0 / {points[0][2]} sent" if advanced else ""
    due = time.monotonic() + 0.4
    for w in [ms, times, go, *controls, *binds]:
        w.config(state="disabled")
    note.config(text=f"Press {name(keys[2])} to stop from any window.")
    status("Running")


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
    global previous, due, count, index, remaining, motion, progress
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
    elif drag is not None:
        pass
    elif advanced and not running and keys[3] in fresh:
        record()
    elif keys[1] in fresh:
        start()
    elif running and time.monotonic() >= due:
        try:
            if advanced:
                if motion is None:
                    if remaining == points[index][2]:
                        progress = f"Position {index + 1}   •   0 / {remaining} sent"
                        select(index)
                    motion = glide(*points[index][:2])
                if next(motion, True) is not True:
                    root.after(7, tick)
                    return
                motion = None
                due = time.monotonic()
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


def mode(value):
    global advanced
    if not value:
        hide_targets()
    advanced = value
    for i, w in enumerate(tabs):
        w.config(bg=field if i == value else bg, fg=ink if i == value else muted)
    repeat_label.config(text="Loops" if value else "Repeats")
    if value:
        area.pack(side="left", fill="both", expand=True, padx=(2, 0))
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
    label(g, unit, 9, muted, side="left").config(width=3)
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
section(timing, "TIMING")
_, ms = number(timing, "Interval", delay)
repeat_label, times = number(timing, "Loops", limit, "×")
label(timing, "Set to 0 for continuous playback", 9, muted, anchor="w", pady=(0, 6))
motionbox = tk.Frame(timing, bg=panel)
_, slide = number(motionbox, "Glide", slide_ms)
_, wait = number(motionbox, "After arrival", wait_ms)
area = tk.Frame(body, bg=panel)
inner = frame(area, padx=16, pady=12)
titlebar = frame(inner)
label(titlebar, "Positions", 13, ink, True, side="left")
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
    x, y, _ = points[i]
    win = markers[i]
    handle = u.GetAncestor(win.winfo_id(), 2)
    u.SetWindowPos(handle, -1, x - 40, y - 40, 81, 81, 0x10)


def begin_drag(e, i):
    global drag
    if running or capture is not None:
        return
    select(i)
    drag = (i, e.x_root - points[i][0], e.y_root - points[i][1])
    e.widget.grab_set()


def move_marker(e):
    if drag is None:
        return
    i, dx, dy = drag
    left, top, w, h = [u.GetSystemMetrics(k) for k in range(76, 80)]
    x = max(left, min(left + w - 1, e.x_root - dx))
    y = max(top, min(top + h - 1, e.y_root - dy))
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
summary = label(titlebar, "", 9, muted, side="right")
chart = tk.Canvas(inner, width=410, height=128, bg=bg, highlightthickness=0)
chart.pack(fill="x", pady=(9, 10))


def draw(event=None):
    chart.delete("all")
    w = max(410, chart.winfo_width())
    h = 128
    summary.config(text=f"{sum(p[2] for p in points)} presses / loop")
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
controls = [
    show,
    *tabs,
    slide,
    wait,
    amount,
    button(row, "Apply", lambda: edit("update"), 9),
    button(row, "↑", lambda: edit(-1), 4),
    button(row, "↓", lambda: edit(1), 4),
    button(row, "Remove", lambda: edit("remove"), 10),
]
amount.bind("<Return>", lambda e: edit("update") if not running else None)
note = label(root, "", 10, muted, pady=11, padx=16)
foot = frame(root, bg, padx=14, pady=(0, 16))
go = button(foot, "▶   Start", start, 14, mint)
halt = button(foot, "■   Stop", stop, 12)
counter = label(foot, "", 11, ink, True, side="right", padx=6)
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
