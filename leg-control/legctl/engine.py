"""Everything that decides what pulse each servo gets.

The pulse width (us) is the single source of truth for each joint; angles are worked
out from it. A 50 Hz loop moves each pulse toward its target within speed and
acceleration limits, so no request from the page can make a powered servo jump.

These servos send nothing back. The app knows what it commanded, never where the leg is.
"""
import json
import math
import os
import threading
import time

from .kinematics import Leg, Unreachable
from .moves import MOVES
from .pca9685 import BoardError, PCA9685, SimBoard

JOINTS = ("abd", "hip", "knee")
LABELS = {"abd": "Abduction", "hip": "Hip", "knee": "Knee"}
REF_POSE = {"abd": 0.0, "hip": 45.0}             # knee's is the CAD knee angle
HOME = (0.0, -130.0)                             # standing foot x, z
FIRST_WINDOW = (1000, 2000)                      # jogging range until the user widens it
PAGE_LOST_STOP, PAGE_LOST_RELEASE = 3.0, 60.0    # seconds without hearing from a page
MIN_LIMIT_SPAN = 60                              # us


class Refused(Exception):
    """A request that can't be done, with a message meant for the user."""


class Joint:
    def __init__(self, name, channel):
        self.name, self.channel = name, channel
        self.us = self.target = 1500.0           # shown on screen, and output when powered
        self.v = 0.0
        self.powered = False
        self.last_us = None                      # last pulse really sent
        self.ref_us = self.ref_angle = self.dir = self.min_us = self.max_us = None
        self.ref_ok = False

    SAVED = ("channel", "last_us", "ref_us", "ref_angle", "dir", "ref_ok", "min_us", "max_us")

    @property
    def calibrated(self):
        return self.ref_ok and None not in (self.ref_us, self.ref_angle, self.dir, self.min_us, self.max_us)


class Engine:
    def __init__(self, root, simulate=False):
        self.root = root
        self.lock = threading.RLock()
        self.pushrod = None                      # measured [length, sideways offset], ball centre to ball centre
        self.leg = Leg.load(os.path.join(root, "geometry.json"))
        with open(os.path.join(root, "servo.json")) as f:
            self.servo = json.load(f)
        self.upd = (self.servo["max_us"] - self.servo["min_us"]) / self.servo["travel_deg"]
        self.simulate = simulate
        self.cal_path = os.path.join(root, "calibration-sim.json" if simulate else "calibration.json")
        self.joints = {n: Joint(n, i) for i, n in enumerate(JOINTS)}
        self.move = None
        self.tempo = 1.0
        self.fault = None
        self.notice = None
        self.board = None
        self.last_ping = time.monotonic()
        self._last_health = 0.0
        self._load()
        self._recheck_moves()
        self._pose_screen()
        self.connect()

    # ---- files ----
    def _load(self):
        if os.path.exists(self.cal_path):
            with open(self.cal_path) as f:
                data = json.load(f)
            if data.get("pushrod"):
                self._use_pushrod(data["pushrod"])
            data.pop("pushrod", None)
            for n, saved in data.items():
                for k in Joint.SAVED:
                    setattr(self.joints[n], k, saved.get(k, getattr(self.joints[n], k)))
                if "ref_ok" not in saved:                       # file from before ref_ok existed
                    self.joints[n].ref_ok = saved.get("ref_us") is not None
        elif self.simulate:
            for j in self.joints.values():
                self._fill_nominal(j)

    def _save(self):
        tmp = self.cal_path + ".tmp"
        with open(tmp, "w") as f:
            data = {n: {k: getattr(j, k) for k in Joint.SAVED} for n, j in self.joints.items()}
            json.dump(dict(data, pushrod=self.pushrod), f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.cal_path)

    def _use_pushrod(self, pushrod):
        length, sideways = pushrod
        self.leg = Leg(self.leg.g, math.sqrt(length ** 2 - sideways ** 2))
        self.pushrod = [length, sideways]

    def _fill_nominal(self, j):
        """A made-up but sensible calibration, for simulation and on-screen preview only."""
        j.ref_us, j.ref_angle, j.dir, j.ref_ok = 1500.0, self.ref_pose(j.name), 1, True
        span = {"abd": (-40, 40), "hip": (-30, 90), "knee": self.leg.ranges["knee"]}[j.name]
        ends = [self._us(j, a) for a in span]
        j.min_us, j.max_us = min(ends), max(ends)

    def ref_pose(self, name):
        return self.leg.phi0 if name == "knee" else REF_POSE[name]

    # ---- angle <-> pulse ----
    def _cal(self, j):
        if j.calibrated:
            return j
        stand_in = Joint(j.name, j.channel)
        if j.ref_us is None:
            self._fill_nominal(stand_in)
        else:                                    # part way through setup: use what is known so far
            stand_in.ref_us, stand_in.ref_angle, stand_in.dir = j.ref_us, j.ref_angle, j.dir or 1
            stand_in.min_us, stand_in.max_us = self._cad_window(stand_in)
        return stand_in

    def _drive(self, name, angle):
        """Angle of the servo's own horn: same as the joint's, except through the knee linkage."""
        return self.leg.horn_from_knee(angle) if name == "knee" else angle

    def _us(self, j, angle):
        return j.ref_us + j.dir * self.upd * (self._drive(j.name, angle) - self._drive(j.name, j.ref_angle))

    def _angle(self, j, us):
        drive = self._drive(j.name, j.ref_angle) + (us - j.ref_us) / (j.dir * self.upd)
        return self.leg.knee_from_horn(drive) if j.name == "knee" else drive

    def _limits_deg(self, j):
        return sorted((self._angle(j, j.min_us), self._angle(j, j.max_us)))

    def _pose_to_us(self, angles):
        """(abd, hip, knee) -> pulses, or Refused naming the joint that is out of range."""
        out = {}
        for n, angle in zip(JOINTS, angles):
            c = self._cal(self.joints[n])
            us = self._us(c, angle)
            if not c.min_us - 0.5 <= us <= c.max_us + 0.5:
                lo, hi = self._limits_deg(c)
                sign = self.leg.sign if n == "knee" else 1
                lo, hi = sorted((lo * sign, hi * sign))
                raise Refused("needs the %s at %.0f°, and its range is %.0f° to %.0f°"
                              % (LABELS[n].lower(), angle * sign, lo, hi))
            out[n] = us
        return out

    def _foot_to_us(self, x, y, z):
        try:
            return self._pose_to_us(self.leg.joints(x, y, z))
        except Unreachable as e:
            raise Refused(str(e))

    def _pose_screen(self):
        """Start the on-screen leg standing, or mid-range if standing isn't possible."""
        try:
            pose = self._foot_to_us(HOME[0], self.leg.offset, HOME[1])
        except Refused:
            pose = {n: (self._cal(j).min_us + self._cal(j).max_us) / 2 for n, j in self.joints.items()}
        for n, us in pose.items():
            j = self.joints[n]
            if not j.powered:
                j.us = j.target = us
                j.v = 0.0

    # ---- moves ----
    def _recheck_moves(self):
        self.move_info = {}
        for key, (label, desc, period, path) in MOVES.items():
            info = {"key": key, "label": label, "desc": desc, "ok": False}
            for scale in (1, .9, .8, .7, .6, .5, .4):
                try:
                    pts = [self._move_us(path, scale, i / 200) for i in range(201)]
                except Refused as e:
                    info["why"] = str(e)
                    continue
                peak = max(abs(b[n] - a[n]) * 200 for a, b in zip(pts, pts[1:]) for n in JOINTS)
                info.update(ok=True, scale=scale, path=path, rate=1 / period,
                            max_rate=self.servo["move_speed"] * self.upd / max(peak, 1e-6))
                info.pop("why", None)
                break
            self.move_info[key] = info

    def _move_us(self, path, scale, u):
        dx, dy, dz = path(u % 1.0)
        return self._foot_to_us(HOME[0] + scale * dx, self.leg.offset + scale * dy, HOME[1] + scale * dz)

    # ---- the 50 Hz loop ----
    def run(self, stop_event):
        last = time.monotonic()
        while not stop_event.is_set():
            now = time.monotonic()
            with self.lock:
                try:
                    self.tick(min(now - last, 0.05), now)
                except (OSError, BoardError) as e:
                    self._fail("Lost the servo board: %s. Check its power and wiring, then reconnect." % e)
            last = now
            stop_event.wait(max(0.0, 0.02 - (time.monotonic() - now)))

    def tick(self, dt, now):
        quiet = now - self.last_ping
        powered = [j for j in self.joints.values() if j.powered]
        if quiet > PAGE_LOST_STOP and self.move and not self.move["stopping"]:
            self.move["stopping"] = True
        if quiet > PAGE_LOST_RELEASE and powered:
            self.release()
            self.notice = "Servos were released because no page was open for a minute."
            return
        if powered and now - self._last_health > 1.0:
            self._last_health = now
            if not self.board.healthy():
                raise BoardError("it reset itself, which usually means its 3.3 V dipped")

        if self.move and self.move["stage"] == "run":
            self._advance_move(dt)
        else:
            self._slew(dt)
            if self.move:
                if self.move["stopping"]:
                    self._halt()
                elif all(abs(j.us - j.target) < 0.5 for j in self.joints.values()):
                    self.move["stage"] = "run"

        for j in powered:
            lo, hi = (j.min_us, j.max_us) if j.calibrated else (self.servo["min_us"], self.servo["max_us"])
            j.us = min(max(j.us, lo), hi)
            if j.us != j.last_us:
                self.board.pulse(j.channel, j.us)
                j.last_us = j.us

    def _slew(self, dt):
        live = all(j.calibrated for j in self.joints.values())
        acc = self.servo["accel"] * self.upd
        for j in self.joints.values():
            top = self.servo["slider_speed" if live or not j.powered else "jog_speed"] * self.upd
            gap = j.target - j.us
            want = math.copysign(min(top, math.sqrt(2 * acc * abs(gap))), gap)
            j.v += min(max(want - j.v, -acc * dt), acc * dt)
            step = j.v * dt
            if abs(gap) < 0.5 or (step * gap > 0 and abs(step) >= abs(gap)):
                j.us, j.v = j.target, 0.0
            else:
                j.us += step

    def _advance_move(self, dt):
        m = self.move
        info = self.move_info[m["key"]]
        want = 0.0 if m["stopping"] else min(info["rate"] * self.tempo, info["max_rate"])
        ramp = info["rate"] * dt / 0.5                          # half a second to get up to speed
        m["rate"] += min(max(want - m["rate"], -ramp), ramp)
        if m["stopping"] and m["rate"] <= 1e-6:
            self._halt()
            return
        m["u"] = (m["u"] + m["rate"] * dt) % 1.0
        for n, us in self._move_us(info["path"], info["scale"], m["u"]).items():
            j = self.joints[n]
            j.us = j.target = us

    def _halt(self):
        self.move = None
        for j in self.joints.values():
            j.target, j.v = j.us, 0.0

    def _fail(self, why):
        self.fault = why
        self.move = None
        for j in self.joints.values():
            j.powered = False
        if self.board:
            try:
                self.board.all_off()
            except OSError:
                pass
            self.board.close()
        self.board = None

    # ---- commands from the page ----
    def connect(self):
        with self.lock:
            if self.board:
                return
            try:
                self.board = SimBoard() if self.simulate else PCA9685(self.servo["i2c_bus"], self.servo["i2c_address"])
                self.fault = None
            except BoardError as e:
                self.fault = str(e)

    def _need_board(self):
        if not self.board:
            raise Refused("The servo board isn't connected.")

    def _joint(self, name):
        if name not in self.joints:
            raise Refused("No such joint.")
        return self.joints[name]

    def _powered_joint(self, name):
        j = self._joint(name)
        if not j.powered:
            raise Refused("Power the %s servo first." % LABELS[name].lower())
        return j

    def _power(self, j, us):
        j.us = j.target = float(us)
        j.v = 0.0
        self.board.pulse(j.channel, j.us)
        j.last_us = j.us
        j.powered = True

    def power_joint(self, joint, center=False):
        """Setup only: wake one servo. It snaps to this pulse at full speed; nothing can soften that."""
        self._need_board()
        j = self._joint(joint)
        if j.powered and not center:
            return
        if center and j.calibrated:
            raise Refused("Press Redo setup for this servo before centring it again.")
        self._halt()
        if j.powered:
            j.target = float(self.servo["center_us"])
        else:
            self._power(j, self.servo["center_us"] if center or j.last_us is None else j.last_us)
        self._save()

    def go_live(self):
        """Power all three where they were last told to be, one after another."""
        self._need_board()
        missing = [LABELS[n] for n, j in self.joints.items() if not j.calibrated]
        if missing:
            raise Refused("Finish setup first: " + ", ".join(missing))
        self._halt()
        for j in self.joints.values():
            if not j.powered:
                self._power(j, self.live_start(j))
                time.sleep(0.15)                 # spreads out the inrush current
        self._save()

    def live_start(self, j):
        us = j.last_us if j.last_us is not None else j.ref_us
        return min(max(us, j.min_us), j.max_us)

    def show_start(self):
        """Pose the on-screen leg where go_live will snap the real one."""
        if any(j.powered for j in self.joints.values()):
            return
        self._halt()
        for j in self.joints.values():
            if j.calibrated:
                j.us = j.target = self.live_start(j)

    def release(self, joint=None):
        """Stop the pulses. Never refuses."""
        if joint is None:
            self.move = None
            if self.board:
                self.board.all_off()
            chosen = list(self.joints.values())
        else:
            chosen = [self._joint(joint)]
            if self.board:
                self.board.off(chosen[0].channel)
        was = any(j.powered for j in chosen)
        for j in chosen:
            j.powered, j.target, j.v = False, j.us, 0.0
        if was:
            self._save()

    def jog(self, joint, delta, wide=False):
        j = self._powered_joint(joint)
        self._halt_move_only()
        if j.calibrated:
            lo, hi = j.min_us, j.max_us
        elif j.ref_ok:
            lo, hi = self._cad_window(j)
        else:
            lo, hi = (self.servo["min_us"], self.servo["max_us"]) if wide else FIRST_WINDOW
        want = j.target + max(-50.0, min(50.0, float(delta)))
        j.target = min(max(want, min(lo, j.us)), max(hi, j.us))
        if want < lo or want > hi:
            if j.ref_ok and not j.calibrated:
                raise Refused("That's as far as the CAD allows before parts touch (%.0f° to %.0f°). You can mark this end here. "
                              "If the real leg isn't near that angle, change the angle or direction." % self._shown_range(joint))
            raise Refused("That's the end of this servo's %s range." % ("calibrated" if j.calibrated else "allowed"))

    def _halt_move_only(self):
        if self.move:
            self._halt()

    def _settled(self, j):
        if abs(j.us - j.target) > 0.5:
            raise Refused("Wait for the servo to stop moving.")
        return j.us

    def set_channel(self, joint, channel):
        j = self._joint(joint)
        channel = int(channel)
        if not 0 <= channel <= 15:
            raise Refused("Channels go from 0 to 15.")
        if any(o is not j and o.channel == channel for o in self.joints.values()):
            raise Refused("Another joint already uses channel %d." % channel)
        if j.powered:
            raise Refused("Release this servo before changing its channel.")
        if channel != j.channel:
            j.channel = channel
            self._forget(j)

    # Setup keeps one fact per joint: "at pulse ref_us the joint is at ref_angle, and a longer pulse
    # moves it in direction dir". The screen follows it from the first entry; ref_ok means the user confirmed it.
    def set_here(self, joint, angle):
        """The joint is at `angle` right now."""
        j = self._powered_joint(joint)
        angle, us = float(angle), self._settled(j)
        lo, hi = self.leg.ranges[joint]
        if not lo <= angle <= hi:
            raise Refused("That angle isn't possible for this joint. In the CAD it goes from %.0f° to %.0f°." % self._shown_range(joint))
        j.ref_us, j.ref_angle = us, angle
        self._unconfirm(j)

    def set_direction(self, joint, dir):
        """Which way a longer pulse turns the joint. Moves nothing, only changes what the pulses mean."""
        j = self._joint(joint)
        if dir not in (1, -1):
            raise Refused("Pick which way the joint moves on plus.")
        if j.ref_us is None:
            raise Refused("Set the joint's angle first.")
        if dir != j.dir:
            j.dir = dir
            self._unconfirm(j)

    def confirm_reference(self, joint):
        j = self._powered_joint(joint)
        if j.ref_us is None or j.dir is None:
            raise Refused("Set the angle and the direction first.")
        self._settled(j)
        j.ref_ok = True
        self._changed()

    def edit_reference(self, joint):
        """Back to the angle and direction step, keeping both and leaving the horn where it is."""
        j = self._joint(joint)
        self._halt_move_only()
        self._unconfirm(j)

    def _unconfirm(self, j):
        j.ref_ok, j.min_us, j.max_us = False, None, None
        self._changed()

    def _shown_range(self, joint):
        sign = self.leg.sign if joint == "knee" else 1
        return tuple(sorted(a * sign for a in self.leg.ranges[joint]))

    def _cad_window(self, j):
        """Pulses that keep the joint where the CAD parts stay clear."""
        lo, hi = sorted(self._us(j, a) for a in self.leg.ranges[j.name])
        return max(lo, self.servo["min_us"]), min(hi, self.servo["max_us"])

    def mark_limit(self, joint, end):
        """`end` is the joint's own end: "low" is its smallest angle, "high" its largest."""
        j = self._powered_joint(joint)
        if j.calibrated:
            raise Refused("Press Change setup to move the ends.")
        if not j.ref_ok:
            raise Refused("Save the joint's angle first.")
        if end not in ("low", "high"):
            raise Refused("Unknown end.")
        us = self._settled(j)
        lo, hi = self._cad_window(j)
        if not lo - 1 <= us <= hi + 1:
            raise Refused("In the CAD, parts touch outside %.0f° to %.0f°. Come back inside that." % self._shown_range(joint))
        is_max = (end == "high") == (j.dir > 0)
        other = j.min_us if is_max else j.max_us
        if other is not None and (us - other if is_max else other - us) < MIN_LIMIT_SPAN:
            raise Refused("This is on top of the other end, or past it. Move further away before marking.")
        setattr(j, "max_us" if is_max else "min_us", us)
        self._changed()

    def set_pushrod(self, length, sideways):
        """Real pushrod, ball centre to ball centre, and how far apart sideways those centres sit."""
        if self.joints["knee"].powered:
            raise Refused("Release the knee servo before changing the pushrod.")
        length, sideways = float(length), float(sideways)
        if not 0 <= sideways < length:
            raise Refused("The sideways distance has to be smaller than the length.")
        seen = math.sqrt(length ** 2 - sideways ** 2)
        if not 48 <= seen <= 65:
            raise Refused("That makes the pushrod %.0f mm long from the side, and this linkage needs 48 to 65. Check both numbers." % seen)
        self._halt_move_only()
        self._use_pushrod([length, sideways])
        self._changed()

    def reset_joint(self, joint):
        j = self._joint(joint)
        self._halt_move_only()
        self._forget(j)

    def _forget(self, j):
        j.ref_us = j.ref_angle = j.dir = j.min_us = j.max_us = None
        j.ref_ok = False
        if not j.powered:
            j.last_us = None
        self._changed()

    def _changed(self):
        self._save()
        self._recheck_moves()
        self._pose_screen()

    def _can_drive(self):
        on = [j for j in self.joints.values() if j.powered]
        if on and not (len(on) == 3 and all(j.calibrated for j in on)):
            raise Refused("Only some servos are powered. Go live, or release them to use the on-screen leg.")

    def _aim(self, pulses):
        self._can_drive()
        self._halt_move_only()
        for n, us in pulses.items():
            self.joints[n].target = us

    def set_angle(self, joint, angle):
        self._joint(joint)
        self._can_drive()
        c = self._cal(self.joints[joint])
        lo, hi = self._limits_deg(c)
        self._aim({joint: min(max(self._us(c, min(max(float(angle), lo), hi)), c.min_us), c.max_us)})

    def set_foot(self, x, y, z):
        self._aim(self._foot_to_us(float(x), float(y), float(z)))

    def home(self):
        self.set_foot(HOME[0], self.leg.offset, HOME[1])

    def play(self, move):
        self._can_drive()
        info = self.move_info.get(move)
        if not info:
            raise Refused("No such move.")
        if not info["ok"]:
            raise Refused("%s %s." % (info["label"], info["why"]))
        self._halt_move_only()
        for n, us in self._move_us(info["path"], info["scale"], 0).items():
            self.joints[n].target = us
        self.move = {"key": move, "stage": "approach", "u": 0.0, "rate": 0.0, "stopping": False}

    def stop(self):
        """Ease a move to a halt, or hold where we are. Servos stay powered."""
        if self.move:
            self.move["stopping"] = True
        else:
            self._halt()

    def set_tempo(self, value):
        self.tempo = min(max(float(value), 0.2), 2.0)

    def ping(self):
        self.last_ping = time.monotonic()

    def dismiss(self):
        self.notice = None

    COMMANDS = ("connect power_joint go_live show_start release jog set_channel set_here set_direction "
                "confirm_reference edit_reference mark_limit "
                "set_pushrod reset_joint set_angle set_foot home play stop set_tempo ping dismiss").split()

    def command(self, name, args):
        if name not in self.COMMANDS:
            raise Refused("Unknown command.")
        if any(isinstance(v, float) and not math.isfinite(v) for v in args.values()):
            raise Refused("Bad values for %s." % name)
        with self.lock:
            try:
                getattr(self, name)(**args)
            except (OSError, BoardError) as e:
                self._fail("Lost the servo board: %s" % e)
                raise Refused(self.fault)
            except (TypeError, ValueError):
                raise Refused("Bad values for %s." % name)

    def close(self):
        with self.lock:
            try:
                self.release()
            except OSError:
                print("Couldn't reach the servo board to switch it off. Turn the servo supply off.")
            finally:
                if self.board:
                    self.board.close()
                    self.board = None

    # ---- what the page sees ----
    def _marked(self, j):
        """Angles of the marked ends as [low, high], None where not marked."""
        ends = [None if us is None or j.dir is None else round(self._angle(j, us), 1) for us in (j.min_us, j.max_us)]
        return ends if (j.dir or 1) > 0 else ends[::-1]

    def state(self):
        with self.lock:
            joints, angles = [], []
            for n, j in self.joints.items():
                c = self._cal(j)
                angle = self._angle(c, j.us)
                angles.append(angle)
                joints.append({
                    "name": n, "label": LABELS[n], "channel": j.channel, "powered": j.powered,
                    "calibrated": j.calibrated, "us": round(j.us, 1), "angle": round(angle, 2),
                    "target": round(self._angle(c, j.target), 2), "limits": self._limits_deg(c),
                    "ref": self.ref_pose(n), "hasRef": j.ref_us is not None, "refOk": j.ref_ok,
                    "dir": j.dir, "ends": self._marked(j), "min": j.min_us, "max": j.max_us, "cad": self.leg.ranges[n], "moving": abs(j.us - j.target) > 0.5,
                })
            abd, hip, knee = angles
            m = self.move
            moves = [{"key": i["key"], "label": i["label"], "desc": i["desc"], "ok": i["ok"], "why": i.get("why"),
                      "scale": i.get("scale"), "maxTempo": round(i["max_rate"] / i["rate"], 2) if i["ok"] else None}
                     for i in self.move_info.values()]
            return {
                "sim": self.simulate, "connected": self.board is not None, "fault": self.fault,
                "notice": self.notice, "joints": joints, "horn": round(self.leg.horn_from_knee(knee), 2),
                "pushrod": self.pushrod, "rod": round(self.leg.rod_len, 2),
                "ratio": round(self.leg.linkage_ratio(knee), 2),
                "foot": [round(c, 1) for c in self.leg.foot(abd, hip, knee)],
                "live": all(j.powered and j.calibrated for j in self.joints.values()),
                "ready": all(j.calibrated for j in self.joints.values()),
                "move": m and {"key": m["key"], "stopping": m["stopping"], "u": round(m["u"], 3)}, "tempo": self.tempo, "moves": moves,
            }
