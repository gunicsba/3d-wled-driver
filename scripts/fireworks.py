"""Fireworks: rockets shoot up and burst into sparks of a random colour, over DDP.

    python scripts/fireworks.py
    python scripts/fireworks.py --rate 1.5 --palette xmas
    python scripts/fireworks.py --sparks 60 --gravity 60

Every rocket rises from the bottom with a short trail, bursts at a random height, and its sparks fly out in a ring,
fall under gravity and fade, twinkling at the end.
Host, LED count, map and boundaries live in scripts/config.py.
"""
import colorsys
import math
import random

import common

PALETTES = {
    "random": None,                                    # any bright hue
    "xmas": [(255, 0, 0), (0, 220, 0), (255, 190, 60), (255, 255, 255), (40, 90, 255)],
    "hungary": [(255, 20, 20), (255, 255, 255), (0, 200, 40)],
}


def build(leds, args):
    leds = [l for l in leds if l.i < args.leds]
    xs, ys = [l.xcm for l in leds], [l.ycm for l in leds]
    left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
    width, height = max(right - left, 1.0), max(top - bottom, 1.0)
    size = height * args.size                          # burst radius in cm
    radius = max(2.0, args.spark_size)                 # how far one spark lights, cm
    # LEDs bucketed in squares of `radius`, so a spark only looks at the LEDs around it
    cell = radius
    grid = {}
    for l in leds:
        grid.setdefault((int((l.xcm - left) // cell), int((l.ycm - bottom) // cell)), []).append(l)
    bg = common.background(args)
    palette = PALETTES[args.palette]
    state = {"rockets": [], "sparks": [], "last": 0.0, "next": 0.0}

    def colour():
        if palette:
            return random.choice(palette)
        return tuple(int(255 * v) for v in colorsys.hsv_to_rgb(random.random(), random.uniform(0.6, 1.0), 1.0))

    def light(acc, x, y, c, k):
        """Adds a soft dot of colour c, brightness k, around x, y"""
        gx, gy = int((x - left) // cell), int((y - bottom) // cell)
        for cx in (gx - 1, gx, gx + 1):
            for cy in (gy - 1, gy, gy + 1):
                for l in grid.get((cx, cy), ()):
                    d = math.hypot(l.xcm - x, l.ycm - y)
                    if d < radius:
                        w = k * (1 - d / radius)
                        a = acc.setdefault(l.i, [0.0, 0.0, 0.0])
                        a[0] += c[0] * w
                        a[1] += c[1] * w
                        a[2] += c[2] * w

    def render(t):
        dt = max(0.0, min(0.1, t - state["last"]))
        state["last"] = t
        if t >= state["next"]:                         # launch a rocket
            state["next"] = t + random.expovariate(max(0.05, args.rate))
            burst_at = bottom + height * random.uniform(0.55, 0.9)
            state["rockets"].append({"x": left + width * random.uniform(0.15, 0.85), "y": bottom, "top": burst_at,
                                     "v": (burst_at - bottom) * 1.6, "c": colour()})
        rockets = []
        for r in state["rockets"]:
            r["y"] += r["v"] * dt
            if r["y"] >= r["top"]:                     # burst into a ring of sparks
                n = max(6, args.sparks)
                speed = size * 1.8
                for k in range(n):
                    a = 2 * math.pi * (k + random.random() * 0.5) / n
                    s = speed * random.uniform(0.7, 1.0)
                    state["sparks"].append({"x": r["x"], "y": r["y"], "vx": math.cos(a) * s, "vy": math.sin(a) * s,
                                            "age": 0.0, "life": random.uniform(1.0, 1.6), "c": r["c"]})
            else:
                rockets.append(r)
        state["rockets"] = rockets
        sparks = []
        for s in state["sparks"]:
            s["age"] += dt
            if s["age"] < s["life"]:
                drag = math.exp(-1.8 * dt)
                s["vx"] *= drag
                s["vy"] = s["vy"] * drag - args.gravity * dt
                s["x"] += s["vx"] * dt
                s["y"] += s["vy"] * dt
                sparks.append(s)
        state["sparks"] = sparks

        acc = {}
        for r in state["rockets"]:                     # the rocket and a short warm trail
            light(acc, r["x"], r["y"], (255, 220, 160), 1.0)
            light(acc, r["x"], r["y"] - radius * 1.2, (255, 140, 40), 0.4)
        for s in state["sparks"]:
            fade = 1 - s["age"] / s["life"]
            if fade < 0.35:                            # twinkle at the end
                fade *= 0.4 + 0.6 * random.random()
            light(acc, s["x"], s["y"], s["c"], fade)

        frame = common.new_frame(args)
        for i, (r, g, b) in acc.items():
            frame[i * 3:i * 3 + 3] = bytes((min(255, int(bg[0] + r)), min(255, int(bg[1] + g)),
                                            min(255, int(bg[2] + b))))
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--rate", type=float, default=0.8, help="rockets per second, on average")
    ap.add_argument("--palette", choices=list(PALETTES), default="random",
                    help="colours of the bursts: random bright hues, Christmas colours or the Hungarian flag's")
    ap.add_argument("--sparks", type=int, default=36, help="sparks per burst")
    ap.add_argument("--size", type=float, default=0.3, help="size of a burst, fraction of the picture's height")
    ap.add_argument("--spark-size", type=float, default=7.0, help="how big one spark looks, in cm")
    ap.add_argument("--gravity", type=float, default=40.0, help="how fast the sparks fall, cm per second squared")
    args = ap.parse_args()
    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
