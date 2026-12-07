"""XMasTractor light show: a desktop app with two decks, A and B.

    py scripts/gui.py

One deck is live on the strip, the other you set up in the background; then take it live (with a
crossfade). Every deck has its own preview that shows the effect on a much finer grid, as it would look
with many more LEDs. The settings form of each effect is generated from the effect script's own options,
so new scripts and new options show up here by themselves. The panel in the middle controls the ESP32
(brightness, colour order, LED count) and the global map / background settings.

Games (Tetris, Pong) take their keys from this window while their deck is live: arrow keys, Space,
Z, P, R. Settings are remembered in scripts/gui_state.json.
"""
import argparse
import copy
import csv
import importlib
import json
import logging
import logging.handlers
import math
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter import font as tkfont

from PIL import Image, ImageTk

import common
import config

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, "gui_state.json")
LOG_FILE = os.path.join(HERE, "gui.log")
log = logging.getLogger("xmas")


def setup_logging():
    """Writes what the app does to scripts/gui.log (git-ignored, two files of 1 MB at most)."""
    handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(threadName)-10s %(message)s", "%H:%M:%S"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    threading.excepthook = lambda a: log.error("thread %s crashed", a.thread.name if a.thread else "?",
                                               exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
EFFECTS = [("Sweep line", "sweep"), ("Christmas tree", "tree"), ("Explosion", "boom"), ("Colliding lines", "collide"), ("Running text", "marquee"), ("Laser swords", "swords"),
           ("Pac-Man", "pacman"), ("Spinning logo", "logo"), ("Dancing Santa", "santa"), ("Tractor", "tractor"),
           ("Police lights", "police"), ("Light bar", "lightbar"), ("Strobe", "strobe"), ("Disco floor", "disco"), ("Rainbow", "rainbow"), ("Hungarian flag", "flag_hu"), ("Snowfall", "snow"), ("DVD shapes", "dvd"),
           ("Fireworks", "fireworks"), ("Colour waves", "waves"), ("Dancing stickman", "stickman"),
           ("Tetris (keys)", "tetris"), ("Pong (keys)", "pong"), ("Music visualiser", "music")]
# Effects that take 25 ms or more per frame on the tractor's 2423 mapped LEDs (measured 2026-12-06): at 30 fps
# the live stream has 33 ms per frame for everything, and the previews draw the same effect on a much finer grid,
# so these make the app lag. Marked in the effect list and on the phone.
HEAVY_EFFECTS = {"snow": 49, "flag_hu": 45, "swords": 44, "dvd": 41, "collide": 39, "santa": 33, "pong": 32,
                 "logo": 29, "tractor": 27}
MID_W = 330                                         # the middle column, wide enough for finger-sized controls
BRI_STEP = 13                                       # the brightness - / + buttons: about 5 % a press
# Effects left out of the app (the deck lists, the overlay and the phone); their scripts still work on their own.
# Take a name out of this set to bring it back.
HIDDEN_EFFECTS = {"tree", "logo", "santa", "marquee"}
HEAVY_MARK = "  ⚠ heavy"
GLOBAL_DESTS = {"host", "leds", "leds_per_module", "map", "fps", "skip_first", "skip_last", "min_y", "max_y", "flip_v", "flip_x", "background",
                "bg_brightness", "duration", "list_devices",
                "map_orient", "map_rotate_x", "map_rotate_y", "map_rotate_z", "view_azimuth", "view_elevation", "view_roll", "view_distance", "mirror_leds", "mirror_angle", "mirror_mode"}
ORDERS = ["GRB", "RGB", "BRG", "RBG", "GBR", "BGR"]
ORIG_PARSE = argparse.ArgumentParser.parse_args
PREVIEW_W = 260
FORM_W = 250
BG, PANEL, FG, DIM, ACCENT, LIVE = "#1b1d22", "#24272e", "#e8e8e8", "#8a8f98", "#3b82f6", "#e5484d"

# basic colours for the colour picker: (name the scripts understand, shown as)
BASIC_COLOURS = ["red", "orange", "gold", "yellow", "green", "darkgreen", "cyan", "blue", "purple", "pink", "warmwhite", "white"]


def swatch(text):
    """The on-screen colour of a name or RRGGBB (grey if it is not one)."""
    try:
        return "#%02x%02x%02x" % common.parse_colour(text.strip() or "000000")
    except (SystemExit, ValueError):
        return "#555555"


class ColourPicker:
    """A button showing a colour; clicking it opens the basic colours and 'More...' for any other."""

    def __init__(self, parent, var, on_pick=None):
        self.var, self.on_pick = var, on_pick
        self.button = tk.Button(parent, width=3, relief="solid", bd=1, cursor="hand2", command=self.open)
        var.trace_add("write", lambda *_a: self.paint())
        self.paint()

    def paint(self):
        colour = swatch(self.var.get())
        self.button.configure(bg=colour, activebackground=colour)

    def open(self):
        pop = tk.Toplevel(self.button)
        pop.overrideredirect(True)
        pop.configure(bg="#3a3f4a")
        pop.update_idletasks()
        x = min(self.button.winfo_rootx(), pop.winfo_screenwidth() - 260)
        y = min(self.button.winfo_rooty() + self.button.winfo_height() + 2, pop.winfo_screenheight() - 260)
        pop.geometry(f"+{max(0, x)}+{max(0, y)}")
        grid = tk.Frame(pop, bg="#3a3f4a", padx=4, pady=4)
        grid.pack()
        for n, name in enumerate(BASIC_COLOURS):
            tk.Button(grid, bg=swatch(name), activebackground=swatch(name), width=6, height=2, relief="flat", cursor="hand2",
                      command=lambda c=name: self.pick(pop, c)).grid(row=n // 4, column=n % 4, padx=3, pady=3)
        ttk.Button(grid, text="More...", style="Mid.TButton",
                   command=lambda: self.more(pop)).grid(row=3, column=0, columnspan=4, sticky="ew", pady=(6, 0))
        pop.bind("<FocusOut>", lambda e: pop.destroy())
        pop.focus_set()

    def pick(self, pop, colour):
        pop.destroy()
        self.var.set(colour)
        if self.on_pick:
            self.on_pick()

    def more(self, pop):
        from tkinter import colorchooser
        pop.destroy()
        _rgb, hex_colour = colorchooser.askcolor(color=swatch(self.var.get()), parent=self.button)
        if hex_colour:
            self.var.set(hex_colour.lstrip("#"))
            if self.on_pick:
                self.on_pick()


def is_colour(spec):
    return spec["kind"] == "str" and ("RRGGBB" in (spec["help"] or "") or "colour" in (spec["help"] or "").lower()
                                      or "color" in spec["dest"])


KEYS = queue.Queue()                                   # key presses from the window, read by the games on the live deck


def default_globals():
    return {"host": config.HOST, "leds": config.LEDS, "leds_per_module": config.LEDS_PER_MODULE, "map": config.MAP or "", "fps": 30, "skip_first": config.SKIP_FIRST,
            "skip_last": config.SKIP_LAST, "min_y": config.MIN_Y, "max_y": config.MAX_Y, "flip_v": bool(config.FLIP_V), "flip_x": bool(config.FLIP_X),
            "background": config.BACKGROUND, "bg_brightness": config.BG_BRIGHTNESS, "preview_pitch": 2.5,
            "crossfade": 1.0, "stream": True,
            "map_orient": config.MAP_ORIENT, "map_rotate_x": config.MAP_ROTATE_X, "map_rotate_y": config.MAP_ROTATE_Y,
            "map_rotate_z": config.MAP_ROTATE_Z, "view_azimuth": config.VIEW_AZIMUTH, "view_elevation": config.VIEW_ELEVATION,
            "view_roll": config.VIEW_ROLL, "view_distance": config.VIEW_DISTANCE,
            "mirror_leds": list(common.parse_mirror(config.MIRROR_LEDS) or []), "mirror_angle": float(config.MIRROR_ANGLE),
            "mirror_mode": config.MIRROR_MODE, "unmapped": "xmas chase", "unmapped_brightness": 0.3,
            "unmapped_behind": True, "power_limit": 0.0, "touch": False, "remote_port": 8080,
            "overlay_on": False, "overlay_leds": "", "overlay_see_through": True}


def parse_led_ranges(text):
    """"1689-2288,42" as a set of LED numbers; raises ValueError on a bad part"""
    leds = set()
    for part in str(text).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition("-")
        a, b = int(a), int(b) if b.strip() else int(a)
        if a < 0 or b < a:
            raise ValueError(part)
        leds.update(range(a, b + 1))
    return leds


def view_from_globals(g):
    return common.View(g["map_orient"], g["map_rotate_x"], g["map_rotate_y"], g["map_rotate_z"],
                       g["view_azimuth"], g["view_elevation"], g["view_roll"], g["view_distance"],
                       common.parse_mirror(g["mirror_leds"]), g["mirror_angle"], g["mirror_mode"])


# ---------------------------------------------------------------- effects and their options
class _Captured(Exception):
    pass


def capture_parser(mod):
    """Runs the script's main() just far enough to get hold of its argument parser."""
    box = {}

    def fake(self, args=None, namespace=None):
        box["parser"] = self
        raise _Captured

    argparse.ArgumentParser.parse_args = fake
    old_argv, sys.argv = sys.argv, [mod.__name__]
    try:
        mod.main()
    except _Captured:
        pass
    finally:
        argparse.ArgumentParser.parse_args = ORIG_PARSE
        sys.argv = old_argv
    return box["parser"]


def param_specs(parser):
    specs = []
    for a in parser._actions:
        if a.dest in GLOBAL_DESTS or isinstance(a, argparse._HelpAction):
            continue
        cls = type(a).__name__
        if cls in ("_StoreTrueAction", "BooleanOptionalAction"):
            kind = "bool"
        elif a.choices:
            kind = "choice"
        elif a.type is int:
            kind = "int"
        elif a.type is float:
            kind = "float"
        else:
            kind = "str"
        specs.append({"dest": a.dest, "kind": kind, "default": a.default, "choices": list(a.choices) if a.choices else None,
                      "help": (a.help or "").replace("%%", "%"), "label": a.option_strings[0].lstrip("-").replace("-", " ")})
    return specs


def gui_read_keys(wasd):
    """Replaces the games' console key reader: only the live thread gets the window's key presses."""
    if threading.current_thread().name != "live":
        return []
    keys = []
    while True:
        try:
            k = KEYS.get_nowait()
        except queue.Empty:
            return keys
        if k in ("a", "d", "w", "s"):
            if wasd:
                keys.append({"a": "left", "d": "right", "w": "rotate", "s": "down"}[k])
        else:
            keys.append(k)


class Effect:
    def __init__(self, label, name):
        self.label, self.name, self.error, self.parser, self.specs, self.module = label, name, "", None, [], None
        self.title = label                          # the plain name; label may carry the heavy mark
        if name in HEAVY_EFFECTS:
            self.label = label + HEAVY_MARK
        try:
            self.module = importlib.import_module(name)
            if hasattr(self.module, "read_keys"):
                self.module.read_keys = gui_read_keys
            self.parser = capture_parser(self.module)
            self.specs = param_specs(self.parser)
        except (Exception, SystemExit) as e:
            self.error = str(e) or type(e).__name__


# ---------------------------------------------------------------- the engine: live stream + previews
class Deck:
    def __init__(self, ident, effect, values):
        self.id, self.effect, self.values, self.version = ident, effect, values, 0
        self.preview, self.error = None, ""

    def cur(self):
        return self.values.setdefault(self.effect, {})


class Engine:
    def __init__(self, decks, g, effects):
        self.decks, self.g, self.effects = decks, g, effects
        self.fader, self.fade_anim, self.insts = 0.0, None, {"A": None, "B": None}      # fader: 0 = deck A ... 100 = deck B
        self.stop, self.blackout, self.gver = False, False, 0
        self.analyzer, self.lock = None, threading.Lock()
        self.sent_fps, self.live_error = 0, ""
        self.last_frame = None                              # the newest frame of the live deck, for the 3D map viewer
        self._leds_cache = (None, None)
        self._missing_cache = (None, [])
        self.module_bri, self.power_share = 255, 0.0         # the modules' brightness, for the power limit
        self.overlay = None                                 # the overlay Deck, drawn on top of the mix (set by App)
        self.overlay_inst, self.overlay_error = None, ""
        self._overlay_cache = (None, [])

    # -- helpers
    def namespace(self, deck):
        eff = self.effects[deck.effect]
        ns = ORIG_PARSE(eff.parser, [])
        for k, v in deck.cur().items():
            if hasattr(ns, k):
                setattr(ns, k, v)
        g = self.g
        ns.host, ns.leds, ns.map, ns.fps = g["host"], g["leds"], g["map"] or None, g["fps"]
        ns.leds_per_module = g["leds_per_module"]
        ns.skip_first, ns.skip_last, ns.min_y, ns.max_y, ns.flip_v = g["skip_first"], g["skip_last"], g["min_y"], g["max_y"], g["flip_v"]
        ns.flip_x = g["flip_x"]
        ns.map_orient, ns.map_rotate_x, ns.map_rotate_y, ns.map_rotate_z = (
            g["map_orient"], g["map_rotate_x"], g["map_rotate_y"], g["map_rotate_z"])
        ns.view_azimuth, ns.view_elevation, ns.view_roll, ns.view_distance = (
            g["view_azimuth"], g["view_elevation"], g["view_roll"], g["view_distance"])
        ns.mirror_leds, ns.mirror_angle, ns.mirror_mode = g["mirror_leds"], g["mirror_angle"], g["mirror_mode"]
        ns.background, ns.bg_brightness, ns.duration = g["background"], g["bg_brightness"], 0
        return ns

    def real_leds(self):
        g = self.g
        path = g["map"] or common.newest_map()
        try:
            mtime = os.path.getmtime(path)                  # a reconstruct rewrites the map: load it again
        except OSError:
            mtime = None
        key = (path, mtime, g["skip_first"], g["skip_last"], g["min_y"], g["max_y"], g["flip_v"], g["flip_x"],
               tuple(view_from_globals(g)))
        if self._leds_cache[0] != key:
            if self._leds_cache[0] is not None and self._leds_cache[0][0] == path and self._leds_cache[0][1] != mtime:
                self.gver += 1                              # the map file changed: the decks rebuild on it
            try:
                leds = common.load_map(path, g["flip_v"], g["skip_first"], g["skip_last"], g["min_y"], g["max_y"], g["flip_x"],
                                       view_from_globals(g))
            except BaseException as e:                        # SystemExit too: load_map explains problems that way
                log.error("map %s did not load: %r", path, e)
                raise
            xs, ys = [l.xcm for l in leds], [l.ycm for l in leds]
            log.info("map %s: %d LEDs (numbers %d..%d, module has %s), picture %.0f x %.0f cm, view %s", path, len(leds),
                     min(l.i for l in leds), max(l.i for l in leds), g["leds"], max(xs) - min(xs), max(ys) - min(ys),
                     view_from_globals(g))
            if max(l.i for l in leds) >= g["leds"]:
                log.warning("the map has LED numbers above the LED count (%s): those LEDs are never sent", g["leds"])
            self._leds_cache = (key, leds)
        return self._leds_cache[1]

    def missing_leds(self):
        """LED numbers below the LED count that the map file has no position for."""
        g = self.g
        path = g["map"] or common.newest_map()
        try:
            key = (path, os.path.getmtime(path), g["leds"])
        except OSError:
            return []
        if self._missing_cache[0] != key:
            try:
                mapped = common.map_indices(path)
            except (OSError, ValueError, KeyError):
                mapped = set(range(g["leds"]))
            self._missing_cache = (key, [i for i in range(g["leds"]) if i not in mapped])
            log.info("%d LEDs are not in the map %s", len(self._missing_cache[1]), path)
        return self._missing_cache[1]

    def overlay_leds(self):
        """
        The overlay's LEDs, with x and h measured across their own area (0..1), so the overlay effect fills that area
        as if it were the whole picture. The positions are those of the folded map, so with a mirror plane the LEDs on
        both sides of the object share them and show the same picture.
        """
        real = self.real_leds()
        text = self.g.get("overlay_leds", "")
        key = (id(real), text)
        if self._overlay_cache[0] != key:
            try:
                wanted = parse_led_ranges(text)
            except ValueError:
                wanted = set()
            sub = [l for l in real if l.i in wanted]
            if sub:
                x0, x1 = min(l.x for l in sub), max(l.x for l in sub)
                h0, h1 = min(l.h for l in sub), max(l.h for l in sub)
                sub = [l._replace(x=(l.x - x0) / ((x1 - x0) or 1.0), h=(l.h - h0) / ((h1 - h0) or 1.0)) for l in sub]
            self._overlay_cache = (key, sub)
        return self._overlay_cache[1]

    def apply_overlay(self, frame):
        """Draws the overlay effect over its LEDs; with see-through, its dark and background pixels let the mix show"""
        if not self.g.get("overlay_on") or self.overlay is None:
            self.overlay_inst = None
            return frame
        sub = self.overlay_leds()
        if not sub:
            return frame
        inst = self.overlay_inst
        if (inst is None or inst["version"] != self.overlay.version or inst["gver"] != self.gver
                or inst["leds"] is not sub):
            ns = self.namespace(self.overlay)
            inst = {"render": self.make_render(self.overlay, sub, ns, False), "version": self.overlay.version,
                    "gver": self.gver, "leds": sub, "t0": time.time(), "bg": bytes(common.background(ns))}
            self.overlay_inst = inst
            log.info("overlay built: %s on %d LEDs", self.overlay.effect, len(sub))
        over = inst["render"](time.time() - inst["t0"])
        out = bytearray(frame)
        see_through, bg = self.g.get("overlay_see_through", True), inst["bg"]
        for l in sub:
            k = l.i * 3
            if k + 3 > len(out) or k + 3 > len(over):
                continue
            px = over[k:k + 3]
            if see_through and (px == bg or px[0] + px[1] + px[2] < 24):
                continue
            out[k:k + 3] = px
        return out

    def virtual_leds(self):
        """A fine grid over the same area as the real LEDs, numbered in a snake from the bottom."""
        real = self.real_leds()
        xs, ys = [l.xcm for l in real], [l.ycm for l in real]
        xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
        pitch = max(0.8, self.g["preview_pitch"])
        nx, ny = max(2, round((xmax - xmin) / pitch)), max(2, round((ymax - ymin) / pitch))
        leds, offsets, i = [], [], 0
        for row in range(ny):
            for col in (range(nx) if row % 2 == 0 else range(nx - 1, -1, -1)):
                leds.append(common.Led(i, (row + 0.5) / ny, (col + 0.5) / nx, xmin + (col + 0.5) / nx * (xmax - xmin),
                                       ymin + (row + 0.5) / ny * (ymax - ymin)))
                offsets.append(((ny - 1 - row) * nx + col) * 3)
                i += 1
        return leds, offsets, nx, ny

    def get_analyzer(self, ns):
        with self.lock:
            if self.analyzer is None:
                import audio
                self.analyzer = audio.Analyzer(getattr(ns, "device", None), getattr(ns, "gain", 1.0),
                                               getattr(ns, "low_latency", False)).start()
            return self.analyzer

    def make_render(self, deck, leds, ns, preview):
        eff = self.effects[deck.effect]
        if eff.error:
            raise RuntimeError(f"{eff.label}: {eff.error}")
        if preview:
            ns = copy.copy(ns)
            ns.leds = len(leds)
            if hasattr(ns, "demo"):
                ns.demo = True                              # games play themselves in the preview
        if deck.effect == "music":
            return eff.module.build(leds, ns, self.get_analyzer(ns))
        return eff.module.build(leds, ns)

    # -- live stream
    def render_real(self, ident):
        deck = self.decks[ident]
        inst = self.insts[ident]
        if inst is None or inst["version"] != deck.version or inst["gver"] != self.gver:
            ns = self.namespace(deck)
            inst = {"render": self.make_render(deck, self.real_leds(), ns, False), "version": deck.version,
                    "gver": self.gver, "t0": time.time()}
            self.insts[ident] = inst
            log.info("deck %s built: %s", ident, deck.effect)
        return inst["render"](time.time() - inst["t0"])

    DEAD = 10.0                                              # percent at each end of the fader where only one deck plays

    @property
    def live(self):
        """The deck that is heard most."""
        return "B" if self.mix() >= 0.5 else "A"

    def mix(self):
        """0 = only deck A ... 1 = only deck B. The first and last 10 % of the fader are all A / all B, the rest blends."""
        return max(0.0, min(1.0, (self.fader - self.DEAD) / (100 - 2 * self.DEAD)))

    def live_frame(self):
        anim = self.fade_anim                                # the Take button slides the fader over the crossfade time
        if anim:
            k = (time.time() - anim["t0"]) / max(0.001, anim["dur"])
            if k >= 1:
                self.fader, self.fade_anim = anim["to"], None
            else:
                self.fader = anim["from"] + (anim["to"] - anim["from"]) * k
        mix = self.mix()
        if mix <= 0:
            self.insts["B"] = None                           # the deck that is out starts again from the top next time
            return self.render_real("A")
        if mix >= 1:
            self.insts["A"] = None
            return self.render_real("B")
        a, b = self.render_real("A"), self.render_real("B")
        return bytearray(int(x + (y - x) * mix) for x, y in zip(a, b))

    def switch(self):
        """Slide the fader to the other end over the crossfade time."""
        target = 0.0 if self.fader >= 50 else 100.0
        dur = float(self.g["crossfade"])
        if dur <= 0:
            self.fader, self.fade_anim = target, None
        else:
            self.fade_anim = {"from": self.fader, "to": target, "t0": time.time(), "dur": dur}

    def limit_power(self, frame):
        """
        Dims the frame when it would draw more than power_limit percent of all LEDs white at full module
        brightness, the way WLED's current limiter does: dark effects run at full, bright ones get dimmed.
        """
        try:
            limit = float(self.g.get("power_limit", 0) or 0) / 100.0
        except (TypeError, ValueError):
            return frame
        if limit <= 0 or not frame:
            return frame
        share = sum(frame) / (len(frame) * 255.0) * (self.module_bri / 255.0)
        self.power_share = share
        if share <= limit:
            return frame
        k = limit / share
        return bytearray(int(v * k) for v in frame)

    def live_loop(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        seq, next_tick, win_start, win_n = 0, time.perf_counter(), time.perf_counter(), 0
        last_report, last_send_error, last_map_check = 0.0, 0.0, 0.0
        while not self.stop:
            fps = max(5, min(100, float(self.g["fps"])))
            frame = None
            if time.time() - last_map_check > 1.0:          # notices a reconstruct rewriting the map file
                last_map_check = time.time()
                try:
                    self.real_leds()
                except BaseException:
                    pass
            try:
                frame = self.live_frame()
                try:
                    frame = self.apply_overlay(frame)
                    self.overlay_error = ""
                except Exception as e:                      # a broken overlay must not stop the decks
                    if self.overlay_error != f"{type(e).__name__}: {e}":
                        log.error("overlay failed", exc_info=True)
                    self.overlay_error = f"{type(e).__name__}: {e}"
                    self.overlay_inst = None
                self.last_frame = frame
                self.live_error = ""
            except Exception as e:                          # a broken effect must not kill the stream
                if self.live_error != f"{type(e).__name__}: {e}":
                    log.error("live deck %s failed", self.live, exc_info=True)
                self.live_error = f"{type(e).__name__}: {e}"
                self.insts[self.live] = None
                time.sleep(0.5)
            if frame is not None and not self.blackout:
                try:
                    frame = common.fill_unmapped(bytearray(frame), self.missing_leds(), self.g["unmapped"],
                                                 float(self.g.get("unmapped_brightness", 0.3)), time.time(),
                                                 behind=bool(self.g.get("unmapped_behind", True)))
                except Exception:                           # never let the extra pattern stop the stream
                    log.error("unmapped LED pattern failed", exc_info=True)
            if frame is not None and not self.blackout:
                frame = self.limit_power(frame)
            if self.blackout:
                frame = bytearray(self.g["leds"] * 3)
            if frame is not None and self.g["stream"]:
                seq = seq % 15 + 1
                try:
                    common.send_frame(sock, self.g["host"], self.g["leds_per_module"], frame, seq)
                except OSError as e:
                    if time.time() - last_send_error > 10:
                        log.error("sending to %s failed: %r", self.g["host"], e)
                        last_send_error = time.time()
                win_n += 1
            now = time.perf_counter()
            if now - win_start >= 1.0:
                self.sent_fps, win_start, win_n = win_n, now, 0
            if time.time() - last_report >= 5:
                last_report = time.time()
                lit = sum(1 for k in range(0, len(frame or b""), 3) if frame[k] or frame[k + 1] or frame[k + 2])
                log.info("live %s: sending %s fps, frame %d LEDs, %d lit, brightest value %d, stream=%s blackout=%s error=%r",
                         self.live, self.sent_fps, len(frame or b"") // 3, lit, max(frame or b"\0"), self.g["stream"],
                         self.blackout, self.live_error)
            next_tick += 1 / fps
            delay = next_tick - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.25:
                next_tick = time.perf_counter()

    # -- previews
    def preview_loop(self, deck):
        inst = None
        while not self.stop:
            t_start = time.perf_counter()
            try:
                pitch = self.g["preview_pitch"]
                if inst is None or inst["version"] != deck.version or inst["gver"] != self.gver or inst["pitch"] != pitch:
                    leds, offsets, nx, ny = self.virtual_leds()
                    ns = self.namespace(deck)
                    ns.leds = len(leds)
                    inst = {"render": self.make_render(deck, leds, ns, True), "version": deck.version, "gver": self.gver,
                            "pitch": pitch, "t0": time.time(), "offsets": offsets, "nx": nx, "ny": ny}
                frame = inst["render"](time.time() - inst["t0"])
                img = bytearray(inst["nx"] * inst["ny"] * 3)
                for i, off in enumerate(inst["offsets"]):
                    img[off:off + 3] = frame[i * 3:i * 3 + 3]
                deck.preview = (inst["nx"], inst["ny"], bytes(img))
                deck.error = ""
            except Exception as e:
                deck.error = f"{type(e).__name__}: {e}"
                inst = None
                time.sleep(0.7)
            time.sleep(max(0.0, 0.1 - (time.perf_counter() - t_start)))

    def start(self):
        threading.Thread(target=self.live_loop, name="live", daemon=True).start()
        for deck in self.decks.values():
            threading.Thread(target=self.preview_loop, args=(deck,), name="preview-" + deck.id, daemon=True).start()


# ---------------------------------------------------------------- the ESP32
class Module:
    def __init__(self, g):
        self.g, self.status, self.stop = g, None, False
        self.statuses = []                                  # one per module, None where it did not answer
        self.last_summary, self.last_logged = None, 0.0

    def hosts(self):
        return common.parse_hosts(self.g["host"])

    @staticmethod
    def url(host, path, **params):
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        return f"http://{common.resolve(host)}{path}{q}"

    def poll_loop(self):
        while not self.stop:
            statuses = []
            for host in self.hosts():
                try:
                    with urllib.request.urlopen(self.url(host, "/status"), timeout=2) as r:
                        statuses.append(json.load(r))
                except Exception:
                    statuses.append(None)
            summary = [(h, s and (s.get("leds"), s.get("live"), s.get("rt_fps"), s.get("show_fps"), s.get("mode"))) for h, s in zip(self.hosts(), statuses)]
            if summary != self.last_summary or time.time() - self.last_logged > 30:
                log.info("modules (host, (leds, live, rx fps, show fps, mode)): %s", summary)
                self.last_summary, self.last_logged = summary, time.time()
            self.statuses = statuses
            self.status = next((s for s in statuses if s), None)      # the first module that answers
            time.sleep(1.0)

    def call(self, path, **params):
        """The same setting for every module."""
        self.call_each(path, lambda k: params)

    def call_each(self, path, params_for):
        """params_for(k) gives the settings for the k-th module."""
        def go(host, params):
            try:
                urllib.request.urlopen(self.url(host, path, **params), timeout=4).read()
            except Exception:
                pass
        for k, host in enumerate(self.hosts()):
            threading.Thread(target=go, args=(host, params_for(k)), daemon=True).start()


# ---------------------------------------------------------------- the window
class Crossfader:
    """A DJ crossfader: left is deck A, right is deck B, the middle blends. The first and last 10 % are all A / all B."""

    W, H, PAD = 224, 40, 14

    def __init__(self, parent, engine):
        self.engine = engine
        self.canvas = tk.Canvas(parent, width=self.W, height=self.H, bg=PANEL, highlightthickness=0, cursor="hand2")
        self.canvas.bind("<Button-1>", self.drag)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.draw()

    def drag(self, event):
        span = self.W - 2 * self.PAD
        self.engine.fader = max(0.0, min(100.0, (event.x - self.PAD) / span * 100))
        self.engine.fade_anim = None                         # a hand on the fader stops an automatic crossfade
        self.draw()

    def draw(self):
        c, span, x0 = self.canvas, self.W - 2 * self.PAD, self.PAD
        c.delete("all")
        dead = span * self.engine.DEAD / 100
        c.create_rectangle(x0, 16, x0 + span, 22, fill="#30343d", outline="")
        c.create_rectangle(x0, 16, x0 + dead, 22, fill=ACCENT, outline="")                  # all A
        c.create_rectangle(x0 + span - dead, 16, x0 + span, 22, fill="#f59e0b", outline="")   # all B
        c.create_text(x0, 4, text="A", fill=ACCENT, font=("Segoe UI", 9, "bold"), anchor="w")
        c.create_text(x0 + span, 4, text="B", fill="#f59e0b", font=("Segoe UI", 9, "bold"), anchor="e")
        c.create_text(x0 + span / 2, 4, text=f"{round(self.engine.mix() * 100)}% B", fill=FG, font=("Segoe UI", 9))
        x = x0 + span * self.engine.fader / 100
        c.create_rectangle(x - 7, 8, x + 7, 32, fill=FG, outline="#888")
        c.create_line(x, 10, x, 30, fill="#555")
        c.create_text(x0, 36, text="only A", fill=DIM, font=("Segoe UI", 7), anchor="w")
        c.create_text(x0 + span, 36, text="only B", fill=DIM, font=("Segoe UI", 7), anchor="e")


class DeckPanel:
    def __init__(self, app, parent, deck, preview=True):
        self.app, self.deck, self.timer, self.building = app, deck, None, False
        self.frame = tk.Frame(parent, bg=PANEL, highlightthickness=3, highlightbackground=PANEL)
        head = tk.Frame(self.frame, bg=PANEL)
        head.pack(fill="x", padx=8, pady=(8, 2))
        tk.Label(head, text="OVERLAY" if deck.id == "O" else f"DECK {deck.id}", bg=PANEL, fg=FG,
                 font=("Segoe UI", 13, "bold")).pack(side="left")
        self.badge = tk.Label(head, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 10, "bold"))
        self.badge.pack(side="right")
        self.combo = ttk.Combobox(self.frame, state="readonly", values=[e.label for e in app.effects.values()])
        self.combo.set(app.effects[deck.effect].label)
        self.combo.pack(fill="x", padx=8, pady=4)
        self.combo.bind("<<ComboboxSelected>>", self.effect_chosen)
        cols = tk.Frame(self.frame, bg=PANEL)
        cols.pack(fill="both", expand=True, padx=8, pady=4)
        left = tk.Frame(cols, bg=PANEL)
        left.pack(side="left", anchor="n")
        self.image = tk.Label(left, bg="black", width=PREVIEW_W, height=int(PREVIEW_W * 1.7))
        if preview:
            self.image.pack()
        self.image.configure(width=PREVIEW_W, height=int(PREVIEW_W * 1.7))
        self.error = tk.Label(left, text="", bg=PANEL, fg=LIVE, wraplength=PREVIEW_W, justify="left", font=("Segoe UI", 8))
        self.error.pack(fill="x")
        box = tk.Frame(cols, bg=PANEL)
        box.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.canvas = tk.Canvas(box, bg=PANEL, highlightthickness=0, width=FORM_W)
        bar = ttk.Scrollbar(box, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=PANEL)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", lambda ev: self.canvas.yview_scroll(-1 * (ev.delta // 120), "units")))
        self.photo = None
        self.shown_preview = None
        self.build_params()

    def effect_chosen(self, _event=None):
        label = self.combo.get()
        self.deck.effect = next(e.name for e in self.app.effects.values() if e.label == label)
        self.deck.version += 1
        self.build_params()
        self.app.save_later()

    def build_params(self):
        for w in self.inner.winfo_children():
            w.destroy()
        eff = self.app.effects[self.deck.effect]
        self.building = True
        if eff.error:
            tk.Label(self.inner, text=eff.error, bg=PANEL, fg=LIVE, wraplength=FORM_W - 20, justify="left").pack(anchor="w")
        for spec in eff.specs:
            value = self.deck.cur().get(spec["dest"], spec["default"])
            row = tk.Frame(self.inner, bg=PANEL)
            row.pack(fill="x", pady=(5, 0))
            if spec["kind"] == "bool":
                var = tk.BooleanVar(value=bool(value))
                ttk.Checkbutton(row, text=spec["label"], variable=var).pack(anchor="w")
            else:
                tk.Label(row, text=spec["label"], bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(anchor="w")
                var = tk.StringVar(value="" if value is None else str(value))
                if spec["kind"] == "choice":
                    ttk.Combobox(row, textvariable=var, values=spec["choices"], state="readonly").pack(fill="x")
                elif spec["kind"] in ("int", "float"):
                    base = abs(spec["default"]) if isinstance(spec["default"], (int, float)) and spec["default"] else 1.0
                    step = 1 if spec["kind"] == "int" else 10 ** (math.floor(math.log10(base)) - 1)
                    if self.app.g.get("touch"):
                        self.touch_row(row, var, spec["kind"])
                    else:
                        ttk.Spinbox(row, textvariable=var, from_=-1e6, to=1e6, increment=step).pack(fill="x")
                elif is_colour(spec):
                    line = tk.Frame(row, bg=PANEL)
                    line.pack(fill="x")
                    ColourPicker(line, var).button.pack(side="left", padx=(0, 6))
                    ttk.Entry(line, textvariable=var).pack(side="left", fill="x", expand=True)
                else:
                    ttk.Entry(row, textvariable=var).pack(fill="x")
            if spec["help"]:
                tk.Label(row, text=spec["help"], bg=PANEL, fg=DIM, wraplength=FORM_W - 24, justify="left",
                         font=("Segoe UI", 8)).pack(anchor="w")
            var.trace_add("write", lambda *_a, s=spec, v=var: self.changed(s, v))
        self.building = False
        self.canvas.yview_moveto(0)

    def touch_row(self, row, var, kind):
        """Big buttons for a touch screen: -1 -0.1 [value] +0.1 +1 (ints: -10 -1 [value] +1 +10)."""
        small, big = (1, 10) if kind == "int" else (0.1, 1)
        line = tk.Frame(row, bg=PANEL)
        line.pack(fill="x", pady=2)

        def bump(d):
            try:
                v = float(var.get() or 0) + d
            except ValueError:
                return
            var.set(str(int(round(v))) if kind == "int" else f"{round(v, 4):g}")

        def button(text, d):
            return tk.Button(line, text=text, command=lambda: bump(d), font=("Segoe UI", 13, "bold"), width=4,
                             bg="#3a3f4a", fg=FG, activebackground=ACCENT, activeforeground=FG, relief="flat", pady=6)
        button(f"-{big:g}", -big).pack(side="left", padx=1)
        button(f"-{small:g}", -small).pack(side="left", padx=1)
        button(f"+{big:g}", big).pack(side="right", padx=1)
        button(f"+{small:g}", small).pack(side="right", padx=1)
        tk.Entry(line, textvariable=var, font=("Segoe UI", 14), width=6, justify="center", bg="#30343d", fg=FG,
                 insertbackground=FG, relief="flat").pack(side="left", fill="both", expand=True, padx=3)

    def changed(self, spec, var):
        if self.building:
            return
        raw = var.get()
        try:
            if spec["kind"] == "bool":
                value = bool(raw)
            elif spec["kind"] in ("int", "float"):
                if str(raw).strip() == "":
                    value = None if spec["default"] is None else spec["default"]
                else:
                    value = int(float(raw)) if spec["kind"] == "int" else float(raw)
            else:
                value = raw if (raw != "" or spec["default"] is not None) else None
        except ValueError:
            return                                          # half-typed number: wait for the rest
        self.deck.cur()[spec["dest"]] = value
        if self.timer:
            self.app.root.after_cancel(self.timer)
        self.timer = self.app.root.after(250, self.apply)

    def apply(self):
        self.timer = None
        self.deck.version += 1
        self.app.save_later()

    def refresh(self, live, text="● LIVE"):
        self.badge.configure(text=text if live else "standby", fg=LIVE if live else DIM)
        self.frame.configure(highlightbackground=LIVE if live else PANEL)
        self.error.configure(text=self.deck.error)
        pv = self.deck.preview
        if pv is not None and pv is not self.shown_preview:
            self.shown_preview = pv
            nx, ny, data = pv
            h = int(PREVIEW_W * ny / nx)
            img = Image.frombytes("RGB", (nx, ny), data).resize((PREVIEW_W, h), Image.BICUBIC)
            self.photo = ImageTk.PhotoImage(img)
            self.image.configure(image=self.photo, width=PREVIEW_W, height=h)


class MapViewer:
    """Looks at the LEDs of a 3D map: turn it with the mouse, pick the mirror plane, choose where the effects look from.

    The picture has two modes. The 3D view (default) shows the whole map as it is, turns with the mouse (drag, wheel
    to zoom) and lets you click two LEDs to define the mirror line. "What the effects see" shows the flat picture
    from the viewpoint of the sliders, with the mirror folded in, which is what the decks draw on.
    """

    SLIDERS = [("Turn the map about x", "map_rotate_x", -180, 180), ("Turn the map about y", "map_rotate_y", -180, 180),
               ("Turn the map about z", "map_rotate_z", -180, 180), ("Look from: left - right", "view_azimuth", -180, 180),
               ("Look from: below - above", "view_elevation", -90, 90), ("Tilt the picture", "view_roll", -180, 180),
               ("Perspective: viewer distance (cm, 0 = none)", "view_distance", 0, 1500)]

    def __init__(self, app):
        self.app, self.rows, self.rows_path, self.photo = app, None, None, None
        self.vars, self.value_labels, self.step_timer = {}, {}, None
        self.size = min(560, app.root.winfo_screenheight() - 130)          # the picture shrinks on a small screen
        self.orbit = {"az": 30.0, "el": 15.0, "zoom": 1.0}              # how the 3D view is turned (not the effects' viewpoint)
        self.picks = list(app.g["mirror_leds"])                          # LED numbers picked for the mirror plane
        self.ground = []                                                 # LED numbers picked on the ground, to level the map
        self.shown = []                                                  # (x, y, LED number) on screen, for picking
        self.press = None
        self.win = tk.Toplevel(app.root)
        self.win.title("Map viewer")
        self.win.configure(bg=PANEL)
        self.picture = tk.Label(self.win, bg="black", cursor="fleur")
        self.picture.pack(side="left", padx=10, pady=10, anchor="n")
        self.picture.bind("<ButtonPress-1>", self.mouse_down)
        self.picture.bind("<B1-Motion>", self.mouse_drag)
        self.picture.bind("<ButtonRelease-1>", self.mouse_up)
        self.picture.bind("<MouseWheel>", self.mouse_wheel)
        holder = tk.Frame(self.win, bg=PANEL)                           # the controls scroll when the screen is too small
        holder.pack(side="left", fill="both", expand=True, padx=(0, 6), pady=10)
        canvas = tk.Canvas(holder, bg=PANEL, highlightthickness=0, width=350)
        bar = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        side = tk.Frame(canvas, bg=PANEL)
        side.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=side, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", lambda ev: canvas.yview_scroll(-1 * (ev.delta // 120), "units")))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        self.info = tk.Label(side, bg=PANEL, fg=DIM, justify="left", wraplength=320, font=("Segoe UI", 9))
        self.info.pack(anchor="w")

        self.lit = tk.BooleanVar(value=True)
        ttk.Checkbutton(side, text="Light the LEDs with the live deck (3D preview)", variable=self.lit).pack(anchor="w", pady=(8, 0))
        self.folded = tk.BooleanVar(value=False)
        ttk.Checkbutton(side, text="Show what the effects see (flat, mirror folded)", variable=self.folded,
                        command=self.redraw).pack(anchor="w", pady=(8, 0))

        self.section(side, "Mirror (a symmetric object, e.g. the tractor)")
        self.pick_mode = tk.BooleanVar(value=False)
        ttk.Checkbutton(side, text="Pick mode: click 2 LEDs in the 3D view", variable=self.pick_mode,
                        command=lambda: self.mode_picked(self.pick_mode)).pack(anchor="w")
        self.pick_text = tk.StringVar(value=", ".join(str(n) for n in self.picks))
        row = tk.Frame(side, bg=PANEL)
        row.pack(fill="x", pady=2)
        tk.Label(row, text="LED numbers", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        entry = ttk.Entry(row, textvariable=self.pick_text, width=18)
        entry.pack(side="left", padx=6)
        entry.bind("<Return>", lambda e: self.picks_typed())
        ttk.Button(row, text="Set", width=5, command=self.picks_typed).pack(side="left")
        self.readable = tk.BooleanVar(value=app.g["mirror_mode"] == "readable")
        ttk.Checkbutton(side, text="Text reads correctly from both sides", variable=self.readable,
                        command=self.mode_changed).pack(anchor="w")
        ttk.Button(side, text="No mirror", command=self.clear_picks).pack(anchor="w", pady=2)
        tk.Label(side, text="Pick two LEDs on the middle line of the object (e.g. along the tractor's centre), then turn the "
                            "plane about that line until it cuts the object in half. The side of the plane away from the "
                            "viewpoint copies the near side, so both sides show the same picture.",
                 bg=PANEL, fg=DIM, wraplength=320, justify="left", font=("Segoe UI", 8)).pack(anchor="w")
        tk.Label(side, text="Turn the plane about the line (degrees)", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))
        row = tk.Frame(side, bg=PANEL)
        row.pack(fill="x")
        self.vars["mirror_angle"] = tk.DoubleVar(value=app.g["mirror_angle"])
        angle_label = tk.Label(row, text=f"{app.g['mirror_angle']:.0f}", bg=PANEL, fg=FG, width=5)
        self.angle_label = angle_label
        self.step_button(row, "mirror_angle", -1, -180, 180, angle_label)
        angle = ttk.Scale(row, from_=-180, to=180, variable=self.vars["mirror_angle"], length=210,
                          command=lambda v: self.moved("mirror_angle", float(v), angle_label))
        angle.pack(side="left")
        angle.bind("<ButtonRelease-1>", lambda e: self.released())
        self.step_button(row, "mirror_angle", 1, -180, 180, angle_label)
        angle_label.pack(side="left", padx=4)

        self.section(side, "Stand the map upright")
        self.orient = tk.BooleanVar(value=app.g["map_orient"] == "auto")
        ttk.Checkbutton(side, text="Stand a flat sheet upright by itself (curtain)", variable=self.orient,
                        command=self.orient_changed).pack(anchor="w", pady=(2, 2))
        tk.Label(side, text="Not a flat sheet (a tractor)? Untick it and turn the map until the tractor stands "
                            "upright with its front towards you.", bg=PANEL, fg=DIM, wraplength=320, justify="left",
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.ground_mode = tk.BooleanVar(value=False)
        ttk.Checkbutton(side, text="Ground mode: click 3 LEDs that sit on the ground", variable=self.ground_mode,
                        command=lambda: self.mode_picked(self.ground_mode)).pack(anchor="w", pady=(4, 0))
        row = tk.Frame(side, bg=PANEL)
        row.pack(fill="x", pady=2)
        tk.Label(row, text="Ground LEDs", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self.ground_text = tk.StringVar(value="")
        entry = ttk.Entry(row, textvariable=self.ground_text, width=16)
        entry.pack(side="left", padx=6)
        entry.bind("<Return>", lambda e: self.ground_typed())
        ttk.Button(row, text="Level the map", command=self.level).pack(side="left")
        tk.Label(side, text="Pick 3 LEDs far apart at the bottom (e.g. near three wheels): the map turns so the "
                            "plane through them is level and the object stands on it. The front keeps its direction; "
                            "fine-tune with the sliders below.", bg=PANEL, fg=DIM, wraplength=320, justify="left",
                 font=("Segoe UI", 8)).pack(anchor="w")
        for label, key, lo, hi in self.SLIDERS:
            if key == "view_azimuth":
                self.section(side, "Where the effects look from")
                ttk.Button(side, text="From here: look like the 3D view now", command=self.from_here).pack(fill="x", pady=(2, 0))
                tk.Label(side, text="Turn the 3D view until the object looks the way the effects should draw on it, "
                                    "then press From here. The yellow eye in the 3D view shows where they look from.",
                         bg=PANEL, fg=DIM, wraplength=320, justify="left", font=("Segoe UI", 8)).pack(anchor="w")
            tk.Label(side, text=label, bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))
            row = tk.Frame(side, bg=PANEL)
            row.pack(fill="x")
            var = tk.DoubleVar(value=app.g[key])
            self.vars[key] = var
            value = tk.Label(row, text=f"{app.g[key]:.0f}", bg=PANEL, fg=FG, width=5)
            self.value_labels[key] = value
            step = 25 if key == "view_distance" else 1
            self.step_button(row, key, -step, lo, hi, value)
            scale = ttk.Scale(row, from_=lo, to=hi, variable=var, length=210,
                              command=lambda v, k=key, lab=value: self.moved(k, float(v), lab))
            scale.pack(side="left")
            scale.bind("<ButtonRelease-1>", lambda e: self.released())
            self.step_button(row, key, step, lo, hi, value)
            value.pack(side="left", padx=4)
        presets = tk.Frame(side, bg=PANEL)
        presets.pack(anchor="w", pady=8)
        for text, az, el in (("Front", 0, 0), ("Right", 90, 0), ("Back", 180, 0), ("Left", -90, 0), ("Top", 0, 90)):
            ttk.Button(presets, text=text, width=6, command=lambda a=az, e=el: self.preset(a, e)).pack(side="left", padx=2)
        ttk.Button(side, text="Reset everything", command=self.reset).pack(anchor="w")
        self.win.update_idletasks()
        canvas.configure(height=min(side.winfo_reqheight(), self.app.root.winfo_screenheight() - 110))
        self.redraw()
        self.win.after(100, self.animate)

    def animate(self):
        if not self.win.winfo_exists():
            return
        if self.lit.get() and not self.folded.get() and self.press is None:
            self.redraw()
        self.win.after(100, self.animate)

    @staticmethod
    def section(parent, text):
        tk.Frame(parent, bg="#3a3f4a", height=1).pack(fill="x", pady=(10, 4))
        tk.Label(parent, text=text, bg=PANEL, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w")

    # -- settings
    def preset(self, azimuth, elevation):
        for key, value in (("view_azimuth", azimuth), ("view_elevation", elevation)):
            self.vars[key].set(value)
            self.app.g[key] = float(value)
        self.released()

    def reset(self):
        for _label, key, _lo, _hi in self.SLIDERS:
            self.vars[key].set(0)
            self.app.g[key] = 0.0
        self.orient.set(True)
        self.app.g["map_orient"] = "auto"
        self.clear_picks()

    def mode_changed(self):
        self.app.g["mirror_mode"] = "readable" if self.readable.get() else "reflect"
        self.released()

    def orient_changed(self):
        snap = self.mirror_snapshot()
        self.app.g["map_orient"] = "auto" if self.orient.get() else "none"
        self.mirror_follow(snap)
        self.released()

    def moved(self, key, value, label):
        label.configure(text=f"{value:.0f}")
        snap = self.mirror_snapshot() if key.startswith("map_rotate") else None
        self.app.g[key] = value
        self.mirror_follow(snap)
        self.redraw()                                      # the picture follows the slider, the effects catch up on release

    def released(self):
        self.app.engine.gver += 1                          # the decks rebuild on the new view
        self.app.save_later()
        self.redraw()

    # -- step buttons and From here
    def step_button(self, row, key, delta, lo, hi, label):
        """A turn (or - / +) button next to a slider: one step a click, keeps going while held"""
        angle = key != "view_distance"
        text = ("\u27f3" if delta > 0 else "\u27f2") if angle else ("+" if delta > 0 else "\u2212")
        tk.Button(row, text=text, width=2, bg="#30343d", fg=FG, activebackground=ACCENT, activeforeground=FG,
                  relief="flat", font=("Segoe UI Symbol", 13, "bold"), repeatdelay=400, repeatinterval=60,
                  command=lambda: self.step(key, delta, lo, hi, label)).pack(side="left", padx=1)

    def step(self, key, delta, lo, hi, label):
        value = self.app.g[key] + delta
        if lo == -180 and hi == 180:                        # a full turn goes round
            value = (value + 180) % 360 - 180
        value = max(lo, min(hi, value))
        self.vars[key].set(value)
        self.moved(key, value, label)
        if self.step_timer:                                 # the decks rebuild once the clicking stops
            self.win.after_cancel(self.step_timer)
        self.step_timer = self.win.after(400, self.step_done)

    def step_done(self):
        self.step_timer = None
        self.released()

    def from_here(self):
        """The effects look at the object the way the 3D view shows it now"""
        az = (self.orbit["az"] + 180) % 360 - 180
        for key, value in (("view_azimuth", az), ("view_elevation", self.orbit["el"]), ("view_roll", 0.0)):
            self.app.g[key] = round(float(value), 1)
            self.vars[key].set(self.app.g[key])
        self.slider_labels_refresh()
        self.released()

    # -- the mirror stays on the object when the map turns
    def mirror_snapshot(self):
        """The oriented map before the map is turned, so the mirror plane can follow it (None without a mirror)"""
        g = self.app.g
        path = g["map"] or common.newest_map()
        if len(g["mirror_leds"]) != 2 or not common.is_3d_map(path):
            return None
        self.load_rows(path)
        return common.oriented_map(self.rows, view_from_globals(g))[:2]

    def mirror_follow(self, snap):
        """
        The mirror angle counts from "up" of the turned map, so turning the map would swing the plane across the
        object. This sets the angle that puts the plane back where it was on the object.
        """
        import numpy as np
        if snap is None:
            return
        g = self.app.g
        index, old = snap
        new = common.oriented_map(self.rows, view_from_globals(g))[1]
        a, b = old - old.mean(axis=0), new - new.mean(axis=0)
        u, _, vt = np.linalg.svd(a.T @ b)                   # the turn from the old map to the new one (Kabsch)
        d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
        turn = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
        try:
            _, _, normal = common.mirror_frame(old, index, tuple(g["mirror_leds"]), g["mirror_angle"])
            _, axis, base = common.mirror_frame(new, index, tuple(g["mirror_leds"]), 0.0)
        except SystemExit:
            return
        want = turn @ normal
        angle = float(np.degrees(np.arctan2(want @ np.cross(axis, base), want @ base)))
        if angle > 90:                                      # a plane is the same with its normal flipped
            angle -= 180
        elif angle < -90:
            angle += 180
        g["mirror_angle"] = angle
        self.vars["mirror_angle"].set(angle)
        self.angle_label.configure(text=f"{angle:.0f}")

    # -- levelling on three ground LEDs
    def mode_picked(self, which):
        """Mirror picking and ground picking share the mouse, so turning one on turns the other off"""
        if which.get():
            (self.ground_mode if which is self.pick_mode else self.pick_mode).set(False)
        self.redraw()

    def set_ground(self, leds):
        self.ground = list(leds)[:3]
        self.ground_text.set(", ".join(str(n) for n in self.ground))
        self.redraw()

    def ground_typed(self):
        try:
            leds = [int(v) for v in self.ground_text.get().replace(";", ",").split(",") if v.strip()]
        except ValueError:
            return
        self.set_ground(leds)

    def level(self):
        """Turns the map so the plane through the 3 ground LEDs is level (y up) and the rest of the object above it"""
        import numpy as np
        self.ground_typed()
        path = self.app.g["map"] or common.newest_map()
        if len(self.ground) != 3 or not common.is_3d_map(path):
            self.info.configure(text="Pick 3 ground LEDs of a 3D map first.")
            return
        self.load_rows(path)
        g = self.app.g
        index, points, _ = common.oriented_map(self.rows, view_from_globals(g))
        where = {int(i): k for k, i in enumerate(index)}
        missing = [n for n in self.ground if n not in where]
        if missing:
            self.info.configure(text=f"LED {', '.join(map(str, missing))} is not in the map, pick another one.")
            return
        a, b, c = (points[where[n]] for n in self.ground)
        normal = np.cross(b - a, c - a)
        if np.linalg.norm(normal) < 1e-6:
            self.info.configure(text="Those 3 LEDs lie on one line, pick them further apart.")
            return
        normal /= np.linalg.norm(normal)
        if (points.mean(axis=0) - a) @ normal < 0:          # the object stands above its ground
            normal = -normal
        up = np.array([0.0, 1.0, 0.0])
        axis, cos = np.cross(normal, up), float(normal @ up)
        sin = float(np.linalg.norm(axis))
        if sin < 1e-9:
            fix = np.eye(3) if cos > 0 else np.diag([1.0, -1.0, -1.0])
        else:                                               # the smallest turn taking the normal to up (Rodrigues)
            k = axis / sin
            kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
            fix = np.eye(3) + sin * kx + (1 - cos) * kx @ kx
        total = fix @ common._rotation(g["map_rotate_x"], g["map_rotate_y"], g["map_rotate_z"])
        snap = self.mirror_snapshot()
        # back to angles about x, then y, then z (total = Rz Ry Rx)
        ry = np.degrees(np.arcsin(-max(-1.0, min(1.0, total[2, 0]))))
        rx = np.degrees(np.arctan2(total[2, 1], total[2, 2]))
        rz = np.degrees(np.arctan2(total[1, 0], total[0, 0]))
        for key, value in (("map_rotate_x", rx), ("map_rotate_y", ry), ("map_rotate_z", rz)):
            g[key] = round(float(value), 1)
            self.vars[key].set(g[key])
        self.mirror_follow(snap)
        self.slider_labels_refresh()
        self.ground_mode.set(False)
        self.released()
        self.info.configure(text=f"Levelled on LEDs {', '.join(map(str, self.ground))}: turned x {g['map_rotate_x']:.1f}, "
                                 f"y {g['map_rotate_y']:.1f}, z {g['map_rotate_z']:.1f} degrees.")

    def slider_labels_refresh(self):
        for key, label in self.value_labels.items():
            label.configure(text=f"{self.app.g[key]:.0f}")

    # -- the mirror plane
    def set_picks(self, picks):
        self.picks = list(picks)
        self.pick_text.set(", ".join(str(n) for n in self.picks))
        if len(self.picks) == 2 or not self.picks:         # the effects only see a finished line
            self.app.g["mirror_leds"] = list(self.picks)
            self.released()
        else:
            self.redraw()

    def picks_typed(self):
        try:
            picks = [int(v) for v in self.pick_text.get().replace(";", ",").split(",") if v.strip()]
        except ValueError:
            return
        self.set_picks(picks[:2])

    def clear_picks(self):
        self.vars["mirror_angle"].set(0)
        self.app.g["mirror_angle"] = 0.0
        self.set_picks([])

    # -- the mouse
    def mouse_down(self, event):
        self.press = (event.x, event.y, event.x, event.y)

    def mouse_drag(self, event):
        if self.press is None or self.folded.get():
            return
        x0, y0, x, y = self.press
        self.orbit["az"] -= (event.x - x) * 0.5
        self.orbit["el"] = max(-89.0, min(89.0, self.orbit["el"] + (event.y - y) * 0.5))
        self.press = (x0, y0, event.x, event.y)
        self.redraw()

    def mouse_up(self, event):
        if self.press is None:
            return
        x0, y0 = self.press[:2]
        self.press = None
        picking = self.pick_mode.get() or self.ground_mode.get()
        if abs(event.x - x0) > 4 or abs(event.y - y0) > 4 or not picking or self.folded.get():
            return                                          # it was a drag, or picking is off
        near = [(math.hypot(x - event.x, y - event.y), n) for x, y, n in self.shown]
        near = [c for c in near if c[0] <= 12]
        if near and self.ground_mode.get():
            led = min(near)[1]
            leds = self.ground if len(self.ground) < 3 else []
            if led not in leds:
                self.set_ground(leds + [led])
        elif near:
            led = min(near)[1]
            picks = self.picks if len(self.picks) < 2 else []
            if led not in picks:
                self.set_picks(picks + [led])

    def mouse_wheel(self, event):
        self.orbit["zoom"] = max(0.3, min(6.0, self.orbit["zoom"] * (1.1 if event.delta > 0 else 1 / 1.1)))
        self.redraw()

    # -- drawing
    def load_rows(self, path):
        if self.rows_path != path:
            with open(path, newline="") as f:
                self.rows, self.rows_path = list(csv.DictReader(f)), path

    def dot_colour(self, number, top, near):
        import colorsys
        return tuple(int(255 * c * near) for c in colorsys.hsv_to_rgb(0.85 * number / max(top, 1), 0.85, 1.0))

    def redraw(self):
        from PIL import ImageDraw
        g, size = self.app.g, self.size
        path = g["map"] or common.newest_map()
        image = Image.new("RGB", (size, size), (20, 22, 27))
        draw = ImageDraw.Draw(image)
        self.shown = []
        if not common.is_3d_map(path):
            draw.text((20, 20), "This is a flat map, there is no viewpoint to set.\nChoose a MariMapper 3D map\n"
                                "(the file with x, y, z columns).", fill=(232, 232, 232))
            self.info.configure(text=os.path.basename(path))
        else:
            self.load_rows(path)
            if self.folded.get():
                self.draw_folded(draw, path)
            else:
                image = self.draw_3d(image, path)
        self.photo = ImageTk.PhotoImage(image)
        self.picture.configure(image=self.photo)

    def draw_folded(self, draw, path):
        import numpy as np
        g, size = self.app.g, self.size
        view = view_from_globals(g)
        pts = common.map_3d_to_view(self.rows, view)
        xs = np.array([p[1] for p in pts])
        if g["flip_x"]:                                      # the same left-right mirror the effects get
            xs = xs.min() + xs.max() - xs
        ys = np.array([p[2] for p in pts])
        depth = np.array([p[3] for p in pts])
        span = max(xs.max() - xs.min(), ys.max() - ys.min(), 1e-6)
        scale = (size - 120) / span
        ox = (size - (xs.max() - xs.min()) * scale) / 2 - xs.min() * scale
        oy = (size + (ys.max() - ys.min()) * scale) / 2 + ys.min() * scale
        span_d = max(depth.max() - depth.min(), 1e-6)
        top = max(p[0] for p in pts)
        for k in np.argsort(depth):                         # far dots first
            near = 0.45 + 0.55 * (depth[k] - depth.min()) / span_d
            px, py = xs[k] * scale + ox, oy - ys[k] * scale
            draw.ellipse([px - 4, py - 4, px + 4, py + 4], fill=self.dot_colour(pts[k][0], top, near))
        self.draw_axes(draw, view)
        mirror = f" The mirror ({', '.join(str(n) for n in view.mirror)}) is folded in: the far side copies the near side." if view.mirror else ""
        self.info.configure(text=f"{os.path.basename(path)}\n{len(pts)} LEDs, the picture is {xs.max() - xs.min():.0f} x "
                                 f"{ys.max() - ys.min():.0f} cm. This is what the decks draw on.{mirror}")

    def draw_axes(self, draw, view):
        import numpy as np
        ax, ay, _ = common.project_3d(np.eye(3) * 1.0, view)
        size = self.size
        for k, (name, col) in enumerate((("x right", (255, 90, 90)), ("y up", (90, 255, 120)), ("z front", (110, 160, 255)))):
            end = (60 + ax[k] * 40, size - 60 - ay[k] * 40)
            draw.line([(60, size - 60), end], fill=col, width=2)
            draw.text((end[0] + 4, end[1] - 6), name, fill=col)

    def draw_3d(self, image, path):
        import numpy as np
        from PIL import ImageDraw
        g, size = self.app.g, self.size
        view = view_from_globals(g)
        index, points, _ = common.oriented_map(self.rows, view)          # upright, not folded and not yet viewed from anywhere
        centre = (points.min(axis=0) + points.max(axis=0)) / 2
        extent = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0))) or 1.0
        cam = common.View("none", 0, 0, 0, self.orbit["az"], self.orbit["el"], 0, extent * 2.5)   # perspective, so it is really 3D
        plane = None
        extra = []                                                       # corners of the plane, to be projected with the LEDs
        if len(self.picks) == 2:
            try:
                a, normal = common.mirror_plane(points, index, tuple(self.picks), g["mirror_angle"])
                where = {int(i): k for k, i in enumerate(index)}
                p, q = points[where[self.picks[0]]], points[where[self.picks[1]]]
                u = (q - p) / np.linalg.norm(q - p)                      # along the line, which lies in the plane
                v = np.cross(normal, u)
                half = extent * 0.5
                middle = (p + q) / 2
                plane = [middle + u * s * half + v * t * half for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                extra = plane
            except SystemExit as e:
                self.info.configure(text=str(e))
        eye = centre + common.view_axes(view)[0] * extent * 0.6            # where the effects look from
        extra = list(extra) + [eye]
        everything = np.vstack([points - centre] + [np.array(extra) - centre])
        x, y, depth = common.project_3d(everything, cam)
        scale = (size - 100) / extent * self.orbit["zoom"]
        sx, sy = size / 2 + x * scale, size / 2 - y * scale
        n = len(points)
        top = int(index.max())
        near_all = (depth[:n] - depth[:n].min()) / max(depth[:n].max() - depth[:n].min(), 1e-6)
        frame = self.app.engine.last_frame if self.lit.get() else None
        image = image.convert("RGBA")
        if plane is not None:                                            # the plane, as a see-through sheet behind the LEDs
            layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).polygon([(sx[n + k], sy[n + k]) for k in range(4)], fill=(255, 190, 0, 55), outline=(255, 190, 0, 230))
            image = Image.alpha_composite(image, layer)
        draw = ImageDraw.Draw(image)
        order = np.argsort(depth[:n])                                    # far dots first
        by_number = {int(index[k]): k for k in range(n)}
        for k in order:
            number = int(index[k])
            px, py, near = sx[k], sy[k], near_all[k]
            r = 2.2 + 3.2 * near
            self.shown.append((px, py, number))
            fill = self.dot_colour(number, top, 0.35 + 0.65 * near)
            if frame is not None:                                        # the real colour of this LED right now
                rgb = tuple(frame[number * 3:number * 3 + 3]) if number * 3 + 3 <= len(frame) else (0, 0, 0)
                fill = tuple(min(255, 28 + int(c * (0.5 + 0.5 * near))) for c in rgb)
            draw.ellipse([px - r, py - r, px + r, py + r], fill=fill)
        for slot, number in enumerate(self.picks):                       # picked LEDs ring and label
            k = by_number.get(number)
            if k is not None:
                draw.ellipse([sx[k] - 9, sy[k] - 9, sx[k] + 9, sy[k] + 9], outline=(255, 190, 0), width=2)
                draw.text((sx[k] + 11, sy[k] - 6), f"{slot + 1}: LED {number}", fill=(255, 190, 0))
        ek = n + len(extra) - 1
        draw.line([(size / 2, size / 2), (sx[ek], sy[ek])], fill=(255, 240, 120), width=2)
        draw.ellipse([sx[ek] - 7, sy[ek] - 4, sx[ek] + 7, sy[ek] + 4], outline=(255, 240, 120), width=2)
        draw.ellipse([sx[ek] - 2, sy[ek] - 2, sx[ek] + 2, sy[ek] + 2], fill=(255, 240, 120))
        draw.text((sx[ek] + 10, sy[ek] - 6), "effects look from here", fill=(255, 240, 120))
        for slot, number in enumerate(self.ground):                      # ground LEDs: cyan rings and a triangle
            k = by_number.get(number)
            if k is not None:
                draw.ellipse([sx[k] - 9, sy[k] - 9, sx[k] + 9, sy[k] + 9], outline=(90, 220, 255), width=2)
                draw.text((sx[k] + 11, sy[k] - 6), f"G{slot + 1}: LED {number}", fill=(90, 220, 255))
        corners = [(sx[by_number[n]], sy[by_number[n]]) for n in self.ground if n in by_number]
        if len(corners) == 3:
            draw.polygon(corners, outline=(90, 220, 255))
        self.draw_axes(draw, common.View("none", 0, 0, 0, self.orbit["az"], self.orbit["el"], 0, 0))
        mode = ("Pick mode is ON: click two LEDs on the middle line." if self.pick_mode.get() else
                "Ground mode is ON: click three LEDs on the ground, then Level the map." if self.ground_mode.get() else
                "Drag to turn, wheel to zoom.")
        planes = f" Mirror plane through the line between LEDs {' and '.join(str(n) for n in self.picks)}, turned {g['mirror_angle']:.0f} degrees." if plane is not None else ""
        self.info.configure(text=f"{os.path.basename(path)}\n{n} LEDs, {extent:.0f} cm across. {mode}{planes} Colours follow the "
                                 f"LED numbers (red to violet), bigger dots are nearer.")
        return image.convert("RGB")


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("XMasTractor light show")
        self.root.configure(bg=BG)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()      # fit small / scaled screens
        self.root.geometry(f"{min(1560, sw - 16)}x{min(980, sh - 90)}+8+8")
        self.root.minsize(1100, 700)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=PANEL, foreground=FG, fieldbackground="#30343d", bordercolor="#3a3f4a")
        style.map("TCombobox", fieldbackground=[("readonly", "#30343d")], foreground=[("readonly", FG)],
                  selectbackground=[("readonly", "#30343d")], selectforeground=[("readonly", FG)])
        style.configure("TCombobox", arrowcolor=FG, background="#3a3f4a")
        style.configure("TSpinbox", arrowcolor=FG, background="#3a3f4a", foreground=FG)
        style.configure("Horizontal.TScale", background=PANEL, troughcolor="#30343d")
        self.root.option_add("*TCombobox*Listbox.background", "#30343d")
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        style.configure("TCheckbutton", background=PANEL, foreground=FG)
        style.map("TCheckbutton", background=[("active", PANEL)])
        style.configure("Big.TButton", font=("Segoe UI", 13, "bold"), padding=10)
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background="#30343d", foreground=FG, padding=(10, 6), font=("Segoe UI", 11))
        style.configure("Mid.TButton", font=("Segoe UI", 11), padding=(8, 6))
        style.configure("Mid.TCheckbutton", font=("Segoe UI", 11), indicatorsize=18, padding=(0, 4), wraplength=MID_W - 60)
        style.configure("Sign.TButton", font=("Segoe UI", 16, "bold"), padding=(4, 0))
        style.map("Mid.TCheckbutton", background=[("active", PANEL)])
        style.configure("Mid.Horizontal.TScale", background=PANEL, troughcolor="#30343d", sliderlength=34,
                        sliderthickness=26, troughrelief="flat")
        style.configure("Mid.TCombobox", padding=5, arrowsize=18)
        style.configure("Mid.Treeview", background="#30343d", fieldbackground="#30343d", foreground=FG,
                        rowheight=30, font=("Segoe UI", 11), borderwidth=0)
        style.map("Mid.Treeview", background=[("selected", ACCENT)], foreground=[("selected", FG)])
        style.configure("Mid.Treeview.Heading", background="#3a3f4a", foreground=FG, font=("Segoe UI", 10, "bold"),
                        relief="flat")
        self.root.option_add("*TCombobox*Listbox.font", ("Segoe UI", 11))
        style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", FG)])
        state = self.load_state()
        self.root.report_callback_exception = lambda *exc: log.error("error in the window", exc_info=exc)
        self.g = default_globals()
        self.g.update(state.get("g", {}))
        if len(self.g["mirror_leds"]) != 2:                 # an older version took three LEDs: that plane is gone
            self.g["mirror_leds"] = []
        self.effects = {name: Effect(label, name) for label, name in EFFECTS if name not in HIDDEN_EFFECTS}
        decks = {}
        for ident, default in (("A", "sweep"), ("B", "snow")):
            d = state.get("decks", {}).get(ident, {})
            effect = d.get("effect", default)
            decks[ident] = Deck(ident, effect if effect in self.effects else default, d.get("values", {}))
        self.engine = Engine(decks, self.g, self.effects)
        o = state.get("overlay", {})
        o_effect = o.get("effect", "flag_hu")
        self.engine.overlay = Deck("O", o_effect if o_effect in self.effects else "flag_hu", o.get("values", {}))
        self.overlay_window, self.overlay_panel = None, None
        self.module = Module(self.g)
        self.save_timer = None
        self.viewer = None
        self.synced = False
        self.vars = {}
        self.build_ui(decks)
        self.engine.start()
        threading.Thread(target=self.module.poll_loop, daemon=True).start()
        self.root.bind_all("<KeyPress>", self.on_key)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.remote_queue = queue.Queue()
        try:
            import remote
            url = remote.start(self, int(self.g.get("remote_port", 8080)))
            self.remote_label.configure(text=f"Phone remote: {url}")
            log.info("phone remote at %s", url)
        except Exception as e:
            log.error("phone remote did not start", exc_info=True)
            self.remote_label.configure(text=f"Phone remote off: {e}", fg=LIVE)
        self.root.after(150, self.tick)

    # -- persistence
    def load_state(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save_later(self):
        if self.save_timer:
            self.root.after_cancel(self.save_timer)
        self.save_timer = self.root.after(800, self.save_now)

    def save_now(self):
        self.save_timer = None
        data = {"g": self.g, "decks": {i: {"effect": d.effect, "values": d.values} for i, d in self.engine.decks.items()}}
        ov = self.engine.overlay
        data["overlay"] = {"effect": ov.effect, "values": ov.values}
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
        except OSError:
            pass

    # -- layout
    def build_ui(self, decks):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=10, pady=(8, 2))
        self.status = tk.Label(top, text="connecting...", bg=BG, fg=DIM, anchor="w", font=("Segoe UI", 10))
        self.status.pack(side="left", fill="x", expand=True)
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=10, pady=6)
        body.columnconfigure(0, weight=1, uniform="deck")
        body.columnconfigure(2, weight=1, uniform="deck")
        body.rowconfigure(0, weight=1)
        self.panels = {}
        self.panels["A"] = DeckPanel(self, body, decks["A"])
        self.panels["A"].frame.grid(row=0, column=0, sticky="nsew")
        self.build_middle(body).grid(row=0, column=1, sticky="ns", padx=10)
        self.panels["B"] = DeckPanel(self, body, decks["B"])
        self.panels["B"].frame.grid(row=0, column=2, sticky="nsew")
        self.hint = tk.Label(self.root, bg=BG, fg=DIM, font=("Segoe UI", 9),
                             text="Games on the live deck take their keys from this window (arrows, Space, Z, P, R) - "
                                  "click anywhere outside a text box first.")
        self.hint.pack(fill="x", padx=10, pady=(0, 6))

    def add_var(self, key, var):
        self.vars[key] = var
        return var

    def build_middle(self, parent):
        outer = tk.Frame(parent, bg=PANEL, width=MID_W)
        outer.pack_propagate(False)
        tabs = ttk.Notebook(outer)
        tabs.pack(fill="both", expand=True)
        mid = tk.Frame(tabs, bg=PANEL)                      # the show: mixer, brightness, power, overlay
        mod = tk.Frame(tabs, bg=PANEL)                      # the ESP32 modules
        look = tk.Frame(tabs, bg=PANEL)                     # the map and how it looks
        tabs.add(mid, text="Mixer")
        tabs.add(mod, text="Module")
        tabs.add(look, text="Map and look")
        tk.Label(mid, text="DJ MIXER", bg=PANEL, fg=FG, font=("Segoe UI", 10, "bold")).pack(pady=(10, 0))
        self.crossfader = Crossfader(mid, self.engine)
        self.crossfader.canvas.pack(pady=(2, 0))
        self.take = ttk.Button(mid, text="Take B live  >", style="Big.TButton", command=self.take_live)
        self.take.pack(fill="x", padx=10, pady=(8, 4))
        self.fade_label = tk.Label(mid, bg=PANEL, fg=DIM, font=("Segoe UI", 9))
        self.fade_label.pack()
        fade = tk.DoubleVar(value=self.g["crossfade"])
        ttk.Scale(mid, from_=0, to=5, variable=fade, command=lambda v: self.set_g("crossfade", round(float(v), 1))).pack(fill="x", padx=14)
        self.fade_var = fade
        self.stream_var = tk.BooleanVar(value=self.g["stream"])
        ttk.Checkbutton(mid, text="Stream to the module", variable=self.stream_var,
                        command=lambda: self.set_g("stream", self.stream_var.get())).pack(anchor="w", padx=12, pady=(8, 0))
        self.black_btn = ttk.Button(mid, text="Blackout", command=self.toggle_blackout)
        self.black_btn.pack(fill="x", padx=10, pady=6)
        brow = tk.Frame(mid, bg=PANEL)
        brow.pack(fill="x", padx=12)
        tk.Label(brow, text="Brightness", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self.bri_label = tk.Label(brow, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 9))
        self.bri_label.pack(side="right")
        brow2 = tk.Frame(mid, bg=PANEL)
        brow2.pack(fill="x", padx=10)
        ttk.Button(brow2, text="\u2212", width=3, style="Sign.TButton", command=lambda: self.bump_bri(-BRI_STEP)).pack(side="left")
        self.bri = tk.IntVar(value=80)
        self.bri.trace_add("write", lambda *_: self.bri_label.configure(text=f"{round(self.bri.get() / 2.55)}%"))
        scale = ttk.Scale(brow2, from_=1, to=255, variable=self.bri)
        scale.pack(side="left", fill="x", expand=True, padx=4)
        scale.bind("<ButtonRelease-1>", lambda e: self.module.call("/set", bri=int(self.bri.get())))
        ttk.Button(brow2, text="+", width=3, style="Sign.TButton", command=lambda: self.bump_bri(BRI_STEP)).pack(side="left")
        self.bri.set(80)
        self.touch_var = tk.BooleanVar(value=bool(self.g.get("touch")))
        ttk.Checkbutton(mid, text="Touch mode (big +/- buttons)", variable=self.touch_var,
                        command=self.touch_changed).pack(anchor="w", padx=12)
        self.entry_row(mid, "Power limit (% of all white, 0 = off)", "power_limit", float, live=True)
        self.power_label = tk.Label(mid, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 8))
        self.power_label.pack(anchor="w", padx=12)
        self.remote_label = tk.Label(mid, text="", bg=PANEL, fg=ACCENT, font=("Segoe UI", 9, "bold"), wraplength=230, justify="left")
        self.remote_label.pack(anchor="w", padx=12, pady=(2, 0))
        self.section(mid, "Overlay")
        row = tk.Frame(mid, bg=PANEL)
        row.pack(fill="x", padx=12)
        self.overlay_var = tk.BooleanVar(value=bool(self.g.get("overlay_on")))
        ttk.Checkbutton(row, text="Overlay on", variable=self.overlay_var,
                        command=lambda: self.set_g("overlay_on", self.overlay_var.get())).pack(side="left")
        ttk.Button(row, text="Settings...", command=self.open_overlay).pack(side="right")
        self.overlay_label = tk.Label(mid, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 8), wraplength=230,
                                      justify="left")
        self.overlay_label.pack(anchor="w", padx=12)
        mid = mod
        self.section(mid, "ESP32 modules")
        self.build_module_table(mid)
        tk.Label(mid, text="LED colour order", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(anchor="w", padx=12)
        self.order = ttk.Combobox(mid, values=ORDERS, state="readonly")
        self.order.pack(fill="x", padx=12)
        self.order.bind("<<ComboboxSelected>>", lambda e: self.module.call("/set", order=self.order.get()))
        self.skipboot = tk.BooleanVar()
        ttk.Checkbutton(mid, text="Skip the boot light show", variable=self.skipboot,
                        command=lambda: self.module.call("/set", skipboot=int(self.skipboot.get()))).pack(anchor="w", padx=12, pady=4)
        row = tk.Frame(mid, bg=PANEL)
        row.pack(fill="x", padx=12)
        tk.Label(row, text="LEDs in total", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self.led_count = tk.StringVar(value=str(self.g["leds"]))
        ttk.Entry(row, textvariable=self.led_count, width=6).pack(side="left", padx=6)
        ttk.Button(row, text="Apply", width=6, command=self.apply_leds).pack(side="left")
        mid = look
        self.section(mid, "Map and look")
        self.map_var = tk.StringVar(value=self.g["map"] or "(newest curtain map)")
        tk.Label(mid, textvariable=self.map_var, bg=PANEL, fg=DIM, font=("Segoe UI", 8), wraplength=220, justify="left").pack(anchor="w", padx=12)
        ttk.Button(mid, text="Choose map file...", command=self.choose_map).pack(fill="x", padx=12, pady=2)
        ttk.Button(mid, text="3D map view...", command=self.open_map_viewer).pack(fill="x", padx=12, pady=2)
        self.flipx = tk.BooleanVar(value=self.g["flip_x"])
        ttk.Checkbutton(mid, text="Mirror left-right", variable=self.flipx,
                        command=lambda: self.set_g("flip_x", self.flipx.get(), rebuild=True)).pack(anchor="w", padx=12, pady=2)
        self.entry_row(mid, "Skip first LEDs", "skip_first", int)
        self.entry_row(mid, "Skip last LEDs", "skip_last", int)
        self.entry_row(mid, "Background", "background", str, colour=True)
        self.entry_row(mid, "Background brightness", "bg_brightness", float)
        tk.Label(mid, text="LEDs missing from the map", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(anchor="w", padx=12)
        self.unmapped = ttk.Combobox(mid, values=list(common.UNMAPPED_MODES), state="readonly")
        self.unmapped.set(self.g.get("unmapped", "off"))
        self.unmapped.pack(fill="x", padx=12)
        self.unmapped.bind("<<ComboboxSelected>>", lambda e: self.set_g("unmapped", self.unmapped.get()))
        self.entry_row(mid, "Their brightness (0-1)", "unmapped_brightness", float, live=True)
        self.behind = tk.BooleanVar(value=self.g.get("unmapped_behind", True))
        ttk.Checkbutton(mid, text="Also behind the effects (no LED goes dark)", variable=self.behind,
                        command=lambda: self.set_g("unmapped_behind", self.behind.get())).pack(anchor="w", padx=12, pady=2)
        self.entry_row(mid, "Frames per second", "fps", int, live=True)
        self.entry_row(mid, "Preview pixel size (cm)", "preview_pitch", float, live=True)
        self.enlarge(outer)
        return outer

    def enlarge(self, widget):
        """Makes everything in the middle column bigger and easier to touch: fonts, buttons, ticks, sliders, fields"""
        for child in widget.winfo_children():
            kind = child.winfo_class()
            try:
                if kind == "TButton" and not child.cget("style"):
                    child.configure(style="Mid.TButton")
                elif kind == "TCheckbutton":
                    child.configure(style="Mid.TCheckbutton")
                elif kind == "TScale":
                    child.configure(style="Mid.Horizontal.TScale")
                elif kind == "TCombobox":
                    child.configure(style="Mid.TCombobox", font=("Segoe UI", 11))
                elif kind in ("TEntry", "TSpinbox"):
                    child.configure(font=("Segoe UI", 11))
                elif kind == "Label":
                    f = tkfont.Font(font=child.cget("font")).actual()
                    if 0 < f["size"] <= 10:                 # small text grows, the big headings stay
                        child.configure(font=("Segoe UI", f["size"] + 2) + (("bold",) if f["weight"] == "bold" else ()))
                    if int(child.cget("wraplength") or 0):
                        child.configure(wraplength=MID_W - 30)
                elif kind == "Button":                      # the colour swatches
                    child.configure(width=4, height=1, font=("Segoe UI", 11))
            except tk.TclError:
                pass
            self.enlarge(child)

    # -- the table of modules: address and LED count of each, in the order their LEDs follow each other
    def module_list(self):
        """[(address, LEDs), ...] from the settings"""
        hosts = common.parse_hosts(self.g["host"])
        try:
            counts = common.module_counts(self.g["leds_per_module"], len(hosts))
        except ValueError:
            counts = [0] * len(hosts)
        return list(zip(hosts, counts))

    def save_module_list(self, modules):
        self.set_g("host", ",".join(h for h, _ in modules))
        if modules:
            self.set_g("leds_per_module", common.parse_per_module(",".join(str(n) for _, n in modules)))
        self.fill_module_table()

    def build_module_table(self, parent):
        box = tk.Frame(parent, bg=PANEL)
        box.pack(fill="x", padx=10, pady=(2, 0))
        cols = {"n": ("#", 26), "host": ("Address", 128), "leds": ("LEDs", 50), "range": ("LED numbers", 86), "ok": ("", 22)}
        self.mod_table = ttk.Treeview(box, columns=list(cols), show="headings", height=5, style="Mid.Treeview",
                                      selectmode="browse")
        for key, (title, width) in cols.items():
            self.mod_table.heading(key, text=title)
            self.mod_table.column(key, width=width, stretch=key == "host", anchor="w" if key == "host" else "center")
        self.mod_table.pack(fill="x")
        self.mod_table.tag_configure("off", foreground=DIM)
        self.mod_table.bind("<<TreeviewSelect>>", self.module_picked)
        form = tk.Frame(parent, bg=PANEL)
        form.pack(fill="x", padx=10, pady=(6, 0))
        tk.Label(form, text="Address", bg=PANEL, fg=FG, font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w")
        tk.Label(form, text="LEDs", bg=PANEL, fg=FG, font=("Segoe UI", 9)).grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.mod_host, self.mod_leds = tk.StringVar(), tk.StringVar()
        ttk.Entry(form, textvariable=self.mod_host).grid(row=1, column=0, sticky="ew")
        ttk.Entry(form, textvariable=self.mod_leds, width=6).grid(row=1, column=1, sticky="ew", padx=(6, 0))
        form.columnconfigure(0, weight=1)
        buttons = tk.Frame(parent, bg=PANEL)
        buttons.pack(fill="x", padx=10, pady=(4, 0))
        for text, command in (("Add", self.module_add), ("Update", self.module_update), ("Remove", self.module_remove),
                              ("\u25b2", lambda: self.module_move(-1)), ("\u25bc", lambda: self.module_move(1))):
            ttk.Button(buttons, text=text, style="Mid.TButton", width=6 if len(text) > 1 else 3,
                       command=command).pack(side="left", expand=True, fill="x", padx=1)
        self.mod_note = tk.Label(parent, text="", bg=PANEL, fg=DIM, font=("Segoe UI", 8), wraplength=230, justify="left")
        self.mod_note.pack(anchor="w", padx=12, pady=(2, 0))
        self.mod_shown = None
        self.fill_module_table()

    def fill_module_table(self):
        """The rows, with each module's LED numbers and whether it answers; redrawn only when something changed"""
        modules = self.module_list()
        statuses = list(self.module.statuses) if hasattr(self, "module") else []
        rows, first = [], 0
        for k, (host, count) in enumerate(modules):
            last = min(first + count, self.g["leds"]) - 1
            span = f"{first}-{last}" if last >= first else "-"
            answers = k < len(statuses) and statuses[k] is not None
            rows.append((k + 1, host.replace(".local", ""), count, span, "\u2713" if answers else "\u2715"))
            first += count
        shown = (tuple(rows), tuple(self.mod_table.selection()))
        if shown == self.mod_shown:
            return
        picked = self.mod_table.selection()
        self.mod_table.delete(*self.mod_table.get_children())
        for row in rows:
            self.mod_table.insert("", "end", iid=str(row[0] - 1), values=row, tags=() if row[4] == "\u2713" else ("off",))
        for iid in picked:
            if self.mod_table.exists(iid):
                self.mod_table.selection_set(iid)
        self.mod_table.configure(height=max(3, min(8, len(rows))))
        room = sum(n for _, n in modules)
        note = f"{len(modules)} modules hold {room} LEDs; {self.g['leds']} in total are set below."
        if room < self.g["leds"]:
            note += f" The last {self.g['leds'] - room} have no module!"
        self.mod_note.configure(text=note + " The order sets which LED numbers each module gets.",
                                fg=LIVE if room < self.g["leds"] else DIM)
        self.mod_shown = (tuple(rows), tuple(self.mod_table.selection()))

    def module_selected(self):
        picked = self.mod_table.selection()
        return int(picked[0]) if picked else None

    def module_picked(self, _e=None):
        k = self.module_selected()
        modules = self.module_list()
        if k is not None and k < len(modules):
            host, count = modules[k]
            self.mod_host.set(host)
            self.mod_leds.set(str(count))

    def module_form(self):
        """(address, LEDs) typed in the form, or None with a note what is wrong"""
        host = self.mod_host.get().strip()
        try:
            count = int(self.mod_leds.get())
        except ValueError:
            count = 0
        if not host or "," in host or count < 1:
            self.mod_note.configure(text="Type an address (name.local or an IP) and its number of LEDs.", fg=LIVE)
            return None
        return host, count

    def module_add(self):
        entry = self.module_form()
        if entry:
            modules = self.module_list() + [entry]
            self.save_module_list(modules)
            self.mod_table.selection_set(str(len(modules) - 1))

    def module_update(self):
        k, entry = self.module_selected(), self.module_form()
        if k is not None and entry:
            modules = self.module_list()
            modules[k] = entry
            self.save_module_list(modules)

    def module_remove(self):
        k = self.module_selected()
        modules = self.module_list()
        if k is None or len(modules) <= 1:                  # one module always stays, the stream needs somewhere to go
            return
        del modules[k]
        self.mod_table.selection_set(())
        self.save_module_list(modules)

    def module_move(self, step):
        k = self.module_selected()
        modules = self.module_list()
        if k is None or not 0 <= k + step < len(modules):
            return
        modules[k], modules[k + step] = modules[k + step], modules[k]
        self.save_module_list(modules)
        self.mod_table.selection_set(str(k + step))

    def bump_bri(self, step):
        """The - / + buttons: brightness up or down a step, on every module"""
        self.remote_bri(self.bri.get() + step)

    def module_ranges(self):
        """'3. xmas-motorhazteto  1689-2288' for every module, for picking the overlay's LEDs"""
        hosts = common.parse_hosts(self.g["host"])
        try:
            counts = common.module_counts(self.g["leds_per_module"], len(hosts))
        except ValueError:
            return []
        out, first = [], 0
        for k, (host, count) in enumerate(zip(hosts, counts)):
            last = min(first + count, self.g["leds"]) - 1
            out.append(f"{k + 1}. {host.replace('.local', '')}  {first}-{last}")
            first = last + 1
        return out

    def open_overlay(self):
        """The overlay's own window: which LEDs, see-through, and its effect with the same form as a deck"""
        if self.overlay_window is not None:
            self.overlay_window.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("Overlay")
        win.configure(bg=PANEL)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{min(820, sw - 40)}x{min(920, sh - 100)}")
        win.minsize(600, 500)
        self.overlay_window = win
        top = tk.Frame(win, bg=PANEL)
        top.pack(fill="x", padx=10, pady=(10, 0))
        tk.Label(top, text="Drawn on top of the decks, on these LEDs only. Its area is their own picture, and with a "
                           "mirror plane both sides of the object show it.", bg=PANEL, fg=DIM, wraplength=760,
                 justify="left", font=("Segoe UI", 9)).pack(anchor="w")
        row = tk.Frame(top, bg=PANEL)
        row.pack(fill="x", pady=(6, 0))
        tk.Label(row, text="LEDs (ranges)", bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        leds_var = tk.StringVar(value=self.g.get("overlay_leds", ""))
        entry = ttk.Entry(row, textvariable=leds_var, width=26)
        entry.pack(side="left", padx=6)

        def commit(_e=None):
            text = leds_var.get().strip()
            try:
                parse_led_ranges(text)
            except ValueError:
                return
            self.set_g("overlay_leds", text)
        entry.bind("<Return>", commit)
        entry.bind("<FocusOut>", commit)
        pick = ttk.Combobox(row, values=self.module_ranges(), state="readonly", width=26)
        pick.set("or pick a module")
        pick.pack(side="left")

        def picked(_e=None):
            leds_var.set(pick.get().split()[-1])
            commit()
        pick.bind("<<ComboboxSelected>>", picked)
        see = tk.BooleanVar(value=bool(self.g.get("overlay_see_through", True)))
        ttk.Checkbutton(top, text="See-through: where the overlay is dark, the decks show", variable=see,
                        command=lambda: self.set_g("overlay_see_through", see.get())).pack(anchor="w", pady=(4, 0))
        self.overlay_panel = DeckPanel(self, win, self.engine.overlay, preview=False)
        self.overlay_panel.frame.pack(fill="both", expand=True, padx=6, pady=6)

        def closed():
            self.overlay_window, self.overlay_panel = None, None
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", closed)

    def section(self, parent, text):
        tk.Frame(parent, bg="#3a3f4a", height=1).pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(parent, text=text, bg=PANEL, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=12)

    def entry_row(self, parent, label, key, cast, live=False, colour=False):
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", padx=12, pady=2)
        tk.Label(row, text=label, bg=PANEL, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        var = tk.StringVar(value="" if self.g[key] is None else str(self.g[key]))
        entry = ttk.Entry(row, textvariable=var, width=11)
        entry.pack(side="right")

        def commit(_e=None):
            try:
                self.set_g(key, cast(var.get()), rebuild=not live)
            except ValueError:
                pass
        entry.bind("<Return>", commit)
        entry.bind("<FocusOut>", commit)
        if colour:
            ColourPicker(row, var, on_pick=commit).button.pack(side="right", padx=(0, 6))
        self.add_var(key, var)

    # -- actions
    def set_g(self, key, value, rebuild=False):
        if self.g.get(key) == value:
            return
        log.info("setting %s = %r", key, value)
        self.g[key] = value
        if rebuild:
            self.engine.gver += 1                           # decks rebuild with the new map / background
        self.save_later()

    def touch_changed(self):
        self.set_g("touch", self.touch_var.get())
        for panel in self.panels.values():
            panel.build_params()

    # -- the phone remote: its requests run here, on the window's thread
    def run_remote_commands(self):
        while True:
            try:
                fn = self.remote_queue.get_nowait()
            except queue.Empty:
                return
            try:
                fn()
            except Exception:
                log.error("remote command failed", exc_info=True)

    def remote_effect(self, ident, name):
        if name in self.effects and self.engine.decks[ident].effect != name:
            panel = self.panels[ident]
            panel.combo.set(self.effects[name].label)
            panel.effect_chosen()

    def remote_param(self, ident, dest, value):
        deck = self.engine.decks[ident]
        spec = next((s for s in self.effects[deck.effect].specs if s["dest"] == dest), None)
        if spec is None:
            return
        if spec["kind"] == "bool":
            value = bool(value)
        elif spec["kind"] == "int":
            value = int(float(value))
        elif spec["kind"] == "float":
            value = float(value)
        elif spec["kind"] == "choice" and value not in spec["choices"]:
            return
        else:
            value = str(value)
        deck.cur()[dest] = value
        deck.version += 1
        self.panels[ident].build_params()
        self.save_later()

    def remote_fader(self, value):
        self.engine.fader = max(0.0, min(100.0, float(value)))
        self.engine.fade_anim = None

    def remote_blackout(self, on):
        if bool(on) != self.engine.blackout:
            self.toggle_blackout()

    def remote_bri(self, value):
        value = max(1, min(255, int(value)))
        self.bri.set(value)
        self.module.call("/set", bri=value)

    REMOTE_GLOBALS = {"unmapped": str, "unmapped_brightness": float, "unmapped_behind": bool, "power_limit": float,
                      "crossfade": float}

    def remote_global(self, key, value):
        cast = self.REMOTE_GLOBALS.get(key)
        if cast is None:
            return
        value = cast(value)
        if key == "unmapped" and value not in common.UNMAPPED_MODES:
            return
        self.set_g(key, value)
        if key == "unmapped":
            self.unmapped.set(value)
        elif key == "unmapped_behind":
            self.behind.set(value)
        elif key == "crossfade":
            self.fade_var.set(value)
        elif key in self.vars:
            self.vars[key].set(str(value))

    def take_live(self):
        log.info("take %s live", "B" if self.engine.fader < 50 else "A")
        self.engine.switch()

    def toggle_blackout(self):
        self.engine.blackout = not self.engine.blackout
        self.black_btn.configure(text="Blackout ON (click to resume)" if self.engine.blackout else "Blackout")

    def open_map_viewer(self):
        if self.viewer is not None and self.viewer.win.winfo_exists():
            self.viewer.win.lift()
        else:
            self.viewer = MapViewer(self)

    def choose_map(self):
        path = filedialog.askopenfilename(initialdir=os.path.join(HERE, "..", "maridata"), filetypes=[("CSV maps", "*.csv")])
        if path:
            self.map_var.set(os.path.basename(path))
            self.set_g("map", path, rebuild=True)

    def apply_leds(self):
        try:
            n = int(self.led_count.get())
        except ValueError:
            return
        self.set_g("leds", n, rebuild=True)
        self.fill_module_table()
        counts = common.module_leds(n, self.g["leds_per_module"], len(self.module.hosts()))
        self.module.call_each("/config", lambda k: {"leds": counts[k]})

    def on_key(self, event):
        if isinstance(event.widget, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Text)):
            return
        mapping = {"Left": "left", "Right": "right", "Up": "rotate", "Down": "down", "space": "drop"}
        key = mapping.get(event.keysym) or {"z": "rotate_ccw", "p": "pause", "r": "restart", "a": "a", "d": "d", "w": "w", "s": "s"}.get(event.keysym.lower())
        if key:
            KEYS.put(key)

    # -- the UI clock
    def tick(self):
        self.run_remote_commands()
        if self.module.status:
            self.engine.module_bri = int(self.module.status.get("bri", 255))
        limit = float(self.g.get("power_limit", 0) or 0)
        self.power_label.configure(text=f"drawing about {self.engine.power_share * 100:.0f}% (limit {limit:g}%)" if limit > 0 else "")
        mix = self.engine.mix()
        on = {"A": mix < 1, "B": mix > 0}
        for ident, panel in self.panels.items():
            share = (1 - mix) if ident == "A" else mix
            panel.refresh(on[ident], f"● MIX {round(share * 100)}%" if on["A"] and on["B"] else "● LIVE")
        ov = self.engine.overlay
        n = len(self.engine.overlay_leds()) if self.g.get("overlay_leds") else 0
        if self.engine.overlay_error:
            self.overlay_label.configure(text=f"Overlay: {self.engine.overlay_error}", fg=LIVE)
        else:
            what = f"{self.effects[ov.effect].title} on {n} LEDs" if n else "no LEDs chosen yet (Settings...)"
            self.overlay_label.configure(text=what if self.g.get("overlay_on") else f"off - {what}", fg=DIM)
        if self.overlay_panel is not None:
            ov.error = self.engine.overlay_error
            self.overlay_panel.refresh(bool(self.g.get("overlay_on")), "● ON")
        other = "B" if self.engine.fader < 50 else "A"
        self.take.configure(text=f"Take {other} live  {'>' if other == 'B' else '<'}")
        self.fade_label.configure(text=f"auto crossfade {self.g['crossfade']:.1f} s" + ("   (fading...)" if self.engine.fade_anim else ""))
        self.crossfader.draw()
        self.fill_module_table()
        st = self.module.status
        if st:
            if not self.synced:                              # take the module's current settings once
                self.synced = True
                self.bri.set(st.get("bri", 80))
                self.order.set(st.get("order", "GRB"))
                self.skipboot.set(bool(st.get("skipboot")))
            net = f"{st.get('wifi', '')} {st.get('rssi', '')} dBm" if "rssi" in st else ""
            answered = [s for s in self.module.statuses if s]
            if len(self.module.statuses) > 1 and answered:
                st = dict(st, name=f"{len(answered)} of {len(self.module.statuses)} modules answering",
                          rt_fps=min(s.get("rt_fps", 0) for s in answered),
                          show_fps=min(s.get("show_fps", 0) for s in answered),
                          rt_gap_ms=max(s.get("rt_gap_ms", 0) for s in answered),
                          sta_drops=sum(s.get("sta_drops", 0) for s in answered))
            self.status.configure(fg=FG, text=f"{st.get('name', 'module')}  |  sending {self.engine.sent_fps} fps  |  module got {st.get('rt_fps', 0)} fps, "
                                              f"shows {st.get('show_fps', 0)}, longest gap {st.get('rt_gap_ms', 0)} ms  |  {net}  "
                                              f"|  up {st.get('uptime_s', 0) // 60} min, wifi drops {st.get('sta_drops', 0)}")
        else:
            self.status.configure(fg=LIVE, text=f"no answer from the module at {self.g['host']}  (sending {self.engine.sent_fps} fps)")
        if self.engine.live_error:
            self.status.configure(text=self.status.cget("text") + f"   |   live deck error: {self.engine.live_error}")
        self.root.after(100, self.tick)

    def close(self):
        self.save_now()
        self.engine.stop = True
        self.module.stop = True
        if self.engine.analyzer:
            try:
                self.engine.analyzer.stop()
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    setup_logging()
    log.info("---- XMasTractor app starts (python %s) ----", sys.version.split()[0])
    App().run()
