"""Find out how long each LED string is: walk a block of 5 lit LEDs along the string and see where it falls off the end.

    python strip_length.py              (scans the network for modules)
    python strip_length.py --host 10.179.167.71

Keys:  Right / Left   move 5 LEDs        Shift+Right / Left   move 50
       Ctrl+Right / Left   move 1        Home   back to LED 1
       S   save the length (up to the end of the block) to the module

While it runs the module is set to its maximum LED count so the block can go past the current setting; on exit the
old count is put back unless you saved a new one.
"""
import argparse
import concurrent.futures as cf
import json
import socket
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import ttk

import common

MAX_LEDS = 1000          # firmware limit (MAX_LEDS in src/main.cpp)
BLOCK = 5
BLOCK_COLOR = (0, 160, 0)        # green block
FIRST_COLOR = (160, 0, 0)        # the first LED of the block is red, so you can count exactly
MARK_COLOR = (0, 0, 40)          # dim blue on every 50th LED behind the block: a ruler


def http_json(url, timeout=2.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def http_get(url, timeout=3.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        r.read()


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))       # no packet is sent, this only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def scan_modules():
    """All modules on this PC's /24 network (and the module AP address), as [(ip, status)]."""
    ips = ["192.168.4.1"]
    me = local_ip()
    if me:
        base = me.rsplit(".", 1)[0]
        ips += [f"{base}.{i}" for i in range(1, 255) if f"{base}.{i}" != me]

    def probe(ip):
        try:
            return ip, http_json(f"http://{ip}/status", timeout=1.5)
        except Exception:
            return None

    with cf.ThreadPoolExecutor(128) as ex:
        found = [r for r in ex.map(probe, ips) if r]
    return sorted(found, key=lambda r: r[1].get("name", ""))


class App:
    def __init__(self, root, host):
        self.root = root
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.modules = []            # [(ip, status)]
        self.host = None
        self.orig_leds = None        # LED count to restore when leaving this module
        self.pos = 0                 # 0-based index of the first LED of the block
        self.seq = 0
        self.lock = threading.Lock()

        root.title("Strip length")
        frm = ttk.Frame(root, padding=12)
        frm.grid(sticky="nsew")

        row = ttk.Frame(frm)
        row.grid(sticky="ew")
        ttk.Label(row, text="Module").pack(side="left")
        self.combo = ttk.Combobox(row, state="readonly", width=42)
        self.combo.pack(side="left", padx=6)
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.select(self.combo.current()))
        ttk.Button(row, text="Scan", command=self.scan).pack(side="left")

        self.big = ttk.Label(frm, text="-", font=("Segoe UI", 36, "bold"))
        self.big.grid(pady=(16, 0))
        self.info = ttk.Label(frm, text="", font=("Segoe UI", 11))
        self.info.grid()

        btns = ttk.Frame(frm)
        btns.grid(pady=10)
        for text, step in (("-50", -50), ("-5", -5), ("-1", -1), ("+1", 1), ("+5", 5), ("+50", 50)):
            ttk.Button(btns, text=text, width=5, command=lambda s=step: self.move(s)).pack(side="left", padx=2)

        self.save_btn = ttk.Button(frm, text="Save length", command=self.save)
        self.save_btn.grid(pady=(0, 6))
        self.status = ttk.Label(frm, text="", foreground="#666")
        self.status.grid()
        ttk.Label(frm, foreground="#666", justify="center",
                  text="Right/Left: 5   Shift: 50   Ctrl: 1   Home: start   S: save\n"
                       "The red LED is the first of the block; dim blue every 50 LEDs.\n"
                       "When the block slides off the end, the last visible green LED is the length.").grid(pady=(8, 0))

        root.bind("<Right>", lambda e: self.move(5))
        root.bind("<Left>", lambda e: self.move(-5))
        root.bind("<Shift-Right>", lambda e: self.move(50))
        root.bind("<Shift-Left>", lambda e: self.move(-50))
        root.bind("<Control-Right>", lambda e: self.move(1))
        root.bind("<Control-Left>", lambda e: self.move(-1))
        root.bind("<Home>", lambda e: self.move(-self.pos))
        root.bind("<s>", lambda e: self.save())
        root.protocol("WM_DELETE_WINDOW", self.close)

        threading.Thread(target=self.sender, daemon=True).start()
        if host:
            self.set_modules([(host, self.fetch_status(host) or {"name": host})])
        else:
            self.scan()

    # --- modules -------------------------------------------------------------------------------------------------
    def fetch_status(self, ip):
        try:
            return http_json(f"http://{ip}/status")
        except Exception:
            return None

    def scan(self):
        self.status.config(text="Scanning the network...")
        self.root.update_idletasks()
        threading.Thread(target=lambda: self.root.after(0, self.set_modules, scan_modules()), daemon=True).start()

    def set_modules(self, found):
        self.modules = found
        self.combo["values"] = [f"{s.get('name', '?')}  ({ip}, {s.get('leds', '?')} LEDs)" for ip, s in found]
        self.status.config(text=f"{len(found)} module(s) found" if found else "No module found - check the WiFi")
        if found and self.host is None:
            self.combo.current(0)
            self.select(0)

    def select(self, idx):
        if idx < 0:
            return
        self.leave_module()
        ip, st = self.modules[idx]
        st = self.fetch_status(ip) or st
        with self.lock:
            self.host = ip
            self.orig_leds = st.get("leds")
            self.pos = 0
        try:
            http_get(f"http://{ip}/config?leds={MAX_LEDS}")      # let the block run past the current setting
        except Exception as e:
            self.status.config(text=f"Could not set the LED count: {e}")
        self.refresh()

    def leave_module(self):
        """Darkens the current module and puts its LED count back."""
        with self.lock:
            host, orig = self.host, self.orig_leds
            self.host = None
        if not host:
            return
        self.send(host, bytearray(MAX_LEDS * 3))
        if orig:
            try:
                http_get(f"http://{host}/config?leds={orig}")
            except Exception:
                pass

    # --- block -----------------------------------------------------------------------------------------------------
    def move(self, step):
        with self.lock:
            self.pos = max(0, min(MAX_LEDS - BLOCK, self.pos + step))
        self.refresh()

    def refresh(self):
        first, last = self.pos + 1, self.pos + BLOCK
        self.big.config(text=f"{first} - {last}")
        orig = self.orig_leds
        self.info.config(text=f"LEDs {first}..{last} lit (counting from 1)    saved length: {orig}")

    def save(self):
        with self.lock:
            host, length = self.host, self.pos + BLOCK
        if not host:
            return
        try:
            http_get(f"http://{host}/config?leds={MAX_LEDS}")      # keep max while measuring; real value on exit
            self.orig_leds = length
            self.status.config(text=f"Saved: {length} LEDs (applied when you leave this module or close)")
            self.refresh()
        except Exception as e:
            self.status.config(text=f"Save failed: {e}")

    def frame(self):
        f = bytearray(MAX_LEDS * 3)
        for i in range(49, MAX_LEDS, 50):                 # LED 50, 100, 150 ... (1-based)
            f[i * 3:i * 3 + 3] = bytes(MARK_COLOR)
        for i in range(self.pos, self.pos + BLOCK):
            f[i * 3:i * 3 + 3] = bytes(FIRST_COLOR if i == self.pos else BLOCK_COLOR)
        return f

    def send(self, host, frame):
        self.seq = (self.seq % 15) + 1
        for p in common.ddp_packets(frame, self.seq):
            self.sock.sendto(p, (host, 4048))

    def sender(self):
        """Resends the frame 10 times a second so the module stays in realtime mode."""
        while True:
            with self.lock:
                host = self.host
                f = self.frame() if host else None
            if host:
                try:
                    self.send(host, f)
                except OSError:
                    pass
            time.sleep(0.1)

    def close(self):
        self.leave_module()
        self.root.destroy()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", help="module address; leave out to scan the network")
    args = ap.parse_args()
    root = tk.Tk()
    App(root, args.host)
    root.mainloop()


if __name__ == "__main__":
    main()
