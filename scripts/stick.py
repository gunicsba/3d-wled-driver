"""The dancing stick figure, shared by music.py (dancing to the music) and stickman.py (dancing to a tempo)."""
import math


# A pose is 10 numbers: right arm (upper, fore), left arm (upper, fore), right leg (thigh, shin),
# left leg (thigh, shin) as angles in degrees (0 = pointing right, 90 = up, -90 = down; "right" is the
# screen's right), then the lean of the body in degrees (+ = to the right) and how high it jumps (design cm).
POSES = [
    (-80, -85, -100, -95, -84, -88, -96, -92, 0, 0),         # 0 stand (used when the music stops)
    (70, 85, 110, 95, -80, -88, -100, -92, 0, 6),            # 1 hands up
    (50, 50, -130, -130, -65, -85, -112, -95, 6, 0),         # 2 disco point
    (5, 5, 175, 175, -88, -90, -130, -155, 0, 2),            # 3 arms out, left leg kicks
    (5, 5, 175, 175, -50, -25, -92, -90, 0, 2),              # 4 arms out, right leg kicks
    (80, 115, -100, -95, -84, -90, -96, -90, -4, 0),         # 5 wave
    (-25, -5, 205, 185, -55, -95, -125, -85, 0, -14),        # 6 squat
    (65, 65, 115, 115, -70, -130, -110, -50, 0, 22),         # 7 jump
]
THIGH, SHIN, TORSO, NECK, UPPER, FORE, HEAD_R = 42, 43, 38, 16, 18, 16, 11   # design cm (a 150 cm figure)


def smooth01(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def cur_pose(state, t):
    """The pose now: easing from the previous pose to the target over ~0.22 s."""
    old, new, t0 = state["pose"]
    k = smooth01((t - t0) / 0.22)
    return tuple(o + (n - o) * k for o, n in zip(old, new))


def figure(a, S, cx, floor_y, bounce):
    """Stick figure for pose angles `a`: returns (line segments, head (x, y, radius)); scale S, feet on floor_y."""
    ru, rf, lu, lf, rt, rs, lt, ls, lean, jump = a

    def vec(length, deg):
        return length * S * math.cos(math.radians(deg)), length * S * math.sin(math.radians(deg))

    def chain(x, y, l1, a1, l2, a2):                      # joint and end point of a two-bone limb
        j = (x + vec(l1, a1)[0], y + vec(l1, a1)[1])
        return j, (j[0] + vec(l2, a2)[0], j[1] + vec(l2, a2)[1])

    rk, rfoot = chain(0, 0, THIGH, rt, SHIN, rs)          # legs relative to the hip, to plant the lower foot
    lk, lfoot = chain(0, 0, THIGH, lt, SHIN, ls)
    hip = (cx, floor_y - min(rfoot[1], lfoot[1]) + (jump + bounce) * S)
    tdir = 90 - lean
    neck = (hip[0] + vec(TORSO, tdir)[0], hip[1] + vec(TORSO, tdir)[1])
    head = (neck[0] + vec(NECK, 90 - lean * 1.3)[0], neck[1] + vec(NECK, 90 - lean * 1.3)[1], HEAD_R * S)
    sh = (neck[0] - vec(3, tdir)[0], neck[1] - vec(3, tdir)[1])
    segs = [(hip[0], hip[1], neck[0], neck[1])]
    for l1, a1, l2, a2 in ((UPPER, ru, FORE, rf), (UPPER, lu, FORE, lf)):
        elbow, hand = chain(sh[0], sh[1], l1, a1, l2, a2)
        segs += [(sh[0], sh[1], elbow[0], elbow[1]), (elbow[0], elbow[1], hand[0], hand[1])]
    for t1, s1 in ((rt, rs), (lt, ls)):
        knee, foot = chain(hip[0], hip[1], THIGH, t1, SHIN, s1)
        segs += [(hip[0], hip[1], knee[0], knee[1]), (knee[0], knee[1], foot[0], foot[1])]
    return segs, head
