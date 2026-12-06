"""Colour waves: bands of colour (red, green, blue by default) rolling across the picture, over DDP.

    python scripts/waves.py
    python scripts/waves.py --colors red,white,green --angle 0
    python scripts/waves.py --sharpness 1 --gaps 0.5 --speed 0.6

The colours follow each other in bands that move in the --angle direction (90 = to the right, 0 = up). --sharpness
goes from soft blends (0) to hard bands (1); --gaps darkens between the bands so they look like separate waves,
and --wobble bends the bands like water.
Host, LED count, map and boundaries live in scripts/config.py.
"""
import math

import common


def build(leds, args):
    leds = [l for l in leds if l.i < args.leds]
    colours = [common.parse_colour(c.strip()) for c in args.colors.split(",") if c.strip()] or [(255, 0, 0)]
    n = len(colours)
    a = math.radians(args.angle)
    across = math.radians(args.angle + 90)
    along = [l.xcm * math.sin(a) + l.ycm * math.cos(a) for l in leds]
    side = [l.xcm * math.sin(across) + l.ycm * math.cos(across) for l in leds]
    lo, hi = min(along), max(along)
    slo, shi = min(side), max(side)
    pos = [((v - lo) / ((hi - lo) or 1.0), (s - slo) / ((shi - slo) or 1.0)) for v, s in zip(along, side)]
    sharp = max(0.0, min(1.0, args.sharpness))
    gaps = max(0.0, min(1.0, args.gaps))
    bg = common.background(args)

    def render(t):
        frame = common.new_frame(args)
        for l, (p, q) in zip(leds, pos):
            wobble = args.wobble * math.sin(2 * math.pi * (q * 1.5 + t * 0.4))
            u = (p * args.cycles - t * args.speed + wobble) * n      # n bands per wave
            k = math.floor(u)
            f = u - k
            # the blend between this band's colour and the next: soft (smoothstep) to hard (a short edge)
            edge = 0.5 + (f - 0.5) / max(0.02, 1 - sharp)
            m = max(0.0, min(1.0, edge))
            m = m * m * (3 - 2 * m)
            c0, c1 = colours[k % n], colours[(k + 1) % n]
            # dark between the bands: brightest in the middle of each band
            dim = 1 - gaps * (1 - math.sin(math.pi * f) ** 2) if gaps else 1.0
            frame[l.i * 3:l.i * 3 + 3] = bytes(
                int(bg[j] * (1 - dim) + (c0[j] * (1 - m) + c1[j] * m) * dim) for j in range(3))
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--colors", default="red,green,blue", help="the colours, in order, as names or RRGGBB")
    ap.add_argument("--angle", type=float, default=90.0, help="direction the waves travel: 90 right, 0 up, -90 left")
    ap.add_argument("--speed", type=float, default=0.25, help="waves passing per second")
    ap.add_argument("--cycles", type=float, default=1.0, help="how many times the colours repeat across the picture")
    ap.add_argument("--sharpness", type=float, default=0.3, help="0 soft blends between the colours, 1 hard bands")
    ap.add_argument("--gaps", type=float, default=0.0, help="0-1: darken between the bands")
    ap.add_argument("--wobble", type=float, default=0.08, help="how much the bands bend like water (0 = straight)")
    args = ap.parse_args()
    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
