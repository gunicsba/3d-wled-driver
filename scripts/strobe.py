"""Strobe: short flashes on random clusters of LEDs to a beat, streamed over DDP.

Only a share of the LEDs flashes at a time, so it stays bright without pulling the power of all LEDs on.

    python scripts/strobe.py
    python scripts/strobe.py --bpm 140 --share 0.3 --colors ffffff
    python scripts/strobe.py --colors xmas --cluster 20

Host, LED count, map and boundaries live in scripts/config.py.
"""
import random

import common

PALETTES = {"xmas": "ff0000,00c800,ffffff,ffb000", "police": "ff0000,0030ff",
            "party": "ff0000,ffa000,ffff00,00ff00,00ffff,0030ff,ff00ff"}


def build(leds, args):
    spec = PALETTES.get(str(args.colors).strip().lower(), args.colors)
    colours = [common.parse_colour(c) for c in str(spec).split(",") if c.strip()] or [(255, 255, 255)]
    numbers = sorted(l.i for l in leds if l.i < args.leds)
    size = max(1, int(args.cluster))
    # neighbouring LED numbers are next to each other on the strip, so a cluster is one short piece of strip
    clusters = [numbers[k:k + size] for k in range(0, len(numbers), size)]
    beat = 60.0 / max(1.0, args.bpm)
    flash = max(0.01, args.flash / 1000.0)
    state = {"beat": -1, "lit": []}

    def render(t):
        frame = common.new_frame(args)
        n = int(t / beat)
        if n != state["beat"]:                      # a new beat: pick new clusters and colours
            state["beat"] = n
            k = max(1, round(len(clusters) * max(0.0, min(1.0, args.share))))
            pick = random.sample(clusters, min(k, len(clusters)))
            same = random.choice(colours)
            state["lit"] = [(c, same if args.one_colour else random.choice(colours)) for c in pick]
        if t - n * beat <= flash:
            for cluster, colour in state["lit"]:
                px = bytes(colour)
                for i in cluster:
                    frame[i * 3:i * 3 + 3] = px
        return frame

    return render


def main():
    ap = common.parser(__doc__)
    ap.add_argument("--bpm", type=float, default=240.0, help="flashes per minute")
    ap.add_argument("--flash", type=float, default=60.0, help="how long each flash stays on, in ms")
    ap.add_argument("--share", type=float, default=0.25, help="share of the LEDs that flash each time, 0-1")
    ap.add_argument("--cluster", type=int, default=10, help="LEDs in one flashing piece of strip")
    ap.add_argument("--colors", default="ffffff",
                    help="comma separated colours, or a palette: xmas, police, party")
    ap.add_argument("--one-colour", action="store_true", help="all clusters of one flash share a colour")
    args = ap.parse_args()

    common.run(args, build(common.leds_from_args(args), args))


if __name__ == "__main__":
    main()
