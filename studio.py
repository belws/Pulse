"""Local preset library, editable sequence and its canvas."""

import json
import math
import tkinter as tk
from tkinter import messagebox, simpledialog
from uuid import uuid4

BG, PANEL, FIELD, TEXT, DIM, GREEN, BLUE = (
    "#17181a",
    "#202124",
    "#303236",
    "#f5f5f1",
    "#b2b4ba",
    "#caf36c",
    "#93cbff",
)


def first():
    return {"start": {"kind": "start", "x": 36, "y": 56, "next": None}}


DEATH = "#ff927e"


HP = {"low_hp": ("On low HP (≤20%)", "#ffc35e"), "full_hp": ("On full HP", BLUE)}


def can_branch(node):
    return node["kind"] == "preset" or (node["kind"] == "wait" and node["value"] > 0)


def either_wait(node):
    return node["kind"] == "wait" and bool(node.get("either") or node.get("death"))


def path_order(nodes):
    """List reachable nodes. A respawn edge may return to an earlier step."""
    pending = ["start"]
    order = []
    while pending:
        k = pending.pop()
        if k in order:
            continue
        if k not in nodes:
            raise ValueError("A connection is missing.")
        order.append(k)
        node = nodes[k]
        for edge in HP:
            if node.get(edge):
                pending.append(node[edge])
        if node.get("death"):
            pending.append(node["death"])
        if node["next"]:
            pending.append(node["next"])
        chain = set()
        while k:
            if k in chain:
                raise ValueError("Use Path loops for normal cycles.")
            chain.add(k)
            k = nodes[k]["next"]
    if not any(nodes[i]["kind"] == "preset" for i in order):
        raise ValueError("Add a preset to the path first.")
    return order[1:]


class Studio(tk.Frame):
    def __init__(self, parent, file, snapshot, load_preset, key_name, note):
        super().__init__(parent, bg=BG)
        self.file, self.snapshot, self.load_preset, self.key_name, self.note = (
            file,
            snapshot,
            load_preset,
            key_name,
            note,
        )
        self.locked = self.modal = False
        self.library = {}
        self.nodes = first()
        self.repeat = 1
        self.error = ""
        if file.exists():
            try:
                saved = json.loads(file.read_text(encoding="utf-8"))
                lib, nodes = saved["library"], saved["nodes"]
                if not isinstance(lib, dict) or nodes["start"]["kind"] != "start":
                    raise ValueError
                for item in lib.values():
                    if not isinstance(item["name"], str) or not item["data"]:
                        raise ValueError
                for n in nodes.values():
                    if n["kind"] not in ("start", "wait", "preset") or not all(
                        isinstance(n[f], int) for f in ("x", "y")
                    ):
                        raise ValueError
                    if n["next"] and n["next"] not in nodes:
                        raise ValueError
                    if n["kind"] == "preset" and n["ref"] not in lib:
                        raise ValueError
                    for edge in HP:
                        if n.get(edge) and (n[edge] not in nodes or n[edge] == "start" or n["kind"] == "start"):
                            raise ValueError
                    if n.get("death") and (
                        n["death"] == "start"
                        or n["death"] not in nodes
                        or not can_branch(n)
                    ):
                        raise ValueError
                    if n["kind"] == "preset" and n["value"] == 0 and n["next"]:
                        raise ValueError
                    if n["kind"] != "start" and not (0 <= n["value"] <= 86400000):
                        raise ValueError
                self.repeat = max(0, int(saved["loops"]))
                self.library, self.nodes = lib, nodes
            except (OSError, ValueError, TypeError, KeyError):
                self.error = (
                    "Cannot read studio.json. Back it up and fix it before editing."
                )
        self.chosen = "start"
        self.active = None
        self.drag = None
        self.scale = 1
        self.offset = [0, 0]
        self.buttons = []
        left = tk.Frame(self, bg=PANEL, width=218, height=475)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)

        def row(parent):
            a = tk.Frame(parent, bg=PANEL)
            a.pack(fill="x", padx=10, pady=4)
            return a

        def button(parent, title, fn, color=FIELD):
            b = tk.Button(
                parent,
                text=title,
                bg=color,
                fg=TEXT if color == FIELD else BG,
                activebackground=GREEN,
                activeforeground=BG,
                disabledforeground="#878b92",
                command=lambda: self.action(fn),
                cursor="hand2",
                font=("Segoe UI Semibold", 10),
                bd=0,
                pady=6,
                padx=6,
            )
            b.pack(side="left", fill="x", expand=True, padx=2)
            self.buttons.append(b)
            return b

        def label(parent, text, font=10):
            w = tk.Label(
                parent,
                text=text,
                font=("Segoe UI Semibold", font),
                fg=TEXT,
                bg=PANEL,
                anchor="w",
            )
            w.pack(fill="x", padx=13, pady=(12, 5))
            return w

        label(left, "Presets", 14)
        button(row(left), "+  Save current setup", self.create, GREEN)
        self.list = tk.Listbox(
            left,
            bg=BG,
            fg=TEXT,
            selectbackground="#38452c",
            selectforeground=GREEN,
            font=("Segoe UI", 11),
            exportselection=False,
            activestyle="none",
            bd=0,
            highlightthickness=0,
            height=7,
        )
        self.list.pack(fill="both", expand=True, padx=12, pady=6)
        self.list.bind("<<ListboxSelect>>", lambda e: self.describe())
        self.list.bind("<Double-1>", lambda e: self.action(self.add_preset))
        self.info = tk.Label(
            left,
            bg=PANEL,
            fg=DIM,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
            height=3,
            wraplength=192,
        )
        self.info.pack(fill="x", padx=12)
        button(row(left), "Add to path  →", self.add_preset)
        a = row(left)
        button(a, "Load", self.load)
        button(a, "Update", self.update_preset)
        a = row(left)
        button(a, "Rename", self.rename)
        button(a, "Copy", self.copy)
        button(a, "Delete", self.delete)
        tk.Frame(left, height=7, bg=PANEL).pack()
        right = tk.Frame(self, bg=PANEL)
        right.pack(side="left", fill="both", expand=True)
        a = row(right)
        button(a, "+ Wait", self.add_wait)
        button(
            a,
            "+ Wait for death",
            lambda: self.insert({"kind": "wait", "value": 0}),
            DEATH,
        )
        button(a, "+ Wait or death", self.add_either)
        self.loop_btn = button(a, "Path loops", self.loops)
        button(a, "Fit", self.fit)
        button(a, "Clear path", self.clear)
        self.canvas = tk.Canvas(
            right, width=626, height=346, bg="#141517", highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True, padx=10, pady=5)
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<MouseWheel>", self.zoom)
        self.canvas.bind("<Double-1>", self.double)
        self.canvas.bind("<Button-3>", self.disconnect)
        a = row(right)
        self.caption = tk.Label(
            a, bg=PANEL, fg=TEXT, font=("Segoe UI Semibold", 10), anchor="w", width=12
        )
        self.caption.pack(side="left", padx=4)
        self.death_button = button(a, "On death ▾", self.death_menu)
        self.death_button.config(fg=DEATH)
        self.hp_button = button(a, "HP ▾", self.hp_menu)
        self.hp_button.config(fg=BLUE)
        button(a, "Edit", self.edit)
        button(a, "Unlink", self.unlink)
        button(a, "Remove", self.remove)
        tk.Label(
            right,
            text="Green = finished    ·    Coral = death    ·    Gold = HP ≤20%    ·    Blue = full HP",
            bg=PANEL,
            fg=DIM,
            font=("Segoe UI", 9),
        ).pack(pady=(4, 10))
        self.refresh()

    def say(self, msg):
        self.note.config(text=msg)

    def action(self, fn):
        if self.locked or self.modal:
            return
        if self.error:
            self.say(self.error)
            return
        self.modal = True
        try:
            fn()
        except (ValueError, KeyError, OverflowError) as err:
            self.say(str(err))
        finally:
            self.modal = False

    def save(self):
        if self.error:
            return
        try:
            temp = self.file.with_suffix(".json.tmp")
            temp.write_text(
                json.dumps(
                    {
                        "library": self.library,
                        "nodes": self.nodes,
                        "loops": self.repeat,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            temp.replace(self.file)
        except OSError:
            self.say("Couldn't save Studio. Check folder permissions.")

    def selected(self):
        sel = self.list.curselection()
        if not sel:
            raise ValueError("Save or select a preset first.")
        return list(self.library)[sel[0]]

    def refresh(self, key=None):
        self.list.delete(0, "end")
        for item in self.library.values():
            self.list.insert("end", "  " + item["name"])
        if self.library:
            i = list(self.library).index(key) if key in self.library else 0
            self.list.selection_set(i)
            self.list.see(i)
        self.describe()
        self.draw()

    def describe(self):
        if not self.list.curselection():
            text = "Save a Simple or Advanced setup to use it here."
        else:
            d = self.library[self.selected()]["data"]
            text = (
                self.summary(d)
                + "\n"
                + (
                    "Roblox coordinates"
                    if d["relative"]
                    else "Desktop coordinates"
                    if d["points"]
                    else "Simple mode"
                )
            )
            if not d["limit"]:
                text += " · 1 pass"
        self.info.config(text=text)

    def summary(self, d):
        if d.get("hold") == 0:
            return f"{self.key_name(d['key'])}  ·  Hold until death"
        if d.get("hold") and d.get("points") and d.get("ms") == 0:
            return f"{self.key_name(d['key'])}  ·  Glide hold {d['hold']:g} s"
        if d.get("hold"):
            return f"{self.key_name(d['key'])}  ·  Hold {d['hold']:g} s"
        return (
            f"{self.key_name(d['key'])}  ·  {len(d['points'])} {'spot' if len(d['points']) == 1 else 'spots'}  ·  {d['ms']:g} ms"
            if d["points"]
            else f"{self.key_name(d['key'])}  ·  {d['ms']:g} ms"
        )

    def ask_name(self, initial="", exclude=None):
        value = simpledialog.askstring(
            "Preset", "Preset name", initialvalue=initial, parent=self
        )
        if value is None:
            return
        value = value.strip()
        if not 1 <= len(value) <= 28:
            raise ValueError("Use 1–28 characters for the preset name.")
        if any(
            v["name"].casefold() == value.casefold()
            for k, v in self.library.items()
            if k != exclude
        ):
            raise ValueError("Choose a different name.")
        return value

    def create(self, data=None, title=""):
        data = data or self.snapshot()
        title = self.ask_name(title)
        if title:
            k = uuid4().hex
            self.library[k] = {"name": title, "data": data}
            self.refresh(k)
            self.save()
            self.say("Saved " + title + ". Add it to the path or double-click it.")

    def rename(self):
        k = self.selected()
        title = self.ask_name(self.library[k]["name"], k)
        if title:
            self.library[k]["name"] = title
            self.refresh(k)
            self.save()

    def copy(self):
        p = self.library[self.selected()]
        self.create(p["data"], p["name"][:22] + " copy")

    def delete(self):
        k = self.selected()
        if any(n.get("ref") == k for n in self.nodes.values()):
            raise ValueError("Remove this preset’s nodes before deleting it.")
        if messagebox.askyesno(
            "Delete preset", "Delete " + self.library[k]["name"] + "?", parent=self
        ):
            del self.library[k]
            self.refresh()
            self.save()

    def update_preset(self):
        k = self.selected()
        d = self.snapshot()
        if messagebox.askyesno(
            "Update preset",
            "Replace "
            + self.library[k]["name"]
            + " with the current setup everywhere in the path?",
            parent=self,
        ):
            self.library[k]["data"] = d
            self.refresh(k)
            self.save()

    def load(self):
        item = self.library[self.selected()]
        if messagebox.askyesno(
            "Load preset",
            "Replace the current input, timing and active position list with "
            + item["name"]
            + "?",
            parent=self,
        ):
            self.load_preset(item["data"])

    def loops(self):
        n = simpledialog.askinteger(
            "Path loops",
            "Full passes through the path (0 runs until stopped)",
            initialvalue=self.repeat,
            minvalue=0,
            maxvalue=999999,
            parent=self,
        )
        if n is not None:
            self.repeat = n
            self.draw()
            self.save()

    def add_preset(self):
        k = self.selected()
        self.insert(
            {
                "kind": "preset",
                "ref": k,
                "value": max(1, self.library[k]["data"]["limit"]),
            }
        )

    def add_wait(self):
        n = self.wait_value(1000)
        if n is not None:
            self.insert({"kind": "wait", "value": n})

    def add_either(self):
        value = self.wait_value(10000, True)
        if value is not None:
            self.insert({"kind": "wait", "value": value, "either": True})
            self.say(
                "Green runs on either outcome. Connect coral for a separate death route."
            )

    def share_exit(self):
        node = self.nodes[self.chosen]
        if not node["value"]:
            value = self.wait_value(10000, True)
            if value is None:
                return
            node["value"] = value
        node["either"] = True
        node["death"] = None
        self.save()
        self.draw()
        self.say("The timer and death now lead to the same next step.")

    def wait_value(self, value, either=False):
        n = simpledialog.askfloat(
            "Wait or death" if either else "Wait",
            "Seconds before timeout (death can end the wait early)"
            if either
            else "Seconds to wait (0 waits for a Roblox death)",
            initialvalue=value / 1000,
            minvalue=0.001 if either else 0,
            maxvalue=86400,
            parent=self,
        )
        return None if n is None else (max(1, round(n * 1000)) if n else 0)

    def hp_menu(self):
        self.modal = False
        menu = tk.Menu(self, tearoff=False, bg=FIELD, fg=TEXT)
        node = self.nodes[self.chosen]
        for edge, (title, color) in HP.items():
            sub = tk.Menu(menu, tearoff=False, bg=FIELD, fg=TEXT)
            sub.add_command(label="Disconnect" if node.get(edge) else "Off",
                            command=lambda e=edge: self.action(lambda: self.unlink(e)))
            for i, (k, n) in enumerate(self.nodes.items()):
                if k in ("start", self.chosen):
                    continue
                label = (self.library[n["ref"]]["name"] if n["kind"] == "preset"
                         else f"Wait {n['value']/1000:g} s" if n["value"] else "Wait for death")
                sub.add_command(label=("✓ " if node.get(edge) == k else "") + f"{i}. {label}",
                                command=lambda e=edge, dest=k: self.action(
                                    lambda: self.connect(self.chosen, dest, e)))
            presets = tk.Menu(sub, tearoff=False, bg=FIELD, fg=TEXT)
            for ref, item in self.library.items():
                presets.add_command(label=item["name"], command=lambda r=ref, e=edge:
                    self.action(lambda: self.insert({"kind":"preset", "ref":r, "value":1}, e)))
            sub.add_cascade(label="Insert preset", menu=presets)
            menu.add_cascade(label=title, menu=sub, foreground=color)
        menu.tk_popup(self.hp_button.winfo_rootx(), self.hp_button.winfo_rooty()+30)

    def death_menu(self):
        self.modal = False
        node = self.nodes[self.chosen]
        if node["kind"] == "wait" and not node["value"]:
            return self.action(self.share_exit)
        menu = tk.Menu(
            self,
            tearoff=False,
            bg=FIELD,
            fg=TEXT,
            activebackground=GREEN,
            activeforeground=BG,
        )
        if node["kind"] == "wait":
            menu.add_command(
                label="Continue to next step on death",
                command=lambda: self.action(self.share_exit),
            )
        else:
            menu.add_command(
                label="Set passes…" if not node["value"] else "Repeat until death",
                command=lambda: self.action(
                    self.edit if not node["value"] else self.until_death
                ),
            )
        menu.add_separator()
        menu.add_command(
            label="Stop on death",
            command=lambda: self.action(lambda: self.unlink("death")),
        )
        for k, n in self.nodes.items():
            if k == "start":
                continue
            label = (
                self.library[n["ref"]]["name"]
                if n["kind"] == "preset"
                else "Wait for death"
                if not n["value"]
                else f"Wait {n['value'] / 1000:g} s"
            )
            menu.add_command(
                label=("✓ " if node.get("death") == k else "")
                + (
                    (
                        "Restart timer"
                        if node["kind"] == "wait"
                        else "Restart this preset"
                    )
                    if k == self.chosen
                    else "Go to " + label
                ),
                command=lambda k=k: self.action(
                    lambda: self.connect(self.chosen, k, "death")
                ),
            )
        menu.add_separator()
        menu.add_command(
            label="Insert wait on death…", command=lambda: self.action(self.death_wait)
        )
        sub = tk.Menu(menu, tearoff=False, bg=FIELD, fg=TEXT)
        for ref, item in self.library.items():
            sub.add_command(
                label=item["name"],
                command=lambda ref=ref: self.action(
                    lambda: self.insert(
                        {"kind": "preset", "ref": ref, "value": 1}, "death"
                    )
                ),
            )
        menu.add_cascade(label="Insert preset on death", menu=sub)
        menu.tk_popup(
            self.death_button.winfo_rootx(), self.death_button.winfo_rooty() + 30
        )

    def death_wait(self):
        value = self.wait_value(1000)
        if value is not None:
            self.insert({"kind": "wait", "value": value}, "death")

    def until_death(self):
        node = self.nodes[self.chosen]
        if node["next"] and node.get("death") and node["next"] != node["death"]:
            raise ValueError("Unlink the normal exit before switching to Until death.")
        if node["next"]:
            node["death"] = node["next"]
        node["next"] = None
        node["value"] = 0
        self.draw()
        self.save()
        self.say(
            "Repeating until respawn. The coral wire runs next, or playback stops."
        )

    def insert(self, node, edge=None):
        prev = self.nodes[self.chosen]
        k = uuid4().hex
        x, y = prev["x"] + 198, prev["y"]
        if x > 470:
            x, y = 36, max(n["y"] for n in self.nodes.values()) + 134
        while any(
            abs(p["x"] - x) < 170 and abs(p["y"] - y) < 93 for p in self.nodes.values()
        ):
            y += 134
        edge = edge or (
            "death" if prev["kind"] == "preset" and prev["value"] == 0 else "next"
        )
        node.update(x=x, y=y, next=prev.get(edge))
        self.nodes[k] = node
        prev[edge] = k
        if edge == "death":
            prev.pop("either", None)
        self.chosen = k
        self.fit()
        self.save()
        self.say("Inserted after the selected node. Double-click to edit.")

    def clear(self):
        if messagebox.askyesno(
            "Clear path", "Clear all nodes? Your saved presets will stay.", parent=self
        ):
            self.nodes = first()
            self.chosen = "start"
            self.fit()
            self.save()

    def remove(self):
        if self.chosen == "start":
            raise ValueError("Start is the beginning of every path.")
        n = self.nodes.pop(self.chosen)
        for p in self.nodes.values():
            for edge in HP:
                if p.get(edge) == self.chosen:
                    p.pop(edge)
            if p.get("death") == self.chosen:
                p["death"] = None
            if p["next"] == self.chosen:
                p["next"] = n["next"]
        self.chosen = "start"
        self.draw()
        self.save()

    def edit(self):
        n = self.nodes[self.chosen]
        if n["kind"] == "start":
            return self.loops()
        value = (
            self.wait_value(n["value"], either_wait(n))
            if n["kind"] == "wait"
            else simpledialog.askinteger(
                "Preset node",
                "Passes at this node (0 repeats until death)",
                initialvalue=n["value"],
                minvalue=0,
                maxvalue=999999,
                parent=self,
            )
        )
        if value == 0 and n["kind"] == "preset":
            return self.until_death()
        if value is not None:
            n["value"] = value
            self.draw()
            self.save()

    def unlink(self, edge=None):
        n = self.nodes[self.chosen]
        edge = edge or ("next" if n["next"] else "death")
        if edge == "death":
            n.pop("either", None)
        n[edge] = None
        self.draw()
        self.save()

    def connect(self, a, b, edge="next"):
        if (a == b and edge != "death") or b == "start":
            return
        n = self.nodes[a]
        if edge in HP:
            if a == "start" or b not in self.nodes:
                return
            n[edge] = b
            self.draw()
            self.save()
            self.say(HP[edge][0] + " connected. The normal route is unchanged.")
            return
        if edge == "death" or (n["kind"] == "preset" and not n["value"]):
            if not can_branch(n):
                return
            n.pop("either", None)
            if n["kind"] == "preset" and n["next"] == b:
                n["next"] = None
                n["value"] = 0
            n["death"] = b
            self.save()
            self.draw()
            self.say(
                "Timer follows green. Death follows coral."
                if n["kind"] == "wait"
                else "Respawn linked. Edit sets passes. Zero repeats until death."
            )
            return
        cur = b
        seen = set()
        while cur:
            if cur == a or cur in seen:
                self.say("Use Path loops to repeat the sequence.")
                return
            seen.add(cur)
            cur = self.nodes[cur]["next"]
        self.nodes[a]["next"] = b
        self.chosen = b
        self.save()

    def coords(self, n):
        return n["x"] * self.scale + self.offset[0], n["y"] * self.scale + self.offset[
            1
        ]

    def hit(self, e):
        for k, n in reversed(list(self.nodes.items())):
            x, y = self.coords(n)
            a, b = (e.x - x) / self.scale, (e.y - y) / self.scale
            if can_branch(n) and math.hypot(a - 156, b - 84) < 14:
                return k, "death"
            if math.hypot(a - 156, b - 42) < 14 and (
                n["kind"] != "preset" or n["value"]
            ):
                return k, "wire"
            if -12 <= a <= 165 and 0 <= b <= 84:
                return k, "node"
        return None, "pan"

    def press(self, e):
        if self.locked or self.error:
            return
        k, t = self.hit(e)
        if k:
            self.chosen = k
        self.drag = (k, t, e.x, e.y)
        self.draw()

    def move(self, e):
        if not self.drag or self.locked:
            return
        k, t, x, y = self.drag
        if t == "pan":
            self.offset = [self.offset[0] + e.x - x, self.offset[1] + e.y - y]
        elif t == "node":
            n = self.nodes[k]
            n["x"] += round((e.x - x) / self.scale)
            n["y"] += round((e.y - y) / self.scale)
        self.drag = (k, t, e.x, e.y)
        self.draw()
        if t in ("wire", "death"):
            a, b = self.coords(self.nodes[k])
            self.canvas.create_line(
                a + 156 * self.scale,
                b + (84 if t == "death" else 42) * self.scale,
                e.x,
                e.y,
                fill=DEATH if t == "death" else GREEN,
                width=2,
                dash=(5, 3),
            )

    def release(self, e):
        if not self.drag or self.locked:
            return
        k, t, *_ = self.drag
        self.drag = None
        b, _ = self.hit(e)
        if t in ("wire", "death") and b:
            self.connect(k, b, "death" if t == "death" else "next")
        if t == "node":
            self.save()
        self.draw()

    def double(self, e):
        k, t = self.hit(e)
        if k and t == "node" and not self.locked:
            self.chosen = k
            self.drag = None
            self.action(self.edit)

    def disconnect(self, e):
        k, port = self.hit(e)
        if k and not self.locked:
            self.chosen = k
            self.action(lambda: self.unlink("death" if port == "death" else None))

    def zoom(self, e):
        old = self.scale
        self.scale = max(0.35, min(1.7, old * (1.12 if e.delta > 0 else 1 / 1.12)))
        self.offset = [
            pos - (pos - offset) * self.scale / old
            for pos, offset in zip((e.x, e.y), self.offset)
        ]
        self.draw()

    def fit(self):
        xs = [n["x"] for n in self.nodes.values()]
        ys = [n["y"] for n in self.nodes.values()]
        w, h = max(620, self.canvas.winfo_width()), max(340, self.canvas.winfo_height())
        self.scale = min(
            1, (w - 54) / (max(xs) - min(xs) + 156), (h - 54) / (max(ys) - min(ys) + 84)
        )
        self.offset = [
            round((w - (max(xs) + min(xs) + 156) * self.scale) / 2),
            round((h - (max(ys) + min(ys) + 84) * self.scale) / 2),
        ]
        if len(xs) == 1:
            self.offset = [36 - min(xs), 56 - min(ys)]
        self.draw()

    def draw(self):
        c = self.canvas
        c.delete("all")
        z = self.scale
        selected = self.nodes[self.chosen]
        self.hp_button.config(state="disabled" if self.locked or self.chosen=="start" else "normal")
        self.death_button.config(
            text="Add timeout…"
            if selected["kind"] == "wait" and not selected["value"]
            else "On death ▾",
            state="normal"
            if not self.locked and self.nodes[self.chosen]["kind"] != "start"
            else "disabled",
        )
        self.loop_btn.config(text=f"Path loops   {self.repeat or '∞'}")
        for x in range(int(self.offset[0]) % 24, c.winfo_width(), 24):
            for y in range(int(self.offset[1]) % 24, c.winfo_height(), 24):
                c.create_line(x, y, x + 2, y, fill="#323439")
        for k, n in self.nodes.items():
            for edge, dy, color in (("low_hp", 12, HP["low_hp"][1]), ("full_hp", 28, BLUE), ("death", 84, DEATH)):
                if not n.get(edge):
                    continue
                x, y = self.coords(n)
                a, b = self.coords(self.nodes[n[edge]])
                x += 156 * z
                y += dy * z
                b += (42 if edge=="death" else dy) * z
                if a > x:
                    route = [x, y, x + 26 * z, y, a - 26 * z, b, a, b]
                else:
                    under = max(y, b) + (110 - dy) * z
                    route = [
                        x,
                        y,
                        x + 22 * z,
                        y,
                        x + 22 * z,
                        under,
                        a - 22 * z,
                        under,
                        a - 22 * z,
                        b,
                        a,
                        b,
                    ]
                c.create_line(*route, smooth=True, width=2, fill=color, arrow="last")
            if not n["next"]:
                continue
            x, y = self.coords(n)
            a, b = self.coords(self.nodes[n["next"]])
            x += 156 * z
            y += 42 * z
            b += 42 * z
            route = (
                [x, y, x + 28 * z, y, a - 28 * z, b, a, b]
                if a > x
                else [
                    x,
                    y,
                    x + 24 * z,
                    y,
                    x + 24 * z,
                    (y + b) / 2,
                    a - 24 * z,
                    (y + b) / 2,
                    a - 24 * z,
                    b,
                    a,
                    b,
                ]
            )
            c.create_line(
                *route,
                smooth=True,
                splinesteps=30,
                width=2,
                fill=GREEN if k == self.active else "#90999a",
                arrow="last",
            )
        for k, n in self.nodes.items():
            x, y = self.coords(n)
            kind = n["kind"]
            color = BLUE if kind == "wait" else GREEN
            if kind == "preset":
                p = self.library[n["ref"]]
                title = p["name"]
                data = p["data"]
                sub = self.summary(data)
                if data.get("points") and data.get("hold") is None:
                    sub = f"{self.key_name(data['key'])}  ·  {len(data['points'])} pts  ·  {data['ms'] / 1000:g}s"
                tag = f"PRESET    × {n['value']}" if n["value"] else "UNTIL DEATH"
                if data.get("hold") == 0:
                    tag = "HOLD UNTIL DEATH"
                    sub = self.key_name(data["key"])
            elif kind == "wait" and not n["value"]:
                title = "Wait for death"
                sub = "No input"
                tag = "ROBLOX"
                color = DEATH
            elif kind == "wait":
                title = f"{n['value'] / 1000:g} seconds"
                sub = (
                    "Timer / death"
                    if n.get("death")
                    else "Same next step"
                    if either_wait(n)
                    else "Pause input"
                )
                tag = "WAIT OR DEATH" if either_wait(n) else "WAIT"
            else:
                title = "Start"
                sub = f"{len(self.nodes) - 1} steps"
                tag = "PATH"
            if k == (self.active or self.chosen):
                self.caption.config(text=title[:24])
            active = k == self.active
            c.create_rectangle(
                x,
                y,
                x + 156 * z,
                y + 84 * z,
                fill="#314127" if active else "#26292e",
                outline=color if active or k == self.chosen else "#41464e",
                width=2 if active else 1,
            )
            for dy, txt, sz, col in [
                (17, tag, 10, color),
                (41, title, 15, TEXT),
                (65, sub, 11, DIM),
            ]:
                font = ("Segoe UI Semibold", -max(6, round(sz * z)))
                short = txt
                while (
                    len(short) > 2
                    and self.tk.call("font", "measure", font, short) > 132 * z
                ):
                    short = short[:-1]
                if short != txt:
                    short = short[:-1] + "…"
                c.create_text(
                    x + 12 * z, y + dy * z, text=short, fill=col, anchor="w", font=font
                )
            if can_branch(n):
                cx, cy = x + 156 * z, y + 84 * z
                c.create_oval(
                    cx - 6 * z,
                    cy - 6 * z,
                    cx + 6 * z,
                    cy + 6 * z,
                    fill=DEATH if n.get("death") else BG,
                    outline=DEATH,
                    width=2,
                )
            for dx in [156] if k == "start" else [0, 156]:
                if dx and kind == "preset" and not n["value"]:
                    continue
                cx, cy = x + dx * z, y + 42 * z
                c.create_oval(
                    cx - 6 * z,
                    cy - 6 * z,
                    cx + 6 * z,
                    cy + 6 * z,
                    fill=(GREEN if kind == "wait" and n["value"] else color)
                    if dx
                    else BG,
                    outline=color,
                    width=2,
                )
        if len(self.nodes) == 1:
            c.create_text(
                32,
                222,
                text="Build your first path",
                anchor="w",
                fill=TEXT,
                font=("Segoe UI Semibold", 15),
            )
            c.create_text(
                32,
                259,
                text="Save your current setup, then double-click a preset to add it.\nUse Wait for delays. Each node runs its own number of passes.",
                anchor="w",
                fill=DIM,
                font=("Segoe UI", 10),
            )

    def lock(self, value):
        self.locked = value
        self.drag = None
        self.active = None
        for b in self.buttons:
            b.config(state="disabled" if value else "normal")
        self.draw()
