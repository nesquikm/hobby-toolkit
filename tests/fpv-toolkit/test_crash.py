"""Tests of crash.py with invented flights: planted faults, and clean flights that must stay silent. Run: python3 tests/fpv-toolkit/test_crash.py
The motion is made up, only good enough to look like a flight. write_sample(path) writes the log with a stopped motor that the smoke test uses."""
import contextlib, io, math, random, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path[:0] = [str(SCRIPTS), str(Path(__file__).resolve().parent)]
import bblwrite as W, crash

RATE, LOOP = 500, 1000                      # frames a second; 1000 us, every second loop is logged
ARM, ANGLE, CHIRP, FAILSAFE, FLIP = 1, 2, 1 << 6, 1 << 8, 1 << 31
HOVER = 0.32


class Sim:
    """A calm flight of some seconds: take-off, hover with slow changes, landing. The faults change it afterwards."""

    def __init__(self, seconds=8, land=True, seed=1):
        r, self.n, self.s = random.Random(seed), int(seconds * RATE), seconds
        n, t = self.n, [i / RATE for i in range(int(seconds * RATE))]
        self.thr = [min(1, x / 0.4) * (HOVER + 0.1 * math.sin(1.7 * x) + 0.04 * math.sin(7 * x)) if not land or x < seconds - 0.5 else 0 for x in t]
        self.want = [[30 * math.sin(2 * x), 20 * math.sin(3 * x + 1), 0] for x in t]
        self.gyro = [[w + r.gauss(0, 2) for w in row] for row in self.want]
        self.pid = [[r.gauss(0, 10) for _ in range(3)] for _ in t]
        self.acc = [[r.gauss(0, 0.05), r.gauss(0, 0.05), 1 + r.gauss(0, 0.05)] for _ in t]
        self.cmd = [[min(1, max(0.05, a + r.gauss(0, 0.01))) for _ in range(4)] for a in self.thr]
        self.volt, self.tilt = [16.0 - 0.02 * x for x in t], [5.0] * n
        self.speed_of = [lambda c: 620 * max(0, c) ** 0.6] * 4
        self.stick = [[w[0] * 0.6, w[1] * 0.6, 0] for w in self.want]
        self.hz, self.fixed = None, {}
        self.events, self.slow, self.end, self.keep, self.r = [(n, 'disarm', 4)], [(0, ARM, 0, 0, 1, 1)], True, None, r

    def i(self, s):
        return round(s * RATE)

    def tumble(self, s, knock=10, size=900):
        """From s on out of control, on its back at the end."""
        for k in range(self.i(s), self.n):
            u = (k - self.i(s)) / RATE
            self.gyro[k] = [size * math.sin(9 * u + 1.2), -size * math.cos(7 * u) * 0.8, 300 * math.sin(5 * u)]
            self.tilt[k] = min(170, 700 * u)
            if knock and u < 0.03:
                self.acc[k] = [knock, 0, 1]

    def spin(self):
        self.hz = [[0.0] * 4 for _ in range(self.n)]
        now = [0.0] * 4
        for k in range(self.n):
            for m in range(4):
                now[m] += (self.speed_of[m](self.cmd[k][m]) - now[m]) / (0.035 * RATE)
                self.hz[k][m] = self.fixed[m](k, now[m]) if m in self.fixed else now[m] + self.r.gauss(0, 1.5)

    def data(self, drop=(), header=None, **kw):
        if self.hz is None:
            self.spin()
        c, hr = {}, 10 if (header or {}).get('blackbox_high_resolution') else 1
        part, low = (1, 0) if (header or {}).get('rc_command_scale', 1) else (0.5, 1000)        # before 2026.12: sticks up to 500, throttle 1000 to 2000
        put = lambda name, rows, f=1: c.update({f'{name}[{a}]': [round(row[a] * f) for row in rows] for a in range(len(rows[0]))})
        put('axisP', self.pid)
        put('axisI', [[0, 0, 0]] * self.n)
        put('rcCommand', [[*(v * hr * part for v in s), (low + a * 1000) * hr] for s, a in zip(self.stick, self.thr)])
        put('setpoint', [[*(v * hr for v in w), a * 1000] for w, a in zip(self.want, self.thr)])
        put('gyroADC', self.gyro, hr)
        put('gyroUnfilt', self.gyro, hr)
        put('accSmooth', self.acc, 2048)
        put('imuQuaternion', [[math.sin(math.radians(a) / 2), 0, 0] for a in self.tilt], 32767)
        put('motor', self.cmd, 1999)
        for k in list(c):
            if k.startswith('motor'):
                c[k] = [v + 48 for v in c[k]]
        put('eRPM', self.hz, 60 / 100 * 7)
        c['vbatLatest'] = [round(v * 100) for v in self.volt]
        c['amperageLatest'] = [round(a * 3000) for a in self.thr]
        c = {k: v for k, v in c.items() if k.split('[')[0] not in drop}
        at, events, slow = W.frames(self.s + 1, LOOP, 32, 2)[:self.n], self.events, self.slow
        if self.keep:                       # a hole: frames a to b are lost
            a, b = (x // 16 * 16 for x in self.keep)
            c, at = {k: v[:a] + v[b:] for k, v in c.items()}, at[:a] + at[b:]
            move = lambda e: (e[0] if e[0] < b else e[0] - b + a, *e[1:])
            events, slow = [*map(move, events), (a, 'resume', *at[a])], [*map(move, slow)]
        return W.write(c, {'vbatcellvoltage': '330,350,430', 'P interval': 2, **(header or {})}, events, slow, at, 32, 2, LOOP, end=self.end, **kw)


def stopped_motor(seconds=8, at=6.0, eRPM=True):
    """Motor 2 stops, the controller asks it for everything, and the quad rolls over that corner."""
    s = Sim(seconds + 0.0, land=False)
    s.speed_of = [s.speed_of[0]] * 4
    a = s.i(at)
    s.spin()
    for k in range(a, s.n):
        u = (k - a) / RATE
        s.hz[k][1] = s.hz[a][1] * math.exp(-u / 0.02)
        if u > 0.02:
            s.cmd[k] = [0.15, 1.0, 0.3, 0.15]
    s.tumble(at + 0.05, knock=0)
    for k in range(s.i(at + 0.05), s.n):
        u = (k - s.i(at + 0.05)) / RATE
        s.gyro[k][:2] = [min(900, 6000 * u) + s.r.gauss(0, 3), min(900, 6000 * u)]           # to the right and nose down
    if at + 0.6 < seconds:
        s.acc[s.i(at + 0.6)] = [0, 12, 0]
    return s


def write_sample(path):
    Path(path).write_bytes(stopped_motor().data())


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def look(self, sim, code, *words, args=(), never=(), **kw):
        f = self.dir / 'flight.bbl'
        f.write_bytes(sim if isinstance(sim, bytes) else sim.data(**kw))
        out, err, old = io.StringIO(), io.StringIO(), sys.argv
        sys.argv = ['crash.py', str(f), *map(str, args)]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
                crash.main()
        finally:
            sys.argv = old
        text = out.getvalue() + err.getvalue()
        self.assertEqual(e.exception.code, code, text)
        for w in words:
            self.assertIn(w, text)
        for w in ('SAMPLE', '0123456789abcdef', 'flight.bbl', *never):
            self.assertNotIn(w, text)
        return text

    def fits(self, text, *names):
        """Exactly these causes fit well, in this order."""
        got = [l.split('FITS WELL  ')[1] for l in text.split('\n') if 'FITS WELL' in l]
        self.assertEqual(len(got), len(names), text)
        for g, n in zip(got, names):
            self.assertIn(n, g, text)


class Clean(Case):
    """Nothing here may be called a crash."""

    def quiet(self, sim, *words, **kw):
        return self.look(sim, 0, 'no crash found', *words, never=('CAUSES', '!', 'Knock', 'Out of control'), **kw)

    def test_flight_and_landing(self):
        for seed in 1, 2:
            self.quiet(Sim(seed=seed), '500 frames a second: nothing faster than 250 Hz')

    def test_hard_touch_down_after_the_throttle_was_cut(self):
        s = Sim()
        for k in range(s.i(7.8), s.i(7.83)):
            s.acc[k], s.gyro[k] = [0, 0, 12], [350, -400, 20]
        self.quiet(s, 'The end is a touch-down')

    def test_disarmed_by_the_pilot_with_the_throttle_up(self):
        self.quiet(Sim(land=False), 'whether it stood on the ground or fell is not in it')

    def test_sharp_flips(self):
        s = Sim()
        for t in 3, 4, 5:
            for k in range(s.i(t), s.i(t + 0.4)):
                u = (k - s.i(t)) / RATE
                s.want[k] = [700, 0, 0]
                s.gyro[k] = [700 * (1 - math.exp(-u / 0.025)) + s.r.gauss(0, 2), s.r.gauss(0, 2), 0]
        self.quiet(s)

    def test_a_flip_that_the_quad_follows_late(self):
        """With the throttle down a quad needs longer. It does what it is told, so nothing is out of control."""
        s = Sim()
        for t in 3, 5:
            for k in range(s.i(t), s.i(t + 0.5)):
                u = max(0, (k - s.i(t)) / RATE - 0.03)
                s.want[k], s.gyro[k] = [700, 0, 0], [700 * (1 - math.exp(-u / 0.04)) + s.r.gauss(0, 2), s.r.gauss(0, 2), 0]
        self.quiet(s)

    def test_never_flew(self):
        s = Sim(3)
        s.thr, s.cmd = [0] * s.n, [[0.05] * 4] * s.n
        s.gyro = [[0, 0, 0]] * s.n              # at rest the gyro may repeat itself
        self.quiet(s, 'did not fly')

    def test_steady_motor_speed(self):
        """The same speed for 30 ms is normal, and so is a constant speed at a constant command."""
        s = Sim()
        for k in range(s.i(3), s.i(4)):
            s.thr[k], s.cmd[k] = HOVER, [HOVER] * 4
        s.fixed[2] = lambda k, v: 313 if s.i(3.3) < k < s.i(4) else v
        self.quiet(s)

    def test_a_knock_that_it_survived(self):
        s = Sim()
        for k in range(s.i(3), s.i(3.06)):
            s.acc[k], s.gyro[k] = [9, 0, 1], [600, 0, 0]
        text = self.look(s, 1, 'no crash found', 'Knock at 3.00 s, and it flew on', '--at 3.0', never=('CAUSES',))
        self.assertEqual(text.count('Knock'), 1)
        self.look(s, 1, 'you asked about the moment at', 'it hit or touched something', args=('--at', 3))

    def test_short_dropout(self):
        s = Sim()
        s.slow += [(s.i(3), ARM, 0, 0, 0, 0), (s.i(3.3), ARM, 0, 0, 1, 1)]
        self.look(s, 1, 'no crash found', '3.00 to 3.30 s: no receiver signal')


class Faults(Case):
    def test_radio_loss_with_drop(self):
        """The default procedure: 1.5 s without signal, then disarm. No failsafe phase is ever logged."""
        s = Sim(land=False)
        a = s.i(5)
        s.slow += [(a, ARM, 0, 0, 0, 0)]
        for k in range(a + 75, s.i(6.5)):
            s.thr[k], s.cmd[k], s.want[k], s.stick[k] = 0, [0.05] * 4, [0, 0, 0], [0, 0, 0]
            s.gyro[k] = [s.r.gauss(0, 2) for _ in range(3)]
        for name in 'thr want gyro pid acc cmd volt tilt stick'.split():
            setattr(s, name, getattr(s, name)[:s.i(6.5)])
        s.n, s.events = s.i(6.5), [(s.i(6.5), 'disarm', 1)]
        text = self.look(s, 1, 'ENDED ABNORMALLY', 'no receiver signal from 5.0', 'disarmed by failsafe', never=('failsafe phase',))
        self.fits(text, 'radio link lost')

    def test_radio_loss_after_the_impact_is_no_cause(self):
        s = Sim(land=False)
        s.tumble(6)
        s.slow += [(s.i(6.4), ARM, 0, 0, 0, 0)]
        text = self.look(s, 1, 'only after it had gone wrong')
        self.fits(text, 'it hit or touched something')

    def test_the_fallback_throttle_is_not_the_pilot(self):
        s = Sim(land=False)
        s.slow += [(s.i(5), ARM, 0, 0, 0, 0)]
        for k in range(s.i(5.15), s.n):
            s.thr[k], s.cmd[k], s.want[k] = 0, [0.05] * 4, [0, 0, 0]
            s.gyro[k] = [s.r.gauss(0, 2) for _ in range(3)]
        s.tumble(6)
        text = self.look(s, 1, 'a fallback value, not the stick', 'WEAK       it hit or touched something')
        self.fits(text, 'radio link lost')
        self.assertNotRegex(text, r'(WELL|POSSIBLE) +pilot input')

    def test_what_was_over_long_before_is_no_strong_cause(self):
        for fault, words in ((lambda s: s.slow.extend([(s.i(2), ARM, 0, 0, 0, 0), (s.i(2.3), ARM, 0, 0, 1, 1)]), ('WEAK       radio link lost', 'the signal was back 3.7 s before')),
                             (lambda s: s.fixed.update({1: lambda k, v: v * 0.3 if s.i(2) < k < s.i(2.08) else v}), ('WEAK       a motor stopped', 'was over 3.9 s before')),
                             (lambda s: s.gyro.__setitem__(slice(s.i(2), s.i(2.1)), [[4, 5, 6]] * 50), ('POSSIBLE   the gyro stopped', 'it sent again 3.9 s before'))):
            s = Sim(land=False)
            fault(s)
            s.tumble(6)
            self.fits(self.look(s, 1, *words), 'it hit or touched something')

    def test_what_came_after_the_crash_is_no_strong_cause(self):
        s = Sim(land=False)                     # the pilot flips the failsafe switch as a reaction
        s.tumble(6)
        s.events, s.slow = [(s.i(7), 'mode', ARM | FAILSAFE, ARM), (s.n, 'disarm', 1)], [*s.slow, (s.i(7), ARM | FAILSAFE, 0, 0, 1, 0)]
        self.fits(self.look(s, 1, 'WEAK       failsafe switch', 'a reaction to the crash'), 'it hit or touched something')
        s = Sim(land=False)                     # the receiver is torn off, and no accelerometer shows the knock
        s.tumble(6)
        s.events, s.slow = [(s.n, 'disarm', 1)], [*s.slow, (s.i(7), ARM, 0, 0, 0, 0)]
        self.fits(self.look(s, 1, 'WEAK       radio link lost', drop=('accSmooth',)))

    def test_the_end_of_the_log_says_nothing_about_an_earlier_moment(self):
        for reason in 1, 2, 4, 6:
            s = Sim(land=False)
            s.events = [(s.n, 'disarm', reason)]
            self.assertNotRegex(self.look(s, 1, 'you asked about the moment at 3.00', 'Nothing abnormal was found around this moment', args=('--at', 3)), 'WELL|POSSIBLE|WEAK')
        s = Sim(land=False)
        s.events, s.end = [], False
        self.assertNotRegex(self.look(s.data() + b'\xff' * 900, 1, args=('--at', 3)), 'WELL|POSSIBLE|WEAK')

    def test_a_short_dropout_does_not_change_how_a_full_flash_reads(self):
        s = Sim(land=False)
        s.slow += [(s.i(2), ARM, 0, 0, 0, 0), (s.i(2.3), ARM, 0, 0, 1, 1)]
        s.events, s.end = [], False
        self.look(s.data()[:-7], 1, 'THE LOG STOPS IN THE MIDDLE, no crash is in it')

    def test_failsafe_phase(self):
        s = Sim(land=False)
        s.slow += [(s.i(5), ARM, 0, 0, 0, 0), (s.i(6), ARM, 0, 6, 0, 0)]
        s.events = [(s.n, 'disarm', 1)]
        self.fits(self.look(s, 1, 'failsafe phase "GPS rescue"'), 'radio link lost')

    def test_failsafe_switch(self):
        s = Sim(land=False)
        s.events = [(s.i(7.9), 'mode', ARM | FAILSAFE, ARM), (s.n, 'disarm', 1)]
        s.slow += [(s.i(7.9), ARM | FAILSAFE, 0, 0, 1, 0)]
        self.fits(self.look(s, 1, 'the failsafe switch was on', 'switch FAILSAFE on'), 'failsafe switch')

    def test_reason_failsafe_is_no_proof_of_radio_loss(self):
        s = Sim(land=False)
        s.events = [(s.n, 'disarm', 1)]
        text = self.look(s, 1, 'although the receiver had signal', 'POSSIBLE   failsafe switch')
        self.fits(text)
        self.assertIn('  radio link lost (', text.split('Nothing in the log points to')[1])

    def test_power_loss_and_full_flash(self):
        s = Sim(land=False)
        s.events, s.end = [], False
        data = s.data()
        text = self.look(data + b'\xff' * 900, 1, 'STOPS IN THE MIDDLE', 'empty memory follows')
        self.fits(text, 'power lost')
        chip = b'\xff' * (2 ** 21 - len(data) + 7) + data[:-7]
        text = self.look(chip, 1, 'STOPS IN THE MIDDLE', 'very last byte')
        self.fits(text, 'the flash was full')
        self.assertIn('WEAK       power lost', text)
        # a flash that writes whole pages can end like this too: no all-clear
        text = self.look(data[:-7], 1, 'STOPS IN THE MIDDLE', 'POSSIBLE   power lost', 'POSSIBLE   no fault at all', 'no whole memory chip')
        self.fits(text)
        text = self.look(W.flash(data) + Sim(3).data(), 1, args=('--log', 1))
        self.assertIn('power lost', text)

    def test_crash_and_then_the_power_is_gone(self):
        s = Sim(land=False)
        s.events, s.end = [], False
        s.tumble(7.7)
        for data in s.data() + b'\xff' * 900, s.data()[:-3]:
            text = self.look(data, 1, 'CRASH OR LOSS OF CONTROL. First abnormal moment at 7.70', 'WEAK       power lost', 'more likely a result')
            self.fits(text, 'it hit or touched something')

    def test_all_motors_stop_and_it_stays_level(self):
        for speeds in True, False:
            with self.subTest(speeds):
                s = Sim(land=False)
                s.spin()
                for k in range(s.i(5), s.n):
                    s.hz[k] = [v * math.exp(-(k - s.i(5)) / RATE / 0.05) for v in s.hz[s.i(5)]]
                    s.acc[k] = [s.r.gauss(0, 0.03) for _ in range(3)]
                s.acc[s.i(6.5)] = [0, 0, 12]
                text = self.look(s, 1, never=('no crash found', 'flew on'), drop=() if speeds else ('eRPM',))
                self.fits(text, 'all motors stopped together')
                self.assertRegex(text, r'RESULT: .* at 5\.[01]')

    def test_motors_that_come_back(self):
        s = Sim()
        s.spin()
        for k in range(s.i(4), s.i(4.2)):
            s.hz[k] = [5.0] * 4
        self.look(s, 1, 'no crash found', 'all motors stood nearly still')

    def test_stopped_motor(self):
        text = self.look(stopped_motor(), 1, 'motor 2 (front right) turned far too slowly', 'the front right corner dropped first', 'CRASH OR LOSS OF CONTROL. First abnormal moment at 6.0')
        self.fits(text, 'a motor stopped or was blocked')

    def test_a_motor_that_stutters_at_a_command_never_seen_before(self):
        """It turns faster than the idling others, but far too slowly for full command."""
        for seconds in 8, 6.3:                  # also when the log ends at once
            self.stutter(stopped_motor(seconds))

    def stutter(self, s):
        a = s.i(6)
        for k in range(a, s.n):
            s.hz[k] = [130 + s.r.gauss(0, 9) if m == 1 else max(60, v * math.exp((a - k) / RATE / 0.05)) + s.r.gauss(0, 1.5) for m, v in enumerate(s.hz[a])]
            s.cmd[k] = [0.05, 1.0, 0.05, 0.05] if k > a + 10 else s.cmd[k]
        self.fits(self.look(s, 1, 'motor 2 (front right) turned far too slowly'), 'a motor stopped or was blocked')

    def test_a_motor_limit_is_full_command(self):
        s = stopped_motor()
        s.cmd = [[min(0.8, c) for c in row] for row in s.cmd]
        self.look(s, 1, 'motor 2 (front right) was at full command', drop=('eRPM',), header={'motor_output_limit': 80})

    def test_a_flip_that_does_not_stop(self):
        """The setpoint of a moment ago is no excuse."""
        s = Sim(land=False)
        for k in range(s.i(5), s.n):
            s.gyro[k] = [700 + s.r.gauss(0, 2), 0, 0]
            s.want[k] = [700 if k < s.i(5.3) else 0, 0, 0]
        self.look(s, 1, 'CRASH OR LOSS OF CONTROL. First abnormal moment at 5.3')

    def test_a_gyro_that_freezes_after_the_crash(self):
        s = Sim(land=False)
        s.tumble(6)
        for k in range(s.i(6.4), s.n):
            s.gyro[k] = [41, -17, 6]
        self.fits(self.look(s, 1, 'WEAK       the gyro stopped sending', 'already out of control'), 'it hit or touched something')

    def test_many_earlier_signs_do_not_push_the_last_one_out_of_the_timeline(self):
        s = Sim(10, land=False)
        s.fixed[0] = lambda k, v: v * 0.2 if k < s.i(6) and k % 50 < 30 else v
        s.fixed[1] = lambda k, v: 0 if k > s.i(8.9) else v
        s.tumble(9)
        self.assertRegex(self.look(s, 1), r'> 8\.9\d s: motor 2 \(front right\) turned far too slowly')

    def test_stopped_motor_without_rpm(self):
        text = self.look(stopped_motor(), 1, 'motor 2 (front right) was at full command', 'the speed of the motors is not logged', 'Not in this log: motor speed', drop=('eRPM',))
        self.assertIn('POSSIBLE   one motor gave no thrust', text)

    def test_motor_that_stops_only_after_the_impact(self):
        s = Sim(land=False)
        s.tumble(6)
        s.fixed[1] = lambda k, v: 0 if k > s.i(6.1) else v
        for k in range(s.i(6.1), s.n):
            s.cmd[k] = [0.1, 0.4, 0.3, 0.3]
        self.fits(self.look(s, 1, 'wrong only after the first knock'), 'it hit or touched something')

    def test_lost_propeller(self):
        s = Sim(land=False)
        s.fixed[3] = lambda k, v: v * 1.6 if k > s.i(6) else v
        for k in range(s.i(6), s.n):
            s.cmd[k][3] = 0.45
        s.tumble(6.12, knock=0)
        self.fits(self.look(s, 1, 'motor 4 (front left) turned much faster'), 'a propeller came off')

    def test_silent_esc(self):
        s = Sim(land=False)
        s.fixed[0] = lambda k, v: 310 if k > s.i(6) else v
        for k in range(s.i(6.05), s.n):
            s.cmd[k] = [0.95, 0.1, 0.3, 0.2]
        s.tumble(6.08, knock=0)
        self.fits(self.look(s, 1, 'the logged speed of motor 1 (rear right) stood still', 'its real speed is unknown', never=('far too slowly',)), 'an ESC went silent')

    def test_frozen_gyro(self):
        s = Sim(land=False)
        for k in range(s.i(6), s.n):
            s.gyro[k] = [41, -17, 6]
        text = self.look(s, 1, 'at 6.00 s', 'exactly the same three values')
        self.fits(text, 'the gyro stopped sending')

    def test_oscillation_grows(self):
        s = Sim(land=False)
        for k in range(s.i(5), s.n):
            u = (k - s.i(5)) / RATE
            s.gyro[k][1] += min(700, 6 * math.exp(3.6 * u)) * math.sin(2 * math.pi * 60 * u)
        text = self.look(s, 1, 'pitch shook')
        self.fits(text, 'oscillation')
        self.assertRegex(text, r'at about (5[5-9]|6[0-5]) Hz')

    def test_flip_at_take_off(self):
        s = Sim(4, land=False)
        a = s.i(0.5)
        for k in range(a, s.n):
            u = (k - a) / RATE
            s.gyro[k] = [min(900, 5000 * u) + s.r.gauss(0, 3), s.r.gauss(0, 3), 0]
            s.pid[k] = [-600, 0, 0]
            s.tilt[k] = min(175, 600 * u)
        s.events = [(s.n, 'disarm', 6)]
        text = self.look(s, 1, 'runaway takeoff protection', 'kept turning in roll', 'motors pushed the other way')
        self.fits(text, 'take-off with a wrong propeller')
        s = Sim(8, land=False)              # the same after six good seconds
        s.tumble(6)
        self.assertIn('  wrong propeller, motor order or board alignment (it had flown for 6 s)', self.look(s, 1))

    def test_collision(self):
        s = Sim(land=False)
        s.tumble(6)
        text = self.look(s, 1, 'CRASH OR LOSS OF CONTROL. First abnormal moment at 6.00', 'the quad did what it was told', 'jumped by 10 g', 'lay on its back')
        self.fits(text, 'it hit or touched something')

    def test_throttle_cut(self):
        s = Sim(land=False)
        for k in range(s.i(5.5), s.n):
            s.thr[k], s.cmd[k] = 0, [0.05] * 4
        s.tumble(6)
        self.fits(self.look(s, 1, 'the throttle went to zero at 5.50 s'), 'pilot input', 'it hit or touched something')

    def test_empty_battery(self):
        s = Sim(land=False)
        for k in range(s.i(4), s.n):
            s.volt[k] = 11.0
        s.tumble(6)
        self.look(s, 1, 'POSSIBLE   battery empty or too weak', 'about 2.75 V a cell if it has 4')

    def test_disarmed_by_the_firmware(self):
        for reason, word in ((9, 'open report of it in the air'), (2, 'motor stop'), (5, 'a failed motor can do it too')):
            s = Sim()
            s.events = [(s.n, 'disarm', reason)]
            self.look(s, 1, 'ENDED ABNORMALLY', 'POSSIBLE   the firmware disarmed by itself', word)

    def test_crash_flip(self):
        s = Sim(3, land=False)
        s.slow = [(0, ARM | FLIP, 0, 0, 1, 1)]
        s.tumble(1)
        self.look(s, 1, 'CRASH FLIP', 'in the log before this one', never=('CAUSES',))

    def test_chirp(self):
        s = Sim(land=False)
        s.slow = [(0, ARM | ANGLE | CHIRP, 0, 0, 1, 1)]
        s.tumble(6, knock=0)
        self.look(s, 1, 'the CHIRP switch was on')


class Doubt(Case):
    """Missing and damaged data is 'cannot tell', never 'fine'."""

    def test_without_gyro_or_setpoint(self):
        for drop in (('gyroADC', 'gyroUnfilt'), ('setpoint',)):
            self.look(Sim(), 1, 'CANNOT TELL whether it crashed', 'Not in this log', drop=drop, never=('no crash found',))

    def test_only_the_gyro(self):
        s = Sim(land=False)
        s.tumble(6)
        text = self.look(s, 1, 'CRASH', 'Cannot be judged: battery', 'Cannot be judged: a stopped motor', drop=('eRPM', 'vbatLatest', 'amperageLatest', 'accSmooth', 'imuQuaternion', 'motor', 'axisP', 'axisI'))
        self.assertNotIn('the speed of every motor followed', text)

    def test_without_throttle_and_motors(self):
        s = Sim(land=False)
        s.tumble(6)
        text = self.look(s, 1, 'CRASH', 'nor the motor commands', 'neither throttle nor motors are logged', drop=('rcCommand', 'setpoint', 'motor', 'eRPM'), never=('No motor stood', 'after the throttle was first raised'))
        self.fits(text)

    def test_a_log_that_begins_in_the_air(self):
        s = Sim(land=False)
        s.thr, s.cmd = [HOVER] * s.n, [[HOVER] * 4] * s.n
        s.tumble(0.6)
        self.look(s, 1, 'no take-off is in this log', never=('take-off with a wrong propeller',))

    def test_a_gap_is_never_counted_as_one_piece(self):
        s = Sim(land=False)
        s.keep = (s.i(3), s.i(5))
        for k in (*range(s.i(3) - 20, s.i(3)), *range(s.i(5) - 32, s.i(5) + 12)):
            s.gyro[k] = [5, 5, 5]                # 40 ms before and 24 ms after the hole: not 64 ms of frozen gyro
        self.look(s, 1, 'gap(s)', 'no crash found', never=('repeat',))

    def test_the_end_is_missing_after_a_gap(self):
        s = Sim(land=False)
        s.keep = (s.i(5), s.i(6))
        s.tumble(7)
        self.look(s, 1, 'GAP: 0.99 s', 'First abnormal moment at 7.0', args=('--seconds', 6))

    def test_several_flights_in_one_log(self):
        """Blackbox mode ALWAYS: the log goes on after a disarm."""
        s = Sim(12)
        for k in range(s.i(5), s.i(6)):
            s.thr[k], s.cmd[k] = 0, [0.0] * 4
        for k in range(s.i(4.5), s.i(5)):
            s.gyro[k], s.acc[k], s.tilt[k] = [900 * math.sin(k / 9), 500, 0], [0, 9 * (k < s.i(4.52)), 1], 170
        s.events = [(s.i(5), 'disarm', 4), (s.n, 'disarm', 4)]
        self.look(s, 0, '2 flights in this log', 'no crash found')
        self.look(s, 1, 'moment at 4.50 s', args=('--at', 4.6))


class Versions(Case):
    OLD = {'DeviceUID': None, 'rc_command_scale': None, 'debug_mode_name': None}

    def test_a_version_that_is_not_known_is_no_clean_result(self):
        self.look(Sim(), 1, 'no crash found', header={**self.OLD, 'Firmware revision': 'Betaflight 4.4.3 (abcdef012) STM32F405'})

    def test_the_failsafe_switch_has_another_number_in_each_version(self):
        for version, bit in (('4.5.2', 6), ('2025.12.5', 8), ('2026.6.2', 8), ('2026.12.2', 8)):
            s, on = Sim(3, land=False), ARM | 1 << bit
            s.events, s.slow = [(s.i(2.9), 'mode', on, ARM), (s.n, 'disarm', 1)], [*s.slow, (s.i(2.9), on, 0, 0, 1, 0)]
            text = self.look(s, 1, 'switch FAILSAFE on', header={**self.OLD, 'Firmware revision': f'Betaflight {version} (abcdef012) STM32F405'})
            self.fits(text, 'failsafe switch')
        self.look(s, 1, 'switch numbers of this Betaflight version are not known', header={**self.OLD, 'Firmware revision': 'Betaflight 4.4.3 (abcdef012) STM32F405'}, never=('switch FAILSAFE on',))

    def test_high_resolution_and_old_stick_scale(self):
        """The same flight, written in other units, gives the same report."""
        s = Sim(land=False)
        s.tumble(6)
        s.stick = [[400, -300, 100]] * s.n
        old = {**self.OLD, 'Firmware revision': 'Betaflight 2026.6.2 (abcdef012) STM32F405'}
        want = self.look(s, 1, 'CRASH').split('RESULT')[1]
        rows = lambda text: [[round(float(v)) for v in l.replace('|', ' ').split()[1:8]] for l in text.split('\n') if l[8:9] == '|' and 'time' not in l]
        for header in ({'blackbox_high_resolution': 1}, old, {**old, 'blackbox_high_resolution': 1}):
            got = self.look(s, 1, header=header).split('RESULT')[1]
            self.assertEqual(got.split('CAUSES')[1], want.split('CAUSES')[1])
            self.assertGreater(len(rows(want)), 20)
            for a, b in zip(rows(got), rows(want)):
                self.assertTrue(all(abs(p - q) <= 1 for p, q in zip(a, b)), f'{header} {a} {b}')

    def test_six_motors(self):
        """No corner is named, because the names belong to a quad."""
        s, fields = Sim(land=False), W.FIELDS
        s.spin()
        s.cmd, s.hz = [[*c, c[0], c[1]] for c in s.cmd], [[*h, h[0], h[1]] for h in s.hz]
        for k in range(s.i(6), s.n):
            s.hz[k][5] = 3
        s.tumble(6.1, knock=0)
        W.FIELDS = [(f[0], 6, *f[2:]) if f[0] in ('motor', 'eRPM') else f for f in fields]
        self.addCleanup(setattr, W, 'FIELDS', fields)
        self.fits(self.look(s, 1, 'motor 6 turned far too slowly', never=('front', 'rear')), 'a motor stopped')


class Commands(Case):
    def test_wrong_use(self):
        good = self.dir / 'a.bbl'
        write_sample(good)
        short = self.dir / 'b.bbl'
        short.write_bytes(W.write({'gyroADC[0]': [0] * 5}))
        text = self.dir / 'c.txt'
        text.write_text('hello')
        for args in ([], [good, '--nonsense'], [good, '--sec', '3'], [good, '--seconds', '0'], [good, '--log', '2'], [good, '--at', '99'], [short], [text], [self.dir / 'none.bbl']):
            r = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'crash.py'), *map(str, args)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, f'{args} {r.stdout} {r.stderr}')
            self.assertNotIn('Traceback', r.stderr)
        r = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'crash.py'), '--help'], capture_output=True, text=True)
        self.assertEqual((r.returncode, '--at T' in r.stdout), (0, True))

    def test_several_logs(self):
        s = Sim(3, land=False)
        s.tumble(2)
        data = W.flash(Sim(8).data(), s.data())
        self.look(data, 0, '2 logs in this file, this is the longest one', 'no crash found')
        self.look(data, 1, 'log 2:', 'CRASH', args=('--log', 2), never=('longest',))


if __name__ == '__main__':
    unittest.main()
