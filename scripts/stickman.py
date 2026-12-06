"""A stick figure dancing to a tempo you set (no music needed), over DDP.

    python scripts/stickman.py
    python scripts/stickman.py --bpm 128 --change-every 4 --color gold
    python scripts/stickman.py --rainbow --figure-size 0.95

A new move every --change-every beats (hands up, disco point, kicks, a wave, a squat, a jump), each move once per
round in random order, and a little bounce on every beat. The music visualiser (music.py --effect stickman) has the
same dancer, following the beat of whatever the PC plays.
Host, LED count, map and boundaries live in scripts/config.py.
"""
import colorsys
import math
import random

import common
from shapes import blend, capsule, circle
from stick import POSES, cur_pose, figure

SOFT = 6.0                       # cm of soft edge around the lines


def build(leds, args):
    leds = [l for l in leds if l.i < args.leds]
    xs, ys = [l.xcm for l in leds], [l.ycm for l in leds]
    left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
    scale = args.figure_size * (top - bottom) / 150.0      # the figure is 150 design-cm tall
    cx = left + (right - left) * args.center / 100.0
    colour = common.parse_colour(args.color)
    bg = common.background(args)
    beat_len = 60.0 / max(20.0, args.bpm)
    state = {"pose": (POSES[0], POSES[0], -9.0), "pose_idx": 0, "bag": [], "beat": -1}

    def render(t):
        beat = int(t / beat_len)
        if beat != state["beat"]:
            state["beat"] = beat
            if beat % max(1, args.change_every) == 0:        # a new move every few beats
                if not state["bag"]:                         # each move once per round, in random order
                    state["bag"] = random.sample(range(1, len(POSES)), len(POSES) - 1)
                    if state["bag"][-1] == state["pose_idx"]:
                        state["bag"].reverse()
                nxt = state["bag"].pop()
                state["pose"] = (cur_pose(state, t), POSES[nxt], t)
                state["pose_idx"] = nxt
        age = t - beat * beat_len
        bounce = -3.5 * math.exp(-age * 7)
        segs, head = figure(cur_pose(state, t), scale, cx, bottom, bounce)
        if args.rainbow:
            body = tuple(int(255 * v) for v in colorsys.hsv_to_rgb((t * 0.1) % 1.0, 1, 1))
        else:
            body = colour
        # only the LEDs near the figure need the distance sums; everything else is background
        pad = args.thickness + SOFT
        fx = [p for s in segs for p in (s[0], s[2])] + [head[0] - head[2], head[0] + head[2]]
        fy = [p for s in segs for p in (s[1], s[3])] + [head[1] - head[2], head[1] + head[2]]
        x0, x1, y0, y1 = min(fx) - pad, max(fx) + pad, min(fy) - pad, max(fy) + pad
        frame = common.new_frame(args)
        for l in leds:
            if not (x0 <= l.xcm <= x1 and y0 <= l.ycm <= y1):
                continue
            d = min(capsule(l.xcm, l.ycm, *s, 0) for s in segs)
            c = blend(bg, d - args.thickness / 2, body, SOFT)
            c = blend(c, circle(l.xcm, l.ycm, head[0], head[1], head[2]), body, SOFT)
            frame[l.i * 3:l.i * 3 + 3] = bytes(c)
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--bpm", type=float, default=120.0, help="tempo: beats per minute")
    ap.add_argument("--change-every", type=int, default=2, help="beats between new moves")
    ap.add_argument("--color", default="ffffff", help="colour name or RRGGBB of the figure")
    ap.add_argument("--rainbow", action="store_true", help="the figure slowly runs through the rainbow")
    ap.add_argument("--figure-size", type=float, default=0.85, help="height as a fraction of the picture")
    ap.add_argument("--thickness", type=float, default=7.0, help="line thickness in cm")
    ap.add_argument("--center", type=float, default=50.0, help="where it dances, percent across the picture")
    args = ap.parse_args()
    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
