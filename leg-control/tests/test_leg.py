"""Run from leg-control/ with: python3 -m unittest discover tests"""
import math
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from legctl import pca9685
from legctl.engine import Engine, HOME, JOINTS, Refused
from legctl.kinematics import Leg, Unreachable
from legctl.moves import MOVES
from legctl.pca9685 import BoardError, PCA9685, SimBoard


class RecordingBoard(SimBoard):
    simulated = False

    def __init__(self):
        super().__init__()
        self.log, self.ok = [], True

    def pulse(self, ch, us):
        self.log.append((ch, us))
        super().pulse(ch, us)

    def healthy(self):
        return self.ok


class Kinematics(unittest.TestCase):
    def setUp(self):
        self.leg = Leg.load(os.path.join(ROOT, "geometry.json"))

    def test_matches_original_simulator(self):
        """Same math as the HTML simulator, checked with the dimensions it used."""
        old = Leg(dict(self.leg.g, thigh=87.04, shank=95.11, abd_offset=0, knee_servo_shaft=[302.2, -3.5],
                       knee_joint=[342.7, -44.5], horn_tip=[342, 0], crank_tip=[373.6, -43.8],
                       ranges=dict(self.leg.g["ranges"], knee=[-150, 0])), math.dist((342, 0), (373.6, -43.8)))
        # (x, z) -> hip, knee, knee servo; produced by the simulator's own JavaScript
        ref = {(0, -75): (71.44, -131.62, -25.58), (0, -130): (47.01, -89.04, 0.72),
               (0, -180): (9.21, -17.64, 54.27), (-90, -130): (-3.44, -59.60, 23.37),
               (35, -112): (70.33, -99.92, -7.18), (-35, -130): (29.64, -84.79, 3.90)}
        for (x, z), want in ref.items():
            _, hip, knee = old.joints(x, 0, z)
            for got, w in zip((hip, knee, old.horn_from_knee(knee)), want):
                self.assertAlmostEqual(got, w, delta=0.01)

    def test_matches_cad_linkage_table(self):
        # knee -> horn, worked out separately from the Fusion measurements
        table = {-110: 35.9, -100: 42.7, -90: 50.0, -80: 57.7, -70: 65.5, -60: 73.3, -50: 81.1, -40: 88.7, -30: 96.1, -20: 103.1, -10: 109.4}
        drawn = Leg(self.leg.g, 53.91)
        for knee, horn in table.items():
            self.assertAlmostEqual(drawn.horn_from_knee(knee), horn - 50.0, delta=0.12)
        real = {-118: 41.5, -90: 59.0, -60: 81.4, -30: 104.8, -10: 119.5}       # 65 mm rod, 26 mm sideways
        for knee, horn in real.items():
            self.assertAlmostEqual(self.leg.horn_from_knee(knee), horn - 50.0, delta=0.12)

    def test_every_plausible_pushrod_works(self):
        for rod in range(48, 66):
            leg = Leg(self.leg.g, rod)
            print(rod, leg.knee_min, leg.knee_max, round(leg.horn_max - leg.horn_min, 1)) if os.environ.get("SHOW") else None
            self.assertLess(leg.knee_min, -100)
            self.assertGreater(leg.knee_max, -30)

    def test_round_trips(self):
        for p in [(10, 5, -130), (-40, 90, -120), (60, 30, -100)]:
            self.assertLess(math.dist(self.leg.foot(*self.leg.joints(*p)), p), 1e-6)

    def test_linkage_inverse(self):
        k = self.leg.knee_min
        while k <= self.leg.knee_max:
            self.assertAlmostEqual(self.leg.knee_from_horn(self.leg.horn_from_knee(k)), k, delta=0.01)
            k += 2

    def test_out_of_reach(self):
        with self.assertRaises(Unreachable):
            self.leg.joints(0, 0, -200)

    def test_moves_loop_without_a_jump(self):
        for key, (_, _, _, path) in MOVES.items():
            for i in range(1000):
                self.assertLess(math.dist(path(i / 1000), path((i + 1) / 1000 % 1)), 1.0, key)


class EngineCase(unittest.TestCase):
    simulate = False

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for f in ("geometry.json", "servo.json"):
            shutil.copy(os.path.join(ROOT, f), self.dir)
        self.e = self.engine()

    def engine(self):
        real = Engine.connect
        Engine.connect = lambda s: setattr(s, "board", RecordingBoard())
        try:
            e = Engine(self.dir, self.simulate)
        finally:
            Engine.connect = real
        self.now = e.last_ping
        return e

    def run_for(self, seconds, ping=True):
        for _ in range(round(seconds / 0.02)):
            self.now += 0.02
            if ping:
                self.e.last_ping = self.now
            self.e.tick(0.02, self.now)

    def jog(self, joint, total):
        while abs(total) > 0:
            d = max(-50, min(50, total))
            self.e.command("jog", {"joint": joint, "delta": d})
            total -= d
        self.run_for(8)

    def calibrate(self, dirs=(1, 1, 1), spans=((-250, 250), (-300, 290), (-115, 395))):
        for n, d, (lo, hi) in zip(JOINTS, dirs, spans):
            self.e.command("power_joint", {"joint": n, "center": True})
            self.run_for(0.1)
            self.reference(n, self.e.ref_pose(n), d)
            self.jog(n, d * lo)
            self.e.command("mark_limit", {"joint": n, "end": "low"})
            self.jog(n, d * (hi - lo))
            self.e.command("mark_limit", {"joint": n, "end": "high"})

    def reference(self, joint, angle, dir):
        self.e.command("set_here", {"joint": joint, "angle": angle})
        self.e.command("set_direction", {"joint": joint, "dir": dir})
        self.e.command("confirm_reference", {"joint": joint})

    def angle(self, joint):
        return next(j["angle"] for j in self.e.state()["joints"] if j["name"] == joint)


class Uncalibrated(EngineCase):
    def test_no_pulse_until_asked(self):
        self.run_for(1)
        self.e.command("play", {"move": "trot"})
        self.run_for(3)
        self.assertEqual(self.e.board.log, [])

    def test_cannot_go_live(self):
        with self.assertRaises(Refused):
            self.e.command("go_live", {})
        self.assertEqual(self.e.board.log, [])

    def test_only_the_chosen_servo_wakes_and_moves_block(self):
        self.e.command("power_joint", {"joint": "hip", "center": True})
        self.run_for(1)
        self.assertEqual(self.e.board.out, {1: 1500.0})
        for cmd, args in (("play", {"move": "wave"}), ("set_foot", {"x": 0, "y": 46, "z": -120}), ("home", {})):
            with self.assertRaises(Refused):
                self.e.command(cmd, args)

    def test_jog_stays_in_first_window_unless_widened(self):
        self.e.command("power_joint", {"joint": "abd", "center": True})
        with self.assertRaises(Refused):
            for _ in range(20):
                self.e.command("jog", {"joint": "abd", "delta": 50})
        self.run_for(10)
        self.assertEqual(self.e.board.out[0], 2000)
        self.e.command("jog", {"joint": "abd", "delta": 50, "wide": True})
        self.run_for(2)
        self.assertEqual(self.e.board.out[0], 2050)

    def test_screen_follows_direction_before_the_ends_are_marked(self):
        e = self.e
        e.command("power_joint", {"joint": "knee", "center": True})
        self.run_for(.1)
        e.command("set_here", {"joint": "knee", "angle": -90})
        self.jog("knee", 50)                               # nudge first, then say it bends more
        e.command("set_direction", {"joint": "knee", "dir": -1})
        bent = self.angle("knee")
        self.assertLess(bent, -95)
        e.command("confirm_reference", {"joint": "knee"})
        self.assertAlmostEqual(self.angle("knee"), bent)
        self.jog("knee", -150)
        self.assertGreater(self.angle("knee"), -80)
        out = dict(e.board.out)
        e.command("set_direction", {"joint": "knee", "dir": 1})      # flipping never moves the servo
        self.run_for(1)
        self.assertEqual(e.board.out, out)
        self.assertLess(self.angle("knee"), -100)

    def test_nudging_before_saving_keeps_the_angle_true(self):
        self.e.command("power_joint", {"joint": "hip", "center": True})
        self.run_for(.1)
        self.e.command("set_here", {"joint": "hip", "angle": 45})
        self.jog("hip", 100)
        self.e.command("set_direction", {"joint": "hip", "dir": -1})
        self.e.command("confirm_reference", {"joint": "hip"})
        self.assertAlmostEqual(self.angle("hip"), 45 - 100 / self.e.upd, delta=0.1)

    def test_jog_stops_where_cad_parts_touch_and_that_end_can_be_marked(self):
        for d in (1, -1):
            e = self.e = self.engine()
            e.command("power_joint", {"joint": "knee", "center": True})
            self.run_for(.1)
            self.reference("knee", -90, d)
            for sign, end, stop in ((-1, "low", -118), (1, "high", -10)):
                with self.assertRaisesRegex(Refused, "CAD"):
                    for _ in range(40):
                        e.command("jog", {"joint": "knee", "delta": d * sign * 50, "wide": True})
                self.run_for(10)
                self.assertAlmostEqual(self.angle("knee"), stop, delta=0.1)
                e.command("mark_limit", {"joint": "knee", "end": end})
            self.assertTrue(e.joints["knee"].calibrated)
            e.command("release", {})
            e.command("reset_joint", {"joint": "knee"})

    def test_changing_setup_keeps_the_horn_position(self):
        self.calibrate()
        e = self.e
        before, out = self.angle("knee"), dict(e.board.out)
        e.command("edit_reference", {"joint": "knee"})
        self.assertAlmostEqual(self.angle("knee"), before, delta=0.1)
        self.assertEqual(e.board.out, out)
        with self.assertRaises(Refused):
            e.command("go_live", {})

    def test_reads_calibration_saved_by_the_first_version(self):
        self.calibrate()
        import json
        with open(self.e.cal_path) as f:
            data = json.load(f)
        for n in JOINTS:
            del data[n]["ref_ok"]
        with open(self.e.cal_path, "w") as f:
            json.dump(data, f)
        self.assertTrue(self.engine().state()["ready"])


class Calibrated(EngineCase):
    dirs = (1, 1, 1)

    def setUp(self):
        super().setUp()
        self.calibrate(self.dirs)
        self.e.command("go_live", {})
        self.e.board.log.clear()

    def check_log(self, top):
        """No pulse outside limits, and no servo faster than `top` deg/s."""
        last = {}
        for ch, us in self.e.board.log:
            j = self.e.joints[JOINTS[ch]]
            self.assertTrue(j.min_us <= us <= j.max_us)
            if ch in last:
                self.assertLessEqual(abs(us - last[ch]) / self.e.upd / 0.02, top * 1.02)
            last[ch] = us

    def test_every_move_stays_in_limits_and_speed(self):
        self.e.command("set_tempo", {"value": 2})
        for key, info in self.e.move_info.items():
            self.assertTrue(info["ok"], (key, info.get("why")))
            self.e.command("play", {"move": key})
            self.run_for(6)
            self.assertEqual(self.e.move["stage"], "run")
            self.e.command("stop", {})
            self.run_for(1)
            self.assertIsNone(self.e.move)
        self.check_log(self.e.servo["move_speed"])

    def test_foot_goes_where_asked(self):
        self.e.command("set_foot", {"x": 20, "y": 56, "z": -125})
        self.run_for(5)
        self.assertLess(math.dist(self.e.state()["foot"], (20, 56, -125)), 0.2)
        self.check_log(self.e.servo["slider_speed"])

    def test_out_of_range_request_names_the_joint(self):
        with self.assertRaisesRegex(Refused, "abduction"):
            self.e.command("set_foot", {"x": 0, "y": 150, "z": -60})

    def test_nan_is_refused(self):
        for cmd, a in (("set_foot", {"x": math.nan, "y": 0, "z": -130}), ("set_angle", {"joint": "hip", "angle": math.inf}),
                       ("jog", {"joint": "hip", "delta": math.nan})):
            with self.assertRaises(Refused):
                self.e.command(cmd, a)

    def test_release_and_return(self):
        self.e.command("set_foot", {"x": 20, "y": 56, "z": -125})
        self.run_for(4)
        before = dict(self.e.board.out)
        self.e.command("release", {})
        self.assertEqual(self.e.board.out, {})
        self.e.command("home", {})                    # moves the model only
        self.run_for(3)
        self.assertEqual(self.e.board.out, {})
        self.e.command("go_live", {})                 # wakes where the real leg was left
        self.assertEqual(self.e.board.out, before)

    def test_lost_page_stops_then_releases(self):
        self.e.command("play", {"move": "trot"})
        self.run_for(3)
        self.run_for(5, ping=False)
        self.assertIsNone(self.e.move)
        self.assertEqual(len(self.e.board.out), 3)
        self.run_for(60, ping=False)
        self.assertEqual(self.e.board.out, {})

    def test_board_reset_is_noticed(self):
        self.e.board.ok = False
        with self.assertRaises(BoardError):
            self.run_for(1.5)

    def test_pushrod_is_kept_and_checked(self):
        with self.assertRaises(Refused):
            self.e.command("set_pushrod", {"length": 60, "sideways": 25})       # knee is powered
        self.e.command("release", {})
        with self.assertRaises(Refused):
            self.e.command("set_pushrod", {"length": 90, "sideways": 10})
        self.e.command("set_pushrod", {"length": 60, "sideways": 25})
        self.e = self.engine()
        self.assertAlmostEqual(self.e.leg.rod_len, 54.54, delta=0.01)

    def test_calibration_survives_restart(self):
        old = {n: [getattr(j, k) for k in j.SAVED] for n, j in self.e.joints.items()}
        self.e.release()
        self.e = self.engine()
        self.assertEqual(old, {n: [getattr(j, k) for k in j.SAVED] for n, j in self.e.joints.items()})
        self.assertEqual(self.e.board.log, [])


class CalibratedReversed(Calibrated):
    dirs = (-1, 1, -1)


class Driver(unittest.TestCase):
    def test_bytes_on_the_wire(self):
        regs, sent = {}, []

        def write(fd, data):
            sent.append(bytes(data))
            regs["ptr"] = data[0]
            for i, b in enumerate(data[1:]):
                regs[data[0] + i] = b
            return len(data)
        real = pca9685.os
        pca9685.os = type("os", (), {"open": lambda *a: 9, "O_RDWR": 2, "write": write, "close": lambda fd: None,
                                     "read": lambda fd, n: bytes([regs[regs["ptr"]]])})
        import fcntl
        ioctl, fcntl.ioctl = fcntl.ioctl, lambda *a: 0
        try:
            b = PCA9685()
            self.assertEqual(sent[0], b"\xfd\x10")               # everything off before anything else
            self.assertEqual(regs[0xFE], 121)                    # 50 Hz from the 25 MHz oscillator
            b.pulse(2, 1500)
            self.assertEqual(sent[-1], bytes([0x0E, 0, 0, 307 & 255, 307 >> 8]))
            b.off(2)
            self.assertEqual(sent[-1], bytes([0x0E, 0, 0, 0, 0x10]))
            regs[0x00] = 0x11                                    # power-on default: asleep
            self.assertFalse(b.healthy())
        finally:
            pca9685.os, fcntl.ioctl = real, ioctl


if __name__ == "__main__":
    unittest.main()
