"""Light bar: the map cut into bands that light up one after the other, like an emergency light bar.

    python scripts/lightbar.py
    python scripts/lightbar.py --colors ff0000,ffffff,0030ff --mode bounce --speed 8
    python scripts/lightbar.py --mode fill --angle 0        (bands across the height, filling upwards)

Host, LED count, map and boundaries live in scripts/config.py.
"""
import math

import common


def build(leds, args):
    colours = [common.parse_colour(c) for c in str(args.colors).split(",") if c.strip()] or [(255, 0, 0)]
    bands = max(2, int(args.bands))
    a = math.radians(args.angle)
    along = {l.i: l.xcm * math.sin(a) + l.ycm * math.cos(a) for l in leds if l.i < args.leds}
    lo, hi = min(along.values()), max(along.values())
    band_of = {i: min(bands - 1, int((v - lo) / ((hi - lo) or 1.0) * bands)) for i, v in along.items()}
    by_band = [[i for i, b in band_of.items() if b == k] for k in range(bands)]

    def render(t):
        frame = common.new_frame(args)
        step = int(t * args.speed)
        if args.mode == "chase":                    # one band at a time, going round
            lit = {step % bands}
            turn = step // bands
        elif args.mode == "bounce":                 # one band running back and forth
            p = step % (2 * bands - 2)
            lit = {p if p < bands else 2 * bands - 2 - p}
            turn = step // (2 * bands - 2)
        elif args.mode == "fill":                   # bands fill one by one, then all clear
            lit = set(range(step % (bands + 1)))
            turn = step // (bands + 1)
        else:                                       # alternate: every other band, swapping
            lit = {b for b in range(bands) if (b + step) % 2 == 0}
            turn = step
        for b in lit:
            px = bytes(colours[(b if args.colour_by == "band" else turn) % len(colours)])
            for i in by_band[b]:
                frame[i * 3:i * 3 + 3] = px
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--mode", choices=["chase", "bounce", "fill", "alternate"], default="bounce",
                    help="chase: one band going round; bounce: one band back and forth; fill: bands fill up; "
                         "alternate: every other band, swapping")
    ap.add_argument("--colors", default="ff0000,0030ff", help="comma separated colours (names or RRGGBB)")
    ap.add_argument("--colour-by", choices=["band", "time"], default="band",
                    help="band: each band keeps its colour; time: all change colour together each round")
    ap.add_argument("--bands", type=int, default=8, help="how many bands the tractor is cut into")
    ap.add_argument("--angle", type=float, default=90.0,
                    help="direction the bands follow: 90 left to right, 0 bottom to top, 45 diagonal")
    ap.add_argument("--speed", type=float, default=10.0, help="steps per second")
    args = ap.parse_args()

    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
