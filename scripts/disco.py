"""Disco floor: the tractor cut into squares that each flash a random colour on every beat.

    python scripts/disco.py
    python scripts/disco.py --bpm 128 --cell 40 --colors xmas --dark 0.6

Host, LED count, map and boundaries live in scripts/config.py.
"""
import random

import common

PALETTES = {"xmas": "ff0000,00c800,ffffff,ffb000", "police": "ff0000,0030ff,ffffff",
            "party": "ff0000,ffa000,ffff00,00ff00,00ffff,0030ff,ff00ff"}


def build(leds, args):
    spec = PALETTES.get(str(args.colors).strip().lower(), args.colors)
    colours = [common.parse_colour(c) for c in str(spec).split(",") if c.strip()] or [(255, 255, 255)]
    cell = max(1.0, args.cell)
    cells = {}
    for l in leds:
        if l.i < args.leds:
            cells.setdefault((int(l.xcm // cell), int(l.ycm // cell)), []).append(l.i)
    cells = list(cells.values())
    beat = 60.0 / max(1.0, args.bpm)
    state = {"beat": -1, "lit": []}

    def render(t):
        frame = common.new_frame(args)
        n = int(t / beat)
        if n != state["beat"]:                      # a new beat: every square picks a colour or stays dark
            state["beat"] = n
            state["lit"] = [(c, random.choice(colours)) for c in cells if random.random() >= args.dark]
        # each square fades from full to half over the beat, so the beat stays visible
        k = 1.0 - 0.5 * min(1.0, (t - n * beat) / beat) if args.fade else 1.0
        for members, colour in state["lit"]:
            px = bytes(int(v * k) for v in colour)
            for i in members:
                frame[i * 3:i * 3 + 3] = px
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--bpm", type=float, default=120.0, help="beats per minute: the squares change on every beat")
    ap.add_argument("--cell", type=float, default=35.0, help="size of a square in cm")
    ap.add_argument("--dark", type=float, default=0.5, help="share of the squares that stay dark each beat, 0-1")
    ap.add_argument("--colors", default="party", help="comma separated colours, or a palette: xmas, police, party")
    ap.add_argument("--fade", action="store_true", help="squares fade a little over each beat")
    args = ap.parse_args()

    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
