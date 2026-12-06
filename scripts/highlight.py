"""Light chosen LEDs on the real object: by number ranges, or by area around LEDs in the 3D map.

    python highlight.py

Every field applies as you type or drag, nothing needs a restart. Click an LED in the map view to add it as an
area centre ("near"), click it again to remove it. "Missing from the 3D map" picks every LED the map doesn't have,
with a few LEDs either side of each gap so a scan of them also sees mapped LEDs and can be registered. The result is
shown as ranges, ready for MariMapper's --range. The map is read again whenever its file changes.

"Start MariMapper" scans the highlighted LEDs: it stops lighting them (two senders make the LEDs flicker) and opens
MariMapper in its own window with --range set to them. When that window is closed, the 3D map is read again and
the LEDs are lit as before.

The modules, LED split and map default to the XMasTractor app's saved settings. Don't run the app's live output at
the same time: both would stream to the modules and the picture would flicker between them.
"""
import csv
import json
import os
import shlex
import shutil
import socket
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import numpy as np

import common
import config

HERE = os.path.dirname(os.path.abspath(__file__))
GAP_EXTEND = 10          # an unmapped run with one end in the area is taken this far from that end
SEND_HZ = 10             # frames per second; the modules leave live mode 2.5 s after the last one
CANVAS = 560
COLOR_RANGE = (255, 120, 0)      # orange: picked by number
COLOR_NEAR = (0, 200, 255)       # cyan: picked by area
COLOR_MISSING = (255, 0, 160)    # magenta: missing from the 3D map (and the LEDs next to the gaps)
COLOR_BOTH = (255, 255, 255)     # picked in more than one way
MAP_CHECK_MS = 2000              # how often the 3D map file is checked for a newer version
VIEWS = {"front (x, y)": (0, 0), "side (z, y)": (90, 0), "top (x, z)": (0, -90)}   # (turn, tilt) in degrees
DRAG_PIXELS = 4                  # a press that moves further than this rotates or shifts, a shorter one is a click
ROTATE_PER_PIXEL = 0.4           # degrees
ZOOM_STEP = 1.15                 # per scroll notch
STATE_FILE = os.path.join(HERE, "highlight_state.json")   # the MariMapper settings, kept between runs
MARIMAPPER_DEFAULTS = {"device": "0", "exposure": "-10", "dir": "", "extra": ""}
VIEW_DEFAULTS = {"view": "front (x, y)", "flip_x": False, "flip_y": True,     # MariMapper's y usually points down
                 "turn": 0.0, "tilt": 0.0, "zoom": 1.0, "shift_x": 0.0, "shift_y": 0.0}


def load_state():
    """The saved MariMapper settings and map view, with the defaults for anything not saved yet"""
    out = dict(MARIMAPPER_DEFAULTS, **VIEW_DEFAULTS)
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        for k, default in out.items():
            if k in saved:
                out[k] = type(default)(saved[k])
    except (OSError, ValueError, TypeError):
        pass
    return out


def save_state(changes):
    """Writes these settings, keeping the other saved ones"""
    state = load_state()
    state.update(changes)
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1)
    except OSError:
        pass


def marimapper_exe():
    found = shutil.which("marimapper")
    if found:
        return found
    local = os.path.join(os.path.expanduser("~"), ".local", "bin", "marimapper.exe")    # where uv tool puts it
    return local if os.path.isfile(local) else "marimapper"


def is_ip(host):
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


def known_ip(host):
    """The module's IP if it is one or has been looked up already (the sender looks them up), else the name."""
    if is_ip(host):
        return host
    known = common._resolved.get(host)
    return known[0] if known else host


def saved_settings():
    """host, LEDs, per-module split and map from the app's saved state, else from config."""
    out = {"host": config.HOST, "leds": config.LEDS, "leds_per_module": config.LEDS_PER_MODULE,
           "map": config.MAP or ""}
    try:
        with open(os.path.join(HERE, "gui_state.json"), encoding="utf-8") as f:
            g = json.load(f).get("g", {})
        out.update({k: g[k] for k in out if g.get(k) not in (None, "")})
    except (OSError, ValueError):
        pass
    return out


def load_3d_map(path):
    positions = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            positions[int(row["index"])] = (float(row["x"]), float(row["y"]), float(row["z"]))
    return positions


def parse_ranges(text):
    """"300-500,1600-1900,42" as a set of LED numbers; raises ValueError on a bad part."""
    leds = set()
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition("-")
        try:
            a, b = int(a), int(b) if b.strip() else int(a)
        except ValueError:
            raise ValueError(part)
        if a < 0 or b < a:
            raise ValueError(part)
        leds.update(range(a, b + 1))
    return leds


def leds_near(positions, centres, radius, led_count):
    """The mapped LEDs within radius of a centre, plus the unmapped runs that probably lie in that area."""
    centres = [c for c in centres if c in positions]
    if not centres or not positions:
        return set()
    ids = np.array(sorted(positions))
    pts = np.array([positions[i] for i in ids])
    inside = np.zeros(len(ids), dtype=bool)
    for c in centres:
        inside |= np.linalg.norm(pts - np.array(positions[c]), axis=1) <= radius
    selected = set(ids[inside].tolist())
    mapped = ids.tolist()
    bounds = [(None, mapped[0])] + list(zip(mapped, mapped[1:])) + [(mapped[-1], None)]
    for before, after in bounds:
        first = 0 if before is None else before + 1
        end = led_count - 1 if after is None else after - 1
        if end < first:
            continue
        b_in, a_in = before in selected, after in selected
        if b_in and a_in:
            selected.update(range(first, end + 1))
        elif b_in:
            selected.update(range(first, min(end, first + GAP_EXTEND - 1) + 1))
        elif a_in:
            selected.update(range(max(first, end - GAP_EXTEND + 1), end + 1))
    return {i for i in selected if 0 <= i < led_count}


def to_ranges(leds):
    ranges = []
    for i in sorted(leds):
        if ranges and i == ranges[-1][1] + 1:
            ranges[-1][1] = i
        else:
            ranges.append([i, i])
    return ",".join(f"{a}-{b}" if a != b else str(a) for a, b in ranges)


class App:
    def __init__(self, root):
        self.root = root
        s = saved_settings()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.lock = threading.Lock()
        self.frame = None            # what the sender thread streams
        self.positions = {}
        self.screen = []             # (x, y, led) of the drawn LEDs, for clicks and hovering
        self.loaded_map = None
        self.map_error = ""
        self.centres = set()

        root.title("Highlight LEDs")
        root.configure(padx=10, pady=10)
        left = ttk.Frame(root)
        left.grid(row=0, column=0, sticky="nw")
        right = ttk.Frame(root)
        right.grid(row=0, column=1, sticky="n", padx=(12, 0))

        self.vars = {}

        def field(label, key, value, width=46):
            ttk.Label(left, text=label).grid(sticky="w", pady=(6, 0))
            var = tk.StringVar(value=str(value))
            ttk.Entry(left, textvariable=var, width=width).grid(sticky="we")
            var.trace_add("write", lambda *_: self.update())
            self.vars[key] = var
            return var

        field("Modules, in LED order (IPs or names)", "host", s["host"])
        field("LEDs per module (a or a,b,c)", "per_module", s["leds_per_module"])
        row = ttk.Frame(left)
        ttk.Label(left, text="3D map").grid(sticky="w", pady=(6, 0))
        row.grid(sticky="we")
        self.vars["map"] = tk.StringVar(value=s["map"])
        ttk.Entry(row, textvariable=self.vars["map"], width=38).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="...", width=3, command=self.browse).pack(side="left", padx=(4, 0))
        self.vars["map"].trace_add("write", lambda *_: self.update())
        self.map_info = ttk.Label(left, text="", foreground="#555")
        self.map_info.grid(sticky="w")

        ttk.Separator(left).grid(sticky="we", pady=10)
        field("Ranges by number, e.g. 300-500,1600-1900,42", "ranges", "")
        field("Near these LEDs (area centres), e.g. 1840,1940 - or click them in the map", "near", "")

        ttk.Label(left, text="Radius around the centres (map units, about LED spacings)").grid(sticky="w", pady=(6, 0))
        self.radius = tk.DoubleVar(value=5.0)
        rrow = ttk.Frame(left)
        rrow.grid(sticky="we")
        ttk.Scale(rrow, from_=1, to=40, variable=self.radius, command=lambda _v: self.update()).pack(
            side="left", fill="x", expand=True)
        self.radius_label = ttk.Label(rrow, width=5)
        self.radius_label.pack(side="left")

        mrow = ttk.Frame(left)
        mrow.grid(sticky="we", pady=(6, 0))
        self.missing = tk.BooleanVar(value=False)
        ttk.Checkbutton(mrow, text="Missing from the 3D map, with", variable=self.missing,
                        command=self.update).pack(side="left")
        # a scan only registers when it also sees LEDs that are in the map already, so take a few around each gap
        self.missing_margin = tk.StringVar(value="3")
        ttk.Spinbox(mrow, from_=0, to=50, width=4, textvariable=self.missing_margin,
                    command=self.update).pack(side="left", padx=4)
        ttk.Label(mrow, text="LEDs either side").pack(side="left")
        self.missing_margin.trace_add("write", lambda *_: self.update())
        mrow2 = ttk.Frame(left)
        mrow2.grid(sticky="we")
        ttk.Label(mrow2, text="    only gaps of at least").pack(side="left")
        self.missing_run = tk.StringVar(value="1")      # 1 = every gap, single missing LEDs too
        ttk.Spinbox(mrow2, from_=1, to=500, width=4, textvariable=self.missing_run,
                    command=self.update).pack(side="left", padx=4)
        ttk.Label(mrow2, text="missing LEDs in a row").pack(side="left")
        self.missing_run.trace_add("write", lambda *_: self.update())

        ttk.Label(left, text="Brightness of the highlighted LEDs").grid(sticky="w", pady=(6, 0))
        self.bright = tk.IntVar(value=80)
        ttk.Scale(left, from_=5, to=255, variable=self.bright, command=lambda _v: self.update()).grid(sticky="we")
        self.dim_rest = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="Show all other LEDs dimly", variable=self.dim_rest,
                        command=self.update).grid(sticky="w", pady=(6, 0))
        self.output = tk.BooleanVar(value=True)
        ttk.Checkbutton(left, text="Send to the LEDs", variable=self.output,
                        command=self.update).grid(sticky="w")

        ttk.Separator(left).grid(sticky="we", pady=10)
        self.summary = ttk.Label(left, text="", font=("Segoe UI", 11, "bold"))
        self.summary.grid(sticky="w")
        self.result = tk.Text(left, width=46, height=5, wrap="word", font=("Consolas", 9))
        self.result.grid(sticky="we", pady=(4, 0))
        ttk.Button(left, text="Copy as MariMapper --range", command=self.copy).grid(sticky="w", pady=6)
        self.status = ttk.Label(left, text="", foreground="#a33", wraplength=380)
        self.status.grid(sticky="w")

        # -- MariMapper -----------------------------------------------------------------------------------------
        ttk.Separator(left).grid(sticky="we", pady=10)
        ttk.Label(left, text="MariMapper", font=("Segoe UI", 10, "bold")).grid(sticky="w")
        st = load_state()
        mrow = ttk.Frame(left)
        mrow.grid(sticky="we", pady=(4, 0))
        ttk.Label(mrow, text="Cameras (--device)").pack(side="left")
        self.mm = {k: tk.StringVar(value=st[k]) for k in MARIMAPPER_DEFAULTS}
        ttk.Entry(mrow, textvariable=self.mm["device"], width=10).pack(side="left", padx=(4, 12))
        ttk.Label(mrow, text="Exposure").pack(side="left")
        ttk.Entry(mrow, textvariable=self.mm["exposure"], width=5).pack(side="left", padx=4)
        ttk.Label(left, text="Scan folder (--dir), empty = the 3D map's folder").grid(sticky="w", pady=(6, 0))
        ttk.Entry(left, textvariable=self.mm["dir"], width=46).grid(sticky="we")
        ttk.Label(left, text="Other options, e.g. --threshold 100 --no_preview").grid(sticky="w", pady=(6, 0))
        ttk.Entry(left, textvariable=self.mm["extra"], width=46).grid(sticky="we")
        for var in self.mm.values():
            var.trace_add("write", lambda *_: self.show_command())
        self.command_label = ttk.Label(left, text="", font=("Consolas", 8), wraplength=380, foreground="#555")
        self.command_label.grid(sticky="w", pady=(6, 0))
        self.start_button = ttk.Button(left, text="Start MariMapper on these LEDs", command=self.start_marimapper)
        self.start_button.grid(sticky="w", pady=6)
        self.mm_status = ttk.Label(left, text="", foreground="#262", wraplength=380)
        self.mm_status.grid(sticky="w")
        self.marimapper = None       # the running MariMapper window, if any

        # the map view is a camera turning around the object's centre; how it was left is kept for next time
        vrow = ttk.Frame(right)
        vrow.pack(fill="x")
        ttk.Label(vrow, text="View").pack(side="left")
        self.view = tk.StringVar(value=st["view"] if st["view"] in VIEWS else VIEW_DEFAULTS["view"])
        ttk.Combobox(vrow, textvariable=self.view, values=list(VIEWS), state="readonly", width=14).pack(
            side="left", padx=4)
        self.flip_x = tk.BooleanVar(value=st["flip_x"])
        self.flip_y = tk.BooleanVar(value=st["flip_y"])
        ttk.Checkbutton(vrow, text="flip left/right", variable=self.flip_x, command=self.view_changed).pack(side="left")
        ttk.Checkbutton(vrow, text="flip up/down", variable=self.flip_y, command=self.view_changed).pack(side="left")
        ttk.Button(vrow, text="Reset view", command=self.reset_view).pack(side="left", padx=(8, 0))
        self.camera = {k: st[k] for k in ("turn", "tilt", "zoom", "shift_x", "shift_y")}
        self.view.trace_add("write", lambda *_: self.reset_view())
        self.canvas = tk.Canvas(right, width=CANVAS, height=CANVAS, bg="#222", highlightthickness=0)
        self.canvas.pack(pady=(6, 0))
        self.press = None            # where a mouse button went down, and the camera at that moment
        self.redraw_pending = False
        self.canvas.bind("<ButtonPress-1>", lambda e: self.mouse_down(e, "shift" if e.state & 1 else "turn"))
        self.canvas.bind("<B1-Motion>", self.mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self.mouse_up)
        for button in (2, 3):        # middle or right button shifts
            self.canvas.bind(f"<ButtonPress-{button}>", lambda e: self.mouse_down(e, "shift"))
            self.canvas.bind(f"<B{button}-Motion>", self.mouse_drag)
            self.canvas.bind(f"<ButtonRelease-{button}>", self.mouse_up)
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<Motion>", self.hover)
        self.hover_text = ("Click an LED to add or remove it as an area centre. "
                           "Drag to turn, right-drag to shift, scroll to zoom")
        self.hover_label = ttk.Label(right, text=self.hover_text)
        self.hover_label.pack(anchor="w")

        self.selected = set()
        self.by_range = set()
        self.by_near = set()
        self.by_missing = set()
        self.missing_count = 0
        self.gap_count = 0
        threading.Thread(target=self.sender, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.update()
        self.root.after(MAP_CHECK_MS, self.watch_map)

    # -- inputs ---------------------------------------------------------------------------------------------------
    def browse(self):
        path = filedialog.askopenfilename(initialdir=os.path.join(HERE, "..", "maridata"),
                                          filetypes=[("MariMapper 3D map", "*.csv")])
        if path:
            self.vars["map"].set(path)

    def counts(self):
        hosts = common.parse_hosts(self.vars["host"].get())
        return hosts, common.module_counts(self.vars["per_module"].get(), len(hosts))

    @staticmethod
    def map_version(path):
        """The path and when the file was last written, so a map MariMapper rewrites is read again"""
        try:
            return path, os.path.getmtime(path)
        except OSError:
            return path, None

    def load_map_if_changed(self):
        path = self.vars["map"].get().strip()
        version = self.map_version(path)
        if version == self.loaded_map:
            return
        self.loaded_map = version
        self.positions = {}
        self.map_error = ""
        if path:
            try:
                self.positions = load_3d_map(path)
            except (OSError, KeyError, ValueError) as e:
                self.map_error = f"Can't read the map: {e}"

    def update(self):
        self.radius_label.config(text=f"{self.radius.get():.1f}")
        self.load_map_if_changed()
        errors = [self.map_error] if self.map_error else []
        try:
            hosts, counts = self.counts()
            led_count = sum(counts)
        except ValueError:
            hosts, counts, led_count = [], [], 0
            errors.append("LEDs per module: one number, or one per module like 690,999,600,395")

        try:
            self.by_range = {i for i in parse_ranges(self.vars["ranges"].get()) if i < led_count}
        except ValueError as e:
            self.by_range = set()
            errors.append(f"Ranges: '{e}' isn't like 300-500 or 42")

        try:
            centres = sorted(parse_ranges(self.vars["near"].get()))
        except ValueError as e:
            centres = []
            errors.append(f"Near: '{e}' isn't a list of LED numbers")
        unknown = [c for c in centres if c not in self.positions]
        if unknown:
            errors.append(f"Not in the 3D map, so their place is unknown: {', '.join(map(str, unknown[:8]))}")
        self.centres = set(centres)
        self.by_near = leds_near(self.positions, centres, self.radius.get(), led_count)

        self.by_missing = set()
        self.missing_count = led_count - len([i for i in self.positions if i < led_count]) if self.positions else 0
        if self.missing.get() and self.positions:
            try:
                margin = max(0, int(self.missing_margin.get() or 0))
            except ValueError:
                margin = 0
                errors.append("LEDs either side of the gaps: a whole number")
            try:
                min_run = max(1, int(self.missing_run.get() or 1))
            except ValueError:
                min_run = 1
                errors.append("Missing LEDs in a row: a whole number")
            # the gaps as (first, last) runs of missing LEDs, and only the long enough ones
            gaps = []
            for i in range(led_count):
                if i not in self.positions:
                    if gaps and gaps[-1][1] == i - 1:
                        gaps[-1][1] = i
                    else:
                        gaps.append([i, i])
            gaps = [g for g in gaps if g[1] - g[0] + 1 >= min_run]
            self.gap_count = len(gaps)
            for first, last in gaps:
                self.by_missing.update(range(max(0, first - margin), min(led_count, last + margin + 1)))
        elif self.missing.get():
            errors.append("Missing: load a 3D map first")

        self.selected = self.by_range | self.by_near | self.by_missing
        text = to_ranges(self.selected)
        parts = [f"{len(self.by_range)} by number", f"{len(self.by_near)} by area"]
        if self.by_missing:
            parts.append(f"{len(self.by_missing)} in or next to {self.gap_count} gaps")
        self.summary.config(text=f"{len(self.selected)} LEDs highlighted  ({', '.join(parts)})")
        self.map_info.config(text=f"3D map: {len(self.positions)} of {led_count} LEDs, {self.missing_count} missing"
                             if self.positions else "")
        self.result.delete("1.0", "end")
        self.result.insert("1.0", text)
        self.status.config(text="\n".join(errors))
        self.show_command()

        self.build_frame(hosts, counts, led_count)
        self.draw()

    def build_frame(self, hosts, counts, led_count):
        frame = bytearray(led_count * 3)
        k = self.bright.get() / 255.0
        if self.dim_rest.get():
            frame[:] = bytes((6, 6, 6)) * led_count
        for i in self.selected:
            colour = self.colour_of(i)
            frame[i * 3:i * 3 + 3] = bytes(int(c * k) for c in colour)
        with self.lock:
            # while MariMapper runs it owns the LEDs
            self.frame = (self.vars["host"].get(), self.vars["per_module"].get(), frame) if (
                self.output.get() and hosts and self.marimapper is None) else None

    def colour_of(self, i):
        ways = [colour for colour, picked in ((COLOR_RANGE, self.by_range), (COLOR_NEAR, self.by_near),
                                              (COLOR_MISSING, self.by_missing)) if i in picked]
        return ways[0] if len(ways) == 1 else COLOR_BOTH

    def watch_map(self):
        """Reads the 3D map again when its file changes, e.g. when MariMapper or marimapper_reconstruct wrote it"""
        path = self.vars["map"].get().strip()
        if path and self.map_version(path) != self.loaded_map:
            self.update()
        self.root.after(MAP_CHECK_MS, self.watch_map)

    # -- map view ---------------------------------------------------------------------------------------------------
    def project(self):
        """Screen x, y and depth of every mapped LED for the current camera, as arrays, with the LED numbers"""
        ids = sorted(self.positions)
        pts = np.array([self.positions[i] for i in ids])
        centre = (pts.min(axis=0) + pts.max(axis=0)) / 2
        size = max(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)), 1e-6)   # the same at any angle
        turn, tilt = np.radians(self.camera["turn"]), np.radians(self.camera["tilt"])
        ry = np.array([[np.cos(turn), 0, np.sin(turn)], [0, 1, 0], [-np.sin(turn), 0, np.cos(turn)]])
        rx = np.array([[1, 0, 0], [0, np.cos(tilt), -np.sin(tilt)], [0, np.sin(tilt), np.cos(tilt)]])
        p = (pts - centre) @ (rx @ ry).T
        u, v, depth = p[:, 0], p[:, 1], p[:, 2]
        if self.flip_x.get():
            u = -u
        if self.flip_y.get():
            v = -v
        scale = (CANVAS - 40) / size * self.camera["zoom"]
        sx = CANVAS / 2 + self.camera["shift_x"] + u * scale
        sy = CANVAS / 2 + self.camera["shift_y"] - v * scale
        return ids, sx, sy, depth

    def draw(self):
        self.redraw_pending = False
        c = self.canvas
        c.delete("all")
        self.screen = []
        if not self.positions:
            c.create_text(CANVAS / 2, CANVAS / 2, fill="#888", text="No 3D map loaded")
            return
        ids, sx, sy, depth = self.project()
        for k in np.argsort(-depth):     # far ones first, so the near ones are drawn over them
            x, y, i = sx[k], sy[k], ids[k]
            if not (-10 < x < CANVAS + 10 and -10 < y < CANVAS + 10):
                continue
            if i in self.centres:
                fill, r = "#ff3030", 5
            elif i in self.selected:
                fill, r = "#%02x%02x%02x" % self.colour_of(i), 3
            else:
                fill, r = "#555", 2
            c.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline="")
            self.screen.append((x, y, i))
        for x, y, i in self.screen:
            if i % 50 == 0:
                c.create_text(x + 6, y - 6, text=str(i), fill="#aaa", font=("Segoe UI", 7), anchor="w")

    def redraw_soon(self):
        """Redraws once the window is idle, so a fast drag doesn't queue up a redraw for every mouse move"""
        if not self.redraw_pending:
            self.redraw_pending = True
            self.root.after_idle(self.draw)

    def save_view(self):
        save_state(dict(self.camera, view=self.view.get(), flip_x=self.flip_x.get(), flip_y=self.flip_y.get()))

    def view_changed(self):
        self.draw()
        self.save_view()

    def reset_view(self):
        turn, tilt = VIEWS[self.view.get()]
        self.camera = {"turn": float(turn), "tilt": float(tilt), "zoom": 1.0, "shift_x": 0.0, "shift_y": 0.0}
        self.view_changed()

    def mouse_down(self, e, mode):
        self.press = (e.x, e.y, mode, dict(self.camera), False)

    def mouse_drag(self, e):
        if not self.press:
            return
        x0, y0, mode, camera, dragging = self.press
        dx, dy = e.x - x0, e.y - y0
        if not dragging and dx * dx + dy * dy < DRAG_PIXELS ** 2:
            return
        self.press = (x0, y0, mode, camera, True)
        if mode == "turn":
            self.camera["turn"] = (camera["turn"] + dx * ROTATE_PER_PIXEL) % 360
            self.camera["tilt"] = max(-90.0, min(90.0, camera["tilt"] - dy * ROTATE_PER_PIXEL))
        else:
            self.camera["shift_x"] = camera["shift_x"] + dx
            self.camera["shift_y"] = camera["shift_y"] + dy
        self.redraw_soon()

    def mouse_up(self, e):
        if not self.press:
            return
        _, _, mode, _, dragging = self.press
        self.press = None
        if dragging:
            self.save_view()
        elif mode == "turn":
            self.click(e)             # a left click that didn't move picks an LED

    def wheel(self, e):
        factor = ZOOM_STEP if e.delta > 0 else 1 / ZOOM_STEP
        zoom = max(0.2, min(50.0, self.camera["zoom"] * factor))
        factor = zoom / self.camera["zoom"]
        # keep the point under the mouse where it is
        for axis, mouse in (("shift_x", e.x), ("shift_y", e.y)):
            offset = mouse - CANVAS / 2
            self.camera[axis] = offset - (offset - self.camera[axis]) * factor
        self.camera["zoom"] = zoom
        self.draw()
        self.save_view()

    def nearest(self, x, y):
        best = None
        for sx, sy, i in self.screen:
            d = (sx - x) ** 2 + (sy - y) ** 2
            if d < 100 and (best is None or d <= best[0]):   # on a tie the one drawn last, the nearest, wins
                best = (d, i)
        return best and best[1]

    def hover(self, e):
        i = self.nearest(e.x, e.y)
        self.hover_label.config(text=f"LED {i}" if i is not None else self.hover_text)

    def click(self, e):
        i = self.nearest(e.x, e.y)
        if i is None:
            return
        try:
            centres = sorted(parse_ranges(self.vars["near"].get()))
        except ValueError:
            centres = []
        centres = [c for c in centres if c != i] if i in centres else centres + [i]
        self.vars["near"].set(",".join(map(str, sorted(centres))))

    # -- output -----------------------------------------------------------------------------------------------------
    def copy(self):
        text = to_ranges(self.selected)
        self.root.clipboard_clear()
        self.root.clipboard_append(f"--range {text}" if text else "")
        self.status.config(text="Copied" if text else "Nothing to copy")

    # -- MariMapper ---------------------------------------------------------------------------------------------
    def scan_dir(self):
        folder = self.mm["dir"].get().strip()
        if folder:
            return folder
        path = self.vars["map"].get().strip()
        return os.path.dirname(os.path.abspath(path)) if path else ""

    def marimapper_command(self, servers):
        """The command as a list; raises ValueError with the reason when it can't be built."""
        text = to_ranges(self.selected)
        if not text:
            raise ValueError("highlight some LEDs first, they are what MariMapper scans")
        if not servers:
            raise ValueError("no modules given")
        folder = self.scan_dir()
        if not folder:
            raise ValueError("no scan folder: give one, or load a 3D map")
        try:
            int(self.mm["exposure"].get())
        except ValueError:
            raise ValueError("the exposure is a whole number, like -9")
        cmd = [marimapper_exe(), "wled",
               "--device", self.mm["device"].get().strip() or "0",
               "--server", ",".join(servers),
               "--dir", folder,
               "--exposure", self.mm["exposure"].get().strip(),
               "--range", text]
        try:
            # posix=False keeps Windows backslashes, but also the quotes around "a folder with spaces"
            return cmd + [t[1:-1] if len(t) > 1 and t[0] == t[-1] == '"' else t
                          for t in shlex.split(self.mm["extra"].get(), posix=False)]
        except ValueError as e:
            raise ValueError(f"other options: {e}")

    def show_command(self):
        if not hasattr(self, "command_label"):
            return                   # still building the window
        try:
            hosts = common.parse_hosts(self.vars["host"].get())
            cmd = self.marimapper_command([known_ip(h) for h in hosts])
            cmd[0] = "marimapper"
            text = subprocess.list2cmdline(cmd)
            self.command_label.config(text=text if len(text) < 600 else text[:600] + " ...", foreground="#555")
        except ValueError as e:
            self.command_label.config(text=f"Can't start MariMapper yet: {e}", foreground="#a33")

    def start_marimapper(self):
        if self.marimapper is not None:
            self.mm_status.config(text="MariMapper is already running, close its window first")
            return
        hosts = common.parse_hosts(self.vars["host"].get())
        servers = [common.resolve(h) for h in hosts]      # MariMapper wants IP addresses
        unresolved = [h for h, ip in zip(hosts, servers) if not is_ip(ip)]   # resolve() gives the name back
        if unresolved:
            self.mm_status.config(text=f"Can't find the module(s) {', '.join(unresolved)} on the network")
            return
        try:
            cmd = self.marimapper_command(servers)
        except ValueError as e:
            self.mm_status.config(text=f"Can't start MariMapper: {e}")
            return
        save_state({k: v.get() for k, v in self.mm.items()})

        # stop lighting the LEDs first, MariMapper drives them from now on
        self.marimapper = True
        self.update()

        # its own console, so its "Start scan? [y/n]" prompt can be answered there. The window waits for a key when
        # MariMapper ends, so its report about the gaps can still be read
        inner = subprocess.list2cmdline(cmd)
        try:
            self.marimapper = subprocess.Popen(
                f'cmd /s /c "title MariMapper & {inner} & echo. & echo MariMapper has ended. & pause"',
                creationflags=subprocess.CREATE_NEW_CONSOLE)
        except OSError as e:
            self.marimapper = None
            self.update()
            self.mm_status.config(text=f"Can't start MariMapper: {e}")
            return
        count = len(self.selected)
        self.start_button.state(["disabled"])
        self.mm_status.config(text=f"MariMapper is running on {count} LEDs, answer it in its own window. "
                                   f"The LEDs are left to it until that window is closed.")
        self.root.after(1000, self.watch_marimapper)

    def watch_marimapper(self):
        if self.marimapper is None or self.marimapper.poll() is None:
            self.root.after(1000, self.watch_marimapper)
            return
        self.marimapper = None
        self.start_button.state(["!disabled"])
        before = len(self.positions)
        self.loaded_map = None        # MariMapper has probably written a new 3D map
        self.update()
        after = len(self.positions)
        self.mm_status.config(text=f"MariMapper has ended. The 3D map was read again: {after} LEDs"
                                   + (f" ({after - before:+d})" if self.positions else ""))

    def sender(self):
        seq = 0
        while True:
            with self.lock:
                job = self.frame
            if job:
                host, per_module, frame = job
                seq = seq % 15 + 1
                try:
                    common.send_frame(self.sock, host, per_module, frame, seq)
                except (OSError, ValueError):
                    pass
            time.sleep(1 / SEND_HZ)

    def close(self):
        with self.lock:
            job = self.frame
            self.frame = None
        if job:                                   # leave the LEDs dark
            host, per_module, frame = job
            try:
                common.send_frame(self.sock, host, per_module, bytearray(len(frame)), 1)
            except (OSError, ValueError):
                pass
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
