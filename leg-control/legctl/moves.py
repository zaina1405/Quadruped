"""Hardcoded moves. Each is one looping cycle: u in [0, 1) -> foot offset (dx, dy, dz) in mm
from the standing pose. Offsets must join up smoothly between u = 1 and u = 0.

To add a move, write a function and add it to MOVES. The app checks every point against
your calibrated limits, and shrinks or slows the move until it fits.
"""
from math import cos, pi, sin


def gait(duty, step, lift):
    """Foot path for walking: `duty` is the share of the cycle spent on the ground."""
    def path(u):
        if u < duty:                                   # stance: foot slides back at constant speed
            return step * (0.5 - u / duty), 0, 0
        s = (u - duty) / (1 - duty)                    # swing: lift, come forward, set down
        m = -step * (1 - duty) / duty                  # matching stance speed at both ends avoids a jerk
        x = (-step / 2 * (2*s**3 - 3*s**2 + 1) + m * (s**3 - 2*s**2 + s)
             + step / 2 * (-2*s**3 + 3*s**2) + m * (s**3 - s**2))
        return x, 0, lift * sin(pi * s) ** 2
    return path


def wave(u):
    """Paw held up and out in front, swinging side to side twice per cycle."""
    return 60, 28 * sin(4 * pi * u), 34 + 5 * cos(4 * pi * u)


def bounce(u):
    return 0, 0, 17 * (1 - cos(2 * pi * u))


def circle(u):
    return 22 * sin(2 * pi * u), 0, 18 * (1 - cos(2 * pi * u))


def sway(u):
    return 0, 24 * sin(2 * pi * u), 0


def paw(u):
    """Digs at the ground: reach out, drag back."""
    a = 2 * pi * u
    return 20 + 38 * cos(a), 0, 14 + 14 * sin(a)


# key: (label, description, seconds per cycle at 1x, path)
MOVES = {
    "wave": ("Wave", "Paw up, side to side", 1.8, wave),
    "trot": ("Trot step", "Half the cycle on the ground", 0.9, gait(0.5, 52, 30)),
    "walk": ("Walk step", "Three quarters on the ground", 1.8, gait(0.75, 56, 28)),
    "march": ("March", "Trot in place", 0.8, gait(0.5, 0, 34)),
    "bounce": ("Bounce", "Squat up and down", 1.2, bounce),
    "paw": ("Paw the ground", "Reach out and drag back", 1.0, paw),
    "circle": ("Circle", "Smooth hip and knee test", 1.6, circle),
    "sway": ("Sway", "Side to side, tests the abduction servo", 1.8, sway),
}


def outlines(points=48):
    """Each move's foot path as seen from its busiest side, for the icons on the page."""
    out = {}
    for key, (_, _, _, path) in MOVES.items():
        pts = [path(i / points) for i in range(points)]
        spread = [max(p[a] for p in pts) - min(p[a] for p in pts) for a in (0, 1)]
        across = 1 if spread[1] > spread[0] else 0
        out[key] = [[round(p[across], 1), round(p[2], 1)] for p in pts]
    return out
