"""Light tower (police lights): red on the left, blue on the right, flashing, streamed over DDP.

    python scripts/police.py
    python scripts/police.py --mode wigwag --speed 1.5
    python scripts/police.py --mode rotate            (two beacon beams turning, like an old light bar)
    python scripts/police.py --left ffa000 --right ffa000 --white 0   (amber, like a tractor beacon)
    python scripts/police.py --middle ffffff          (three colours: left, middle and right thirds take turns)
    python scripts/police.py --cols 3 --rows 3        (a checkerboard: the colours alternate cell by cell and flash in turn)

Host, LED count, map and boundaries live in scripts/config.py.
"""
import math

import common

# One cycle of the "flash" pattern, in 1/12ths: left flashes twice, then right flashes twice
FLASH_LEFT = {0, 2}
FLASH_RIGHT = {6, 8}
FLASH_WHITE = {4, 10}           # a short white burst between the sides


def build(leds, args):
    bg = common.background(args)
    left_c, right_c = common.parse_colour(args.left), common.parse_colour(args.right)
    middle = (args.middle or "").strip().lower()
    middle_c = None if middle in ("", "none", "off") else common.parse_colour(middle)
    white = (255, 255, 255)
    xs = [l.xcm for l in leds]
    lo, hi = min(xs), max(xs)
    mid = (lo + hi) / 2
    half = (hi - lo) / 2 or 1.0
    # -1 = far left ... 1 = far right
    side = {l.i: (l.xcm - mid) / half for l in leds if l.i < args.leds}
    ys = [l.ycm for l in leds]
    cy = (min(ys) + max(ys)) / 2
    angle = {l.i: math.atan2(l.ycm - cy, l.xcm - mid) for l in leds if l.i < args.leds}
    gap = max(0.0, min(0.9, args.gap))

    def paint(frame, i, c, k=1.0):
        frame[i * 3:i * 3 + 3] = bytes(int(v * k + b0 * (1 - k)) for v, b0 in zip(c, bg))

    def zone(s):
        """0 = left, 1 = middle, 2 = right third; None = the dark gap between them."""
        if s < -1 / 3 - gap / 2:
            return 0
        if s > 1 / 3 + gap / 2:
            return 2
        if -1 / 3 + gap / 2 < s < 1 / 3 - gap / 2:
            return 1
        return None

    def render3(t):
        """Three colours: the left, middle and right thirds take turns."""
        frame = common.new_frame(args)
        cycle = t * args.speed
        colours = (left_c, middle_c, right_c)
        for i, s in side.items():
            z = zone(s)
            if z is None:
                continue
            if args.mode == "flash":            # each third flashes twice, one after the other
                if int(cycle * 12) % 12 in (z * 4, z * 4 + 2):
                    paint(frame, i, colours[z])
            elif args.mode == "wigwag":         # one third at a time
                if int(cycle * 3) % 3 == z:
                    paint(frame, i, colours[z])
            else:                               # rotate: one beam turning, coloured by the third it is in
                d = abs((angle[i] - cycle * 2 * math.pi + math.pi) % (2 * math.pi) - math.pi)
                k = max(0.0, 1 - d / math.radians(args.beam))
                if k > 0:
                    paint(frame, i, colours[z], k)
        return frame

    cols, rows = max(1, int(args.cols)), max(1, int(args.rows))
    y_lo, y_span = min(ys), (max(ys) - min(ys)) or 1.0
    x_span = (hi - lo) or 1.0
    grid_colours = [left_c] + ([middle_c] if middle_c is not None else []) + [right_c]

    def cell_of(l):
        """(colour group, inside the dark gap) of an LED on the checkerboard."""
        fx = (l.xcm - lo) / x_span * cols
        fy = (l.ycm - y_lo) / y_span * rows
        c, r = min(cols - 1, int(fx)), min(rows - 1, int(fy))
        # the gap is a dark border around every cell, gap / 2 of a cell on each side
        edge = min(fx - c, c + 1 - fx, fy - r, r + 1 - fy) if gap > 0 else 1.0
        return (c + r) % len(grid_colours), edge < gap / 2
    cells = {l.i: cell_of(l) for l in leds if l.i < args.leds}

    def render_grid(t):
        """The checkerboard: colour groups flash, swap or catch the beam in turn."""
        frame = common.new_frame(args)
        cycle = t * args.speed
        n = len(grid_colours)
        for i, (z, in_gap) in cells.items():
            if in_gap:
                continue
            if args.mode == "flash":            # each colour flashes twice, one after the other
                step = int(cycle * 4 * n) % (4 * n)
                if step in (z * 4, z * 4 + 2):
                    paint(frame, i, grid_colours[z])
            elif args.mode == "wigwag":
                if int(cycle * n) % n == z:
                    paint(frame, i, grid_colours[z])
            else:
                d = abs((angle[i] - cycle * 2 * math.pi + math.pi) % (2 * math.pi) - math.pi)
                k = max(0.0, 1 - d / math.radians(args.beam))
                if k > 0:
                    paint(frame, i, grid_colours[z], k)
        return frame

    def render(t):
        frame = common.new_frame(args)
        cycle = t * args.speed
        if args.mode == "flash":
            step = int(cycle * 12) % 12
            for i, s in side.items():
                if s < -gap and step in FLASH_LEFT:
                    paint(frame, i, left_c)
                elif s > gap and step in FLASH_RIGHT:
                    paint(frame, i, right_c)
                elif step in FLASH_WHITE and args.white > 0 and abs(s) <= max(gap, 0.15):
                    paint(frame, i, white, args.white)
        elif args.mode == "wigwag":
            left_on = int(cycle * 2) % 2 == 0
            for i, s in side.items():
                if s < -gap and left_on:
                    paint(frame, i, left_c)
                elif s > gap and not left_on:
                    paint(frame, i, right_c)
        else:                                       # rotate: two beams, one per colour, turning around the middle
            beam = cycle * 2 * math.pi
            width = math.radians(args.beam)
            for i, a in angle.items():
                c = left_c if side[i] < 0 else right_c
                # the beam turns in each half; brightness falls off with the angle to the beam
                d = abs((a - beam * (1 if side[i] < 0 else -1) + math.pi) % (2 * math.pi) - math.pi)
                k = max(0.0, 1 - d / width)
                if k > 0:
                    paint(frame, i, c, k)
        return frame

    if cols > 1 or rows > 1:
        return render_grid
    return render3 if middle_c is not None else render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--mode", choices=["flash", "wigwag", "rotate"], default="flash",
                    help="flash: double flashes side to side; wigwag: halves swap; rotate: turning beams")
    ap.add_argument("--left", default="ff0000", help="colour of the left half (name or RRGGBB)")
    ap.add_argument("--right", default="0030ff", help="colour of the right half (name or RRGGBB)")
    ap.add_argument("--middle", default="none",
                    help="a third colour for the middle (name or RRGGBB); none = two colours")
    ap.add_argument("--cols", type=int, default=1,
                    help="checkerboard columns; more than 1 column or row turns the halves into a checkerboard")
    ap.add_argument("--rows", type=int, default=1, help="checkerboard rows (3 x 3 is a good start)")
    ap.add_argument("--speed", type=float, default=1.0, help="cycles per second")
    ap.add_argument("--white", type=float, default=0.8, help="white burst in the middle between flashes, 0 = none")
    ap.add_argument("--gap", type=float, default=0.05, help="dark strip in the middle, 0-1 of the half width")
    ap.add_argument("--beam", type=float, default=50.0, help="rotate mode: beam width in degrees")
    args = ap.parse_args()

    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
