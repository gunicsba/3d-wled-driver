"""The Hungarian flag blowing in the wind, over DDP.

    python scripts/flag_hu.py
    python scripts/flag_hu.py --wind 1.8 --amplitude 0.14
    python scripts/flag_hu.py --pole right
    python scripts/flag_hu.py --area-left 30 --area-right 60

Red, white and green stripes (red on top) wave like cloth on a pole: the pole side
stays still, the free side sways more, light and dark folds travel along the flag and
the wind comes and goes in gusts. --area-left/right/bottom/top keep the flag inside part of the picture (in
percent of its width and height), for an object where only part of it shows a flag well; the LEDs outside show
the background.
Host, LED count, map and boundaries live in scripts/config.py.
"""
import common
import flags


def area(args):
    """The part of the picture the flag fills, as fractions: left, right, bottom, top"""
    left, right = sorted((args.area_left / 100.0, args.area_right / 100.0))
    bottom, top = sorted((args.area_bottom / 100.0, args.area_top / 100.0))
    return left, max(right, left + 0.01), bottom, max(top, bottom + 0.01)


def build(leds, args):
    pole_right = args.pole == "right"
    left, right, bottom, top = area(args)
    # where every LED inside the area sits on the flag (0..1 both ways); the others keep the background
    inside = []
    for l in leds:
        if l.i < args.leds and left <= l.x <= right and bottom <= l.h <= top:
            x = (l.x - left) / (right - left)
            inside.append((l.i * 3, 1 - x if pole_right else x, (l.h - bottom) / (top - bottom)))

    def render(t):
        frame = common.new_frame(args)
        for k, x, h in inside:
            frame[k:k + 3] = bytes(flags.waving(x, h, t, args.amplitude, args.cycles, args.wind))
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--wind", type=float, default=1.0, help="wind speed: how fast the waves travel (0.5 breeze, 2 gale)")
    ap.add_argument("--amplitude", type=float, default=0.09, help="sway of the free edge, fraction of the height")
    ap.add_argument("--cycles", type=float, default=1.3, help="number of waves along the flag")
    ap.add_argument("--pole", choices=["left", "right"], default="left", help="which side the flag is attached to")
    ap.add_argument("--area-left", type=float, default=0, help="the flag starts this far across the picture (percent)")
    ap.add_argument("--area-right", type=float, default=100, help="and ends this far across (percent)")
    ap.add_argument("--area-bottom", type=float, default=0, help="its bottom edge, percent of the picture's height")
    ap.add_argument("--area-top", type=float, default=100, help="its top edge, percent of the picture's height")
    args = ap.parse_args()
    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
