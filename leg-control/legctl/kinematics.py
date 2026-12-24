"""Leg geometry: foot position <-> joint angles <-> knee servo horn angle.

Frame: x forward (the side the knee points to), y outward from the body, z up.
Origin at the hip pitch axis. The foot point is the centre of the foot ball.

Joint angles, degrees:
  abd   0 = leg plane vertical, + = foot swings outward
  hip   0 = thigh straight down, + = thigh swings forward
  knee  0 = straight leg, negative when bent (for knee_bend_sign = -1)
  horn  knee servo horn relative to the CAD pose. The knee servo does not turn the
        knee directly: servo -> horn -> pushrod -> crank on the shank (a four-bar).
"""
import json
import math


class Unreachable(ValueError):
    """The requested pose is outside what the leg can do."""


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _rot(v, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c * v[0] - s * v[1], s * v[0] + c * v[1])


def _wrap(deg):
    return (deg + 180.0) % 360.0 - 180.0


class Leg:
    # Below this many horn degrees per knee degree the linkage is close to a dead
    # point, where a tiny servo move swings the knee a lot (or it can flip through).
    MIN_SLOPE = 0.15

    def __init__(self, geometry, rod=None):
        """`rod` is the pushrod's length as seen in the side view. Default: worked out from geometry.json."""
        g = self.g = geometry
        self.L1, self.L2 = g["thigh"], g["shank"]
        self.offset = g["abd_offset"]
        self.sign = g["knee_bend_sign"]
        self.S, self.K = g["knee_servo_shaft"], g["knee_joint"]
        self.H0, self.C0 = g["horn_tip"], g["crank_tip"]
        self.phi0 = g["cad_knee_angle"]
        self.horn_len = math.dist(self.H0, self.S)
        self.rod_len = rod or math.sqrt(g["pushrod_length"] ** 2 - g["pushrod_sideways"] ** 2)
        self._branch = _cross(_sub(self.C0, self.S), _sub(self.H0, self.S)) > 0
        h0 = _sub(self.H0, self.S)
        self._th0 = math.degrees(math.atan2(h0[1], h0[0]))
        self.ranges = {n: tuple(r) for n, r in g["ranges"].items()}      # where the CAD parts stay clear
        self.knee_min, self.knee_max = self.ranges["knee"] = self._usable_knee_range()
        ends = (self.horn_from_knee(self.knee_min), self.horn_from_knee(self.knee_max))
        self.horn_min, self.horn_max = min(ends), max(ends)
        self._rising = ends[1] > ends[0]

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(json.load(f))

    # ---- knee linkage ----
    def horn_from_knee(self, knee):
        """Horn angle that holds this knee angle: intersect the horn's circle with the rod's."""
        crank = _rot(_sub(self.C0, self.K), knee - self.phi0)
        v = _sub((self.K[0] + crank[0], self.K[1] + crank[1]), self.S)
        d = math.hypot(*v)
        if d > self.horn_len + self.rod_len or d < abs(self.horn_len - self.rod_len):
            raise Unreachable("the knee pushrod can't reach a bend of %.0f°" % abs(knee))
        a = (self.horn_len ** 2 - self.rod_len ** 2 + d * d) / (2 * d)
        h = math.sqrt(max(self.horn_len ** 2 - a * a, 0.0))
        u = (v[0] / d, v[1] / d)
        if not self._branch:
            h = -h
        tip = (a * u[0] - h * u[1], a * u[1] + h * u[0])
        return _wrap(math.degrees(math.atan2(tip[1], tip[0])) - self._th0)

    def _usable_knee_range(self):
        """Walk out from the CAD pose until the parts touch or the linkage nears a dead point."""
        lo_stop, hi_stop = self.ranges["knee"]
        step = 0.25
        start_slope = self.horn_from_knee(self.phi0 + step) - self.horn_from_knee(self.phi0)

        def walk(direction, stop):
            k = self.phi0
            while (stop - k) * direction >= step:
                nxt = k + direction * step
                try:
                    slope = (self.horn_from_knee(nxt) - self.horn_from_knee(k)) * direction
                except Unreachable:
                    break
                if slope * start_slope <= 0 or abs(slope) / step < self.MIN_SLOPE:
                    break
                k = nxt
            return k

        return walk(-1, lo_stop), walk(1, hi_stop)

    def knee_from_horn(self, horn):
        """Inverse of horn_from_knee. Clamps to the usable range."""
        lo, hi = self.knee_min, self.knee_max
        for _ in range(40):
            mid = (lo + hi) / 2
            if (self.horn_from_knee(mid) < horn) == self._rising:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    def linkage_ratio(self, knee):
        """Knee degrees moved per horn degree. Below 1 the servo gains torque and loses speed."""
        a = max(self.knee_min, knee - 0.5)
        b = min(self.knee_max, knee + 0.5)
        return abs((b - a) / (self.horn_from_knee(b) - self.horn_from_knee(a)))

    # ---- whole leg ----
    def foot(self, abd, hip, knee):
        a, h, k = map(math.radians, (abd, hip, knee))
        x = self.L1 * math.sin(h) + self.L2 * math.sin(h + k)
        down = -(self.L1 * math.cos(h) + self.L2 * math.cos(h + k))
        return (x,
                self.offset * math.cos(a) - down * math.sin(a),
                self.offset * math.sin(a) + down * math.cos(a))

    def joints(self, x, y, z):
        """Foot position -> (abd, hip, knee). Raises Unreachable."""
        dd = y * y + z * z - self.offset ** 2
        if dd <= 0:
            raise Unreachable("that point is too close to the hip")
        depth = math.sqrt(dd)
        abd = _wrap(math.degrees(math.atan2(y, -z) - math.atan2(self.offset, depth)))
        r = math.hypot(x, depth)
        if r > self.L1 + self.L2:
            raise Unreachable("that point is %.0f mm past full stretch" % (r - self.L1 - self.L2))
        c = (r * r - self.L1 ** 2 - self.L2 ** 2) / (2 * self.L1 * self.L2)
        k = self.sign * math.acos(max(-1.0, min(1.0, c)))
        h = math.atan2(x, depth) - math.atan2(self.L2 * math.sin(k), self.L1 + self.L2 * math.cos(k))
        hip, knee = math.degrees(h), math.degrees(k)
        if not self.knee_min - 1e-6 <= knee <= self.knee_max + 1e-6:
            raise Unreachable("the knee linkage can't bend to %.0f°" % abs(knee))
        return abd, hip, knee
