"""Light chosen LEDs on the real object: by number ranges, or by area around LEDs in the 3D map.

    python highlight.py

Every field applies as you type or drag, nothing needs a restart. Click an LED in the map view to add it as an
area centre ("near"), click it again to remove it. The result is shown as ranges, ready for MariMapper's --range.

The modules, LED split and map default to the XMasTractor app's saved settings. Don't run the app's live output at
the same time: both would stream to the modules and the picture would flicker between them.
"""
import csv
import json
import os
import socket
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
COLOR_BOTH = (255, 255, 255)
VIEWS = {"front (x, y)": (0, 1), "side (z, y)": (2, 1), "top (x, z)": (0, 2)}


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

        vrow = ttk.Frame(right)
        vrow.pack(fill="x")
        ttk.Label(vrow, text="View").pack(side="left")
        self.view = tk.StringVar(value="front (x, y)")
        ttk.Combobox(vrow, textvariable=self.view, values=list(VIEWS), state="readonly", width=14).pack(
            side="left", padx=4)
        self.flip_x = tk.BooleanVar(value=False)
        self.flip_y = tk.BooleanVar(value=True)       # MariMapper's y usually points down
        ttk.Checkbutton(vrow, text="flip left/right", variable=self.flip_x, command=self.draw).pack(side="left")
        ttk.Checkbutton(vrow, text="flip up/down", variable=self.flip_y, command=self.draw).pack(side="left")
        self.view.trace_add("write", lambda *_: self.draw())
        self.canvas = tk.Canvas(right, width=CANVAS, height=CANVAS, bg="#222", highlightthickness=0)
        self.canvas.pack(pady=(6, 0))
        self.canvas.bind("<Button-1>", self.click)
        self.canvas.bind("<Motion>", self.hover)
        self.hover_label = ttk.Label(right, text="Click an LED to add or remove it as an area centre")
        self.hover_label.pack(anchor="w")

        self.selected = set()
        self.by_range = set()
        self.by_near = set()
        threading.Thread(target=self.sender, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.update()

    # -- inputs ---------------------------------------------------------------------------------------------------
    def browse(self):
        path = filedialog.askopenfilename(initialdir=os.path.join(HERE, "..", "maridata"),
                                          filetypes=[("MariMapper 3D map", "*.csv")])
        if path:
            self.vars["map"].set(path)

    def counts(self):
        hosts = common.parse_hosts(self.vars["host"].get())
        return hosts, common.module_counts(self.vars["per_module"].get(), len(hosts))

    def load_map_if_changed(self):
        path = self.vars["map"].get().strip()
        if path == self.loaded_map:
            return
        self.loaded_map = path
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

        self.selected = self.by_range | self.by_near
        text = to_ranges(self.selected)
        self.summary.config(text=f"{len(self.selected)} LEDs highlighted"
                                 f"  ({len(self.by_range)} by number, {len(self.by_near)} by area)")
        self.result.delete("1.0", "end")
        self.result.insert("1.0", text)
        self.status.config(text="\n".join(errors))

        self.build_frame(hosts, counts, led_count)
        self.draw()

    def build_frame(self, hosts, counts, led_count):
        frame = bytearray(led_count * 3)
        k = self.bright.get() / 255.0
        if self.dim_rest.get():
            frame[:] = bytes((6, 6, 6)) * led_count
        for i in self.selected:
            colour = COLOR_BOTH if (i in self.by_range and i in self.by_near) else (
                COLOR_RANGE if i in self.by_range else COLOR_NEAR)
            frame[i * 3:i * 3 + 3] = bytes(int(c * k) for c in colour)
        with self.lock:
            self.frame = (self.vars["host"].get(), self.vars["per_module"].get(), frame) if (
                self.output.get() and hosts) else None

    # -- map view ---------------------------------------------------------------------------------------------------
    def draw(self):
        c = self.canvas
        c.delete("all")
        self.screen = []
        if not self.positions:
            c.create_text(CANVAS / 2, CANVAS / 2, fill="#888", text="No 3D map loaded")
            return
        ax, ay = VIEWS[self.view.get()]
        ids = sorted(self.positions)
        pts = np.array([self.positions[i] for i in ids])
        xs, ys = pts[:, ax], pts[:, ay]
        if self.flip_x.get():
            xs = -xs
        if self.flip_y.get():
            ys = -ys
        span = max(xs.max() - xs.min(), ys.max() - ys.min(), 1e-6)
        scale = (CANVAS - 40) / span
        ox = (CANVAS - (xs.max() - xs.min()) * scale) / 2
        oy = (CANVAS - (ys.max() - ys.min()) * scale) / 2
        sx = ox + (xs - xs.min()) * scale
        sy = CANVAS - (oy + (ys - ys.min()) * scale)
        for x, y, i in zip(sx, sy, ids):
            if i in self.centres:
                fill, r = "#ff3030", 5
            elif i in self.by_range and i in self.by_near:
                fill, r = "#ffffff", 3
            elif i in self.by_range:
                fill, r = "#ff8000", 3
            elif i in self.by_near:
                fill, r = "#00c8ff", 3
            else:
                fill, r = "#555", 2
            c.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline="")
            self.screen.append((x, y, i))
        for x, y, i in self.screen:
            if i % 50 == 0:
                c.create_text(x + 6, y - 6, text=str(i), fill="#aaa", font=("Segoe UI", 7), anchor="w")

    def nearest(self, x, y):
        best = None
        for sx, sy, i in self.screen:
            d = (sx - x) ** 2 + (sy - y) ** 2
            if d < 100 and (best is None or d < best[0]):
                best = (d, i)
        return best and best[1]

    def hover(self, e):
        i = self.nearest(e.x, e.y)
        self.hover_label.config(text=f"LED {i}" if i is not None else
                                "Click an LED to add or remove it as an area centre")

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
