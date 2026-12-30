"""Tests of noise.py with invented flights. Run: python3 tests/fpv-toolkit/test_noise.py
numpy comes through uv: the file starts itself again with it, unless numpy is there already."""
import cmath, contextlib, io, math, os, random, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.dont_write_bytecode = True
try:
    import numpy as np
except ImportError:
    if os.environ.get('NOISE_TEST') or not shutil.which('uv'):
        sys.exit('numpy is missing and uv cannot bring it: nothing tested')
    os.environ['NOISE_TEST'] = '1'
    sys.exit(subprocess.run(['uv', 'run', '-q', '--with', 'numpy>=1.26,<3', 'python', '-B', os.path.abspath(__file__), *sys.argv[1:]]).returncode)

SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path[:0] = [str(SCRIPTS), str(Path(__file__).resolve().parent)]
import bblwrite as W
import noise

FILTERS = {'gyro_lpf1_type': 0, 'gyro_lpf1_static_hz': 0, 'gyro_lpf1_dyn_hz': '0,500', 'gyro_lpf1_dyn_expo': 5, 'gyro_lpf2_type': 0, 'gyro_lpf2_static_hz': 500, 'gyro_notch_hz': '0,0',
           'gyro_notch_cutoff': '0,0', 'dyn_notch_count': 2, 'dyn_notch_q': 300, 'dyn_notch_min_hz': 100, 'dyn_notch_max_hz': 600, 'rpm_filter_harmonics': 3, 'rpm_filter_weights': '100,100,100',
           'rpm_filter_q': 500, 'rpm_filter_min_hz': 100, 'rpm_filter_fade_range_hz': 50, 'rpm_filter_lpf_hz': 150, 'dterm_lpf1_type': 0, 'dterm_lpf1_static_hz': 75, 'dterm_lpf1_dyn_hz': '75,150',
           'dterm_lpf1_dyn_expo': 5, 'dterm_lpf2_type': 0, 'dterm_lpf2_static_hz': 150, 'dterm_notch_hz': 0, 'dterm_notch_cutoff': 0, 'simplified_gyro_filter': 1,
           'simplified_gyro_filter_multiplier': 100, 'simplified_dterm_filter': 1, 'simplified_dterm_filter_multiplier': 100, 'blackbox_high_resolution': 1}
OLD = {'Firmware revision': 'Betaflight 4.5.2 (abcdef012) STM32F405', 'DeviceUID': None, 'debug_mode_name': None}


def flight(seconds=14, line=None, line_on=None, motor=(6, 6, 6, 6), order=1, swing=40, poles=14, real_poles=None, den=8, loop=125, header=None, drop=(), quiet=False, seed=1, base=220, ground=0.5,
           shake=True, chirp=None):
    """An invented flight. `line` = (Hz, deg/s peak) on pitch, also in the motor speeds and the accelerometer if `shake`; `line_on(t)` switches it.
    `motor` = size of `order` x rotation of each motor on roll; the motors turn at base +- swing Hz, each a little apart."""
    rnd = np.random.default_rng(seed)
    at = W.frames(seconds, loop, den=den)
    t = np.array([a[1] for a in at]) / 1e6
    fly = t > ground
    f1 = np.array([base + d + swing * np.sin(2 * np.pi * t / 7 + d / 40) * (0.8 + 0.2 * np.sin(t / 3)) for d in (-14, -5, 4, 15)]) * np.clip((t - ground) * 4, 0.02, 1)
    turn = 2 * np.pi * np.c_[np.zeros(4), np.cumsum((f1[:, 1:] + f1[:, :-1]) / 2 * np.diff(t), 1)]
    size = 0 if quiet else 1
    sticks = 60 * np.sin(2 * np.pi * 0.7 * t) * fly * size
    gyro = [sticks + rnd.normal(0, 1.5, len(t)), 0.6 * sticks + rnd.normal(0, 1.5, len(t)), rnd.normal(0, 1, len(t))]
    for m, a in enumerate(motor):
        gyro[0] = gyro[0] + a * np.cos(order * turn[m] + m) * fly
        gyro[1] = gyro[1] + 0.2 * a * np.cos(order * turn[m] + 2 * m) * fly
    acc = [rnd.normal(0, 0.05 * size + 0.01, len(t)), rnd.normal(0, 0.05 * size + 0.01, len(t)), 1 + rnd.normal(0, 0.08 * size + 0.01, len(t))]
    e = f1.copy()
    if line:
        on = fly * (1 if line_on is None else line_on(t))
        tone = 2 * np.pi * line[0] * t
        gyro[1] = gyro[1] + line[1] * np.cos(tone) * on
        gyro[0] = gyro[0] + 0.1 * line[1] * np.cos(tone + 1) * on
        if shake:
            acc[0] = acc[0] + 0.02 * line[1] * np.cos(tone + 0.5) * on
            for m, s in enumerate((-1, 1, -1, 1)):
                e[m] = e[m] + s * 0.15 * line[1] * np.cos(tone + 2) * on
    whole = lambda v, k=1: np.round(np.asarray(v) * k).astype(int).tolist()
    c = {'setpoint[3]': whole(np.where(fly, 0.35, 0), 1000)}
    for i in range(3):
        c[f'gyroUnfilt[{i}]'] = whole(gyro[i], 10)
        c[f'gyroADC[{i}]'] = whole(gyro[i] * 0.5, 10)
        c[f'accSmooth[{i}]'] = whole(acc[i], 2048)
    for m in range(4):
        c[f'motor[{m}]'] = whole(np.where(fly, 700, 150))
        c[f'eRPM[{m}]'] = whole(np.maximum(e[m], 0) * 60 / 100 * (real_poles or poles) / 2)
    slow = []
    if chirp:
        a, z = chirp
        c['gyroUnfilt[1]'] = whole(gyro[1] + 60 * np.cos(2 * np.pi * (20 * (t - a) + 6 * (t - a) ** 2)) * ((t >= a) & (t < z)), 10)
        k = [int(np.searchsorted(t, v)) for v in (a, z)]
        slow = [(0, 1, 0, 0, 1, 1), (k[0], 1 | 1 << 6, 0, 0, 1, 1), (k[1], 1, 0, 0, 1, 1)]
    c = {k: v for k, v in c.items() if not k.startswith(tuple(drop))} if drop else c
    return W.write(c, {**FILTERS, 'motor_poles': poles, 'looptime': loop, **(header or {})}, events=[(len(t), 'disarm', 4)], slow=slow, at=at, den=den, loop_us=loop)


class Base(unittest.TestCase):
    keep, made = tempfile.TemporaryDirectory(), {}
    dir = Path(keep.name)

    def put(self, name, **kw):
        """The same name is the same flight in all tests, written once."""
        p = self.dir / f'{name}.bbl'
        if name not in self.made:
            p.write_bytes(flight(**kw))
            self.made[name] = kw
        self.assertEqual(repr(self.made[name]), repr(kw), 'two flights with one name')
        return p

    def run_(self, *argv, code=0, has=(), hasnt=()):
        """main() with these arguments, in this process: quick, and the same path as from the shell."""
        out, old = io.StringIO(), sys.argv
        sys.argv = ['noise.py', *map(str, argv)]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), self.assertRaises(SystemExit) as e:
                noise.main()
        finally:
            sys.argv = old
        text = out.getvalue()
        self.assertEqual(e.exception.code or 0, code, text)
        for w in has:
            self.assertIn(w, text)
        for w in hasnt:
            self.assertNotIn(w, text)
        return text


class Sources(Base):
    def test_clean_flight_is_silent(self):
        for name, kw in (('clean', {}), ('clean uneven', dict(loop=312, den=4)), ('clean slow', dict(base=130, swing=25))):
            with self.subTest(name):
                out = self.run_('sources', self.put(name, **kw), hasnt=('!', 'WRONG', 'STANDS OUT'), has=('visible up to', 'none found'))
        self.assertIn('visible up to 500 Hz', self.run_('sources', self.put('clean')))

    def test_one_bad_motor(self):
        for m, place in enumerate(noise.PLACE):
            with self.subTest(m):
                out = self.run_('sources', self.put(f'motor{m}', motor=[40 if i == m else 6 for i in range(4)], den=16), code=1, has=(f'motor {m + 1} ({place}', 'STANDS OUT'))
                self.assertEqual(out.count('!'), 1, out)

    def test_size_of_each_motor(self):
        x = noise.bbl.pick(self.put('sizes', motor=(20, 20, 100, 30)))
        s = next(r for k, a, r in noise.Noise(x).motors if k == 1 and a == 0)[0][0]
        for got, true in zip(s, (20, 20, 100, 30)):
            self.assertLess(abs(got - true), 0.12 * true + 1)

    def test_oscillation(self):
        for name, kw in (('osc', dict(line=(140, 20))), ('osc uneven', dict(line=(62, 15), loop=312, den=4))):
            with self.subTest(name):
                out = self.run_('sources', self.put(name, **kw), code=1, has=(f'SUSTAINED OSCILLATION, {kw["line"][0]} Hz on pitch', 'hardware first'))
                self.assertEqual(out.count('SUSTAINED'), 1, out)

    def test_copy_of_uneven_steps(self):
        """A strong line in the uneven pattern leaves weak copies one step of the pattern (31.4 Hz) away."""
        for hz in (330, 350, 370):
            with self.subTest(hz):
                out = self.run_('sources', self.put(f'copies{hz}', line=(hz, 120), loop=312, den=4, base=170, swing=15, shake=False), code=1, has=(f'! FIXED LINE, {hz} Hz', 'PROBABLY NOT REAL'))
                self.assertEqual(out.count('! '), 1, out)

    def test_oscillation_makes_one_motor_look_bad(self):
        out = self.run_('sources', self.put('osc and motor', line=(140, 20), motor=(6, 6, 40, 6)), code=1, has=('motor 3', 'cure that first'), hasnt=('STANDS OUT',))
        self.assertEqual(out.count('! '), 1, out)

    def test_one_motor_needs_both_window_lengths(self):
        N = noise.Noise(noise.bbl.pick(self.put('clean')))
        for long, bad in (((6, 30, 6, 6), 1), ((6, 12, 10, 6), 0), ((6, 6, 30, 6), 0)):
            with self.subTest(long):
                N.motors = [(1, 0, [(np.array([6., 40, 6, 6]), 50), (np.array(long, float), 20)])]
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(noise.report(N), bad, out.getvalue())

    def test_folded_rotation_is_no_line(self):
        # rotation at 330 Hz, logged 500 times a second: it appears at 170 Hz and belongs to the motors
        self.run_('sources', self.put('fold 1x', base=330, swing=20, motor=(30, 30, 30, 30), den=16), hasnt=('! ', 'FIXED'), has=('visible up to 250 Hz', 'the motors hide other lines'))

    def test_same_line_without_the_motors_is_no_oscillation(self):
        self.run_('sources', self.put('ring', line=(140, 20), shake=False), code=1, has=('FIXED LINE, 140 Hz on pitch',), hasnt=('SUSTAINED',))

    def test_missing_field_is_cannot_tell(self):
        out = self.run_('sources', self.put('no acc', line=(140, 20), drop=('accSmooth',)), code=1, has=('140 Hz on pitch', 'not complete'), hasnt=('SUSTAINED',))
        out = self.run_('sources', self.put('no rpm', line=(140, 20), drop=('eRPM',)), code=1, has=('no motor speeds in the log', 'UNDECIDED, 140 Hz', 'cannot tell'), hasnt=('STANDS OUT', 'WRONG'))
        self.run_('sources', self.put('no raw', drop=('gyroUnfilt',)), code=1, has=('AFTER the filters',))
        self.run_('sources', self.put('no gyro', drop=('gyro',), seconds=3), code=2, has=('no gyro was logged',))

    def test_weak_line_is_only_mentioned(self):
        self.run_('sources', self.put('weak', line=(70, 1.5)), has=('weak, only to compare', '70 Hz on pitch'), hasnt=('! ',))

    def test_folded_harmonic_is_no_resonance(self):
        # 2 x 220 Hz logged 500 times a second: 440 Hz appears at 60 Hz
        out = self.run_('sources', self.put('fold', order=2, motor=(0, 0, 60, 0), den=16, swing=25), code=1, has=('visible up to 250 Hz', '2x on roll', 'motor 3'), hasnt=('SUSTAINED', 'FIXED LINE'))
        self.assertIn('STANDS OUT', out)
        # the speed changes only a little: now there is a line, and it moves with the motor
        self.run_('sources', self.put('fold slow', order=2, motor=(0, 0, 60, 0), den=16, swing=4), code=1, has=('MOTOR HARMONIC', 'moves like 2 x the speed of motor 3, folded down'), hasnt=('SUSTAINED', 'FIXED LINE'))

    def test_steady_motors_cannot_tell(self):
        # the motors do not change speed: a line at the place of a folded harmonic stays undecided
        out = self.run_('sources', self.put('steady', order=2, motor=(0, 0, 30, 0), den=16, swing=0.5), code=1, hasnt=('FIXED LINE', 'SUSTAINED', 'MOTOR HARMONIC'))
        self.assertIn('It could be 2 x a motor speed folded down', out)
        self.run_('sources', self.put('steady line', line=(120, 20), swing=0.5, shake=False), code=1, has=('it is not shown that the line stays',), hasnt=('FIXED LINE',))

    def test_wrong_poles(self):
        for said, true in ((14, 12), (12, 14)):
            with self.subTest(said):
                self.run_('sources', self.put(f'poles{said}', poles=said, real_poles=true, motor=(15, 15, 15, 15)), code=1, has=('WRONG motor_poles', f'fits {true} magnets, not {said}'), hasnt=('SUSTAINED',))
        self.run_('filters', self.dir / 'poles14.bbl', code=1, has=('motor_poles is probably wrong (12',))
        self.run_('filters', self.dir / 'poles14.bbl', '--set', 'motor_poles=12', code=1, has=('motor_poles is probably wrong',))

    def test_bursts(self):
        self.run_('sources', self.put('bursts', seconds=28, line=(140, 40), line_on=lambda t: ((t > 6) & (t < 7.7)) | ((t > 14) & (t < 15.7)), shake=False), code=1, has=('bursts of one frequency', '140 Hz on pitch', 'outside take-off'))
        self.run_('sources', self.put('knock', line=(90, 40), line_on=lambda t: np.where(t > 9, np.exp(-np.abs(t - 9) * 4), 0), shake=False), has=('a knock rings like this',), hasnt=('! ',))
        self.run_('sources', self.put('hard knock', line=(90, 80), line_on=lambda t: np.where(t > 9, np.exp(-np.abs(t - 9) * 4), 0)), hasnt=('! ', 'SUSTAINED'))
        self.run_('sources', self.put('take-off', line=(90, 40), line_on=lambda t: (t < 1.8) * 1.0), has=('take-off: contact with the ground',), hasnt=('! ',))

    def test_what_is_no_flight(self):
        self.run_('sources', self.put('bench', quiet=True, line=(140, 5), motor=(3, 3, 3, 3)), code=1, has=('bench spin',), hasnt=('SUSTAINED', 'none found'))
        self.run_('sources', self.put('short', seconds=1.6), code=1, has=('not enough data',), hasnt=('none found',))

    def test_chirp_is_left_out(self):
        self.run_('sources', self.put('chirp', chirp=(5, 10)), has=('5 s of chirp sweep are left out',), hasnt=('! ',))

    def test_logged_too_slowly(self):
        self.run_('sources', self.put('only whole frames', seconds=20, den=0), code=1, has=('logged too slowly: only vibration up to 16 Hz',), hasnt=('none found', 'Warning'))
        self.run_('sources', self.put('slow log', den=32), code=1, has=('logged too slowly to call this quad clean',))

    def test_says_what_was_not_searched(self):
        """An oscillation inside the range of the motors cannot be seen, nor one below 30 Hz: the answer must not sound as if it had been looked for."""
        out = self.run_('sources', self.put('hidden', line=(210, 20)), has=('none found', 'the motors hide other lines'))
        a, b = map(int, out.split('Between ')[1].split(' Hz')[0].split(' and '))
        self.assertTrue(180 < a < 210 < b < 260, out)
        self.run_('sources', self.put('slow shaking', line=(25, 20)), has=('searched from 30 to',), hasnt=('without a single line',))

    def test_broad_shaking(self):
        x = noise.bbl.pick(self.put('clean'))
        x.raw['gyroUnfilt[0]'] = [int(v + w) for v, w in zip(x.raw['gyroUnfilt[0]'], np.random.default_rng(3).normal(0, 300, len(x.t)))]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            noise.report(noise.Noise(x))
        self.assertIn('broad shaking between 20 and 100 Hz without a single line', out.getvalue())

    def test_swap_keeps_the_direction(self):
        self.run_('sources', self.put('motor1', motor=[6, 40, 6, 6], den=16), code=1, has=('turns THE SAME WAY',))

    def test_names_the_log_it_took(self):
        (self.dir / 'three.bbl').write_bytes(W.flash(flight(seconds=3), flight(), flight(seconds=3)))
        self.run_('sources', self.dir / 'three.bbl', code=0, has=('log 2 of the 3 in this file',))
        self.run_('sources', self.put('only one'), code=0, hasnt=('in this file',))

    def test_senseless_poles(self):
        self.run_('sources', self.put('poles0', seconds=3, header={'motor_poles': 0}), code=2, has=('makes no sense',))

    def test_other_versions(self):
        for name, h in (('4.5', OLD), ('2025.12', {**OLD, 'Firmware revision': 'Betaflight 2025.12.5 (abcdef012) STM32F405'}), ('2026.6', {**OLD, 'Firmware revision': 'Betaflight 2026.6.2 (abcdef012) STM32F405'})):
            with self.subTest(name):
                p = self.put('osc ' + name, line=(140, 20), header={**h, 'blackbox_high_resolution': 1})
                self.run_('sources', p, code=1, has=('SUSTAINED OSCILLATION, 140 Hz',), hasnt=('was not read',))
                self.run_('filters', p, code=1, has=('! 140 Hz on pitch, 14.2 deg/s (sustained oscillation)', 'a dynamic notch can settle there'))
        self.run_('sources', self.put('4.4', header={**OLD, 'Firmware revision': 'Betaflight 4.4.3 (abcdef012) STM32F405'}), has=('the source of this firmware version was not read',))

    def test_cut_log(self):
        data = flight(line=(140, 20))
        p = self.dir / 'cut.bbl'
        p.write_bytes(data[:len(data) * 6 // 10])
        self.run_('sources', p, code=1, has=('no end mark', 'SUSTAINED OSCILLATION, 140 Hz'))
        p.write_bytes(data[:len(data) // 20])
        self.run_('sources', p, code=1, has=('not enough data',), hasnt=('none found',))

    def test_gap(self):
        data = bytearray(flight(line=(140, 20)))
        a = len(data) // 2
        del data[a:a + 3000]
        p = self.dir / 'gap.bbl'
        p.write_bytes(data)
        self.run_('sources', p, code=1, has=('damaged', 'SUSTAINED OSCILLATION, 140 Hz'))


class Spectrum(Base):
    def test_exact_time_grid(self):
        """A pure tone in the uneven pattern of a 3.2 kHz loop: right frequency, right size."""
        for hz in (60, 150, 320):
            at = W.frames(12, 312, den=4)
            t = np.array(at)[:, 1] / 1e6
            v = np.round(1000 * np.cos(2 * np.pi * hz * t)).astype(int).tolist()
            p = self.dir / 'tone.bbl'
            p.write_bytes(W.write({**{f'gyroUnfilt[{i}]': v for i in range(3)}, 'gyroADC[0]': v}, {'looptime': 312}, at=at, loop_us=312))
            F = noise.Flight(noise.bbl.pick(p))
            n, win = F.windows(1.0)
            f, X = F.spectra({'r': F.raw[0]}, n, win)
            P = (np.abs(X['r']) ** 2).mean(0)
            self.assertLess(abs(f[int(P.argmax())] - hz), 1.1)
            self.assertAlmostEqual(float(noise.band(f, P, hz - 6, hz + 6)), 707, delta=12)


class Formulas(unittest.TestCase):
    """The formulas against the same filters calculated sample by sample, in code of its own."""

    def answer(self, step, f, fs):
        n = int(fs)
        out = [step(math.sin(2 * math.pi * f * i / fs)) for i in range(2 * n)][n:]
        return 2 / n * sum(v * cmath.exp(-2j * math.pi * f * i / fs) for i, v in enumerate(out, n)) * 1j

    def close(self, hs, step, f, fs):
        h = np.prod(hs)
        self.assertLess(abs(h - self.answer(step, f, fs)), 0.002)

    def test_pt(self):
        for n, wide in ((1, 1), (2, 1 / math.sqrt(math.sqrt(2) - 1)), (3, 1 / math.sqrt(2 ** (1 / 3) - 1))):
            w = 2 * math.pi * 150 * wide / 4000
            k, s = w / (w + 1), [0.0] * n

            def step(v):
                for i in range(n):
                    s[i] += k * (v - s[i])
                    v = s[i]
                return v
            self.close(noise.pt(80, 150, 4000, n), step, 80, 4000)

    def test_notch_and_biquad(self):
        def df1(b, a):
            m = [0.0] * 4

            def step(v):
                y = b[0] * v + b[1] * m[0] + b[2] * m[1] - a[0] * m[2] - a[1] * m[3]
                m[:] = [v, m[0], y, m[2]]
                return y
            return step
        fs = 4000
        w = 2 * math.pi * 160 / fs
        al = math.sin(w) / 10          # Q 5
        self.close(noise.notch(145, 160, 5, fs), df1([1 / (1 + al), -2 * math.cos(w) / (1 + al), 1 / (1 + al)], [-2 * math.cos(w) / (1 + al), (1 - al) / (1 + al)]), 145, fs)
        self.assertAlmostEqual(20 * math.log10(abs(noise.notch(145, 160, 5, 3200)[0])), -3.0, delta=0.4)
        al = math.sin(w) / math.sqrt(2)
        c = (1 - math.cos(w)) / (1 + al)
        self.close(noise.biquad(100, 160, fs), df1([c / 2, c, c / 2], [-2 * math.cos(w) / (1 + al), (1 - al) / (1 + al)]), 100, fs)

    def test_moving_cutoff(self):
        self.assertAlmostEqual(noise.cut_at(0.5, 250, 500, 5), 406.25)
        self.assertAlmostEqual(noise.cut_at(0.5, 75, 150, 0), 103.125)
        self.assertEqual(noise.cut_at(0.1, 75, 150, 0), 75)

    def test_rpm_weight(self):
        self.assertEqual([noise.rpm_weight(f, 100, 50, 100) for f in (100, 125, 150, 300)], [0, 0.5, 1, 1])
        self.assertEqual(noise.rpm_weight(100, 100, 0, 80), 0.8)           # no fade range: parked at full depth


class Filters(Base):
    def f(self, *sets, code=0, name='clean', header=None, **kw):
        p = self.put(name, header=header) if header is not None else self.put(name)
        return self.run_('filters', p, *[q for s in sets for q in ('--set', s)], code=code, **kw)

    def test_normal_settings_are_silent(self):
        self.f(has=('none of the dangerous settings', ' ms'), hasnt=('! ',))

    def test_numbers(self):
        """Known values: defaults at 8 kHz, throttle 50 %, no RPM filter: 0.71 ms and -0.1 dB at 50 Hz for the gyro, 2.95 ms with D (and half a loop of 0.0625 ms)."""
        x = noise.bbl.pick(self.put('clean'))
        c = noise.settings(x)
        c.update({'gyro_lpf1_dyn_hz': [250, 500], 'gyro_lpf1_static_hz': [250], 'rpm_filter_harmonics': [0]})
        ch = noise.Chain(c, x, [], 0.5, True)
        db, ms = noise.total(50, ch.gyro(50))
        self.assertAlmostEqual(ms, 0.71, delta=0.01)
        self.assertAlmostEqual(db, -0.1, delta=0.05)
        db, ms = noise.total(50, ch.gyro(50) + ch.dterm(50))
        self.assertAlmostEqual(ms, 2.95 + 0.0625, delta=0.02)
        self.assertAlmostEqual(db, -1.4, delta=0.1)

    def chain(self, version, **c):
        x = noise.bbl.pick(self.put('clean'))
        x.version = version
        s = noise.settings(x)
        s.update({k: v if isinstance(v, list) else [v] for k, v in c.items()})
        x.loop = s['looptime'][0] * s['pid_process_denom'][0] / 1e6
        return noise.Chain(s, x, [200] * 4, 0.3, True)

    def test_firmware_differences(self):
        two = dict(looptime=125, pid_process_denom=4)
        self.assertFalse(self.chain((2026, 6, 2), **two).dyn_on)           # exactly 2 kHz
        self.assertTrue(self.chain((2026, 12, 2), **two).dyn_on)
        self.assertTrue(self.chain((4, 5, 2), **two).dyn_on)
        self.assertFalse(self.chain((2026, 12, 2), looptime=312, pid_process_denom=2).dyn_on)       # 1.6 kHz
        self.assertAlmostEqual(self.chain((2026, 12, 2), dyn_notch_max_hz=400).bin, 11.1, delta=0.05)
        self.assertAlmostEqual(self.chain((2026, 6, 2), dyn_notch_max_hz=400).bin, 12.3, delta=0.05)
        pt2 = dict(gyro_lpf2_type=2, gyro_lpf2_static_hz=250, rpm_filter_harmonics=0)
        late = [noise.total(50, self.chain(v, **pt2).gyro(50))[1] for v in ((4, 5, 2), (2025, 12, 5))]
        self.assertAlmostEqual(late[0], 1.25, delta=0.03)          # 4.5: the PT2 of the gyro cuts lower than its number
        self.assertAlmostEqual(late[1], 0.81, delta=0.03)
        d = dict(dterm_lpf2_type=1, dterm_lpf2_static_hz=1000, looptime=500)
        self.assertEqual([self.chain(v, **d).d_parts() for v in ((2025, 12, 5), (2026, 6, 2))], [0, 1])

    def test_static_notch(self):
        """260 with cutoff 160: 3 dB down at 160 Hz and at 260 x 260 / 160 = 422 Hz."""
        ch, db = self.chain((2026, 12, 2)), lambda ch, f, *n: noise.total(f, ch.static(f, *n))[0]
        for f in (160, 422.5):
            self.assertAlmostEqual(db(ch, f, 260, 160), -3.0, delta=0.15)
        self.assertLess(db(ch, 260, 260, 160), -60)
        self.assertEqual(ch.static(200, 260, 260), [])
        slow = dict(looptime=1000)          # above half the loop rate the notch moves to the limit (95 % of it from 2026.6), or goes
        self.assertLess(db(self.chain((2026, 12, 2), **slow), 475, 700, 300), -60)
        self.assertAlmostEqual(db(self.chain((2025, 12, 5), **slow), 475, 700, 300), 0, delta=0.01)       # exactly at half the rate a notch does nothing
        self.assertEqual(self.chain((2026, 12, 2), **slow).static(200, 700, 490), [])

    def test_rpm_notches(self):
        ch = self.chain((2026, 12, 2))
        for f in (200, 400, 600):
            self.assertLess(noise.total(f, ch.rpm(f))[0], -100)
        self.assertGreater(noise.total(300, ch.rpm(300))[0], -8)

    def test_lowest_above_highest(self):
        self.assertEqual(self.chain((2026, 12, 2), dterm_lpf1_dyn_hz=[160, 150]).lpf1('dterm'), (75, False))

    def test_slider_leaves_zero_at_zero(self):
        x = noise.bbl.pick(self.put('clean'))
        c, _, say = noise.change(noise.settings(x), ['simplified_gyro_filter_multiplier=120'], x)
        self.assertEqual((c['gyro_lpf1_dyn_hz'], c['gyro_lpf1_static_hz'], c['gyro_lpf2_static_hz']), ([0, 500], [0], [600]))
        self.assertEqual(len(say), 1)

    def test_notches_stand_where_the_firmware_believes_the_motors(self):
        self.put('poles14', poles=14, real_poles=12, motor=(15, 15, 15, 15))
        out = self.run_('filters', self.dir / 'poles14.bbl', '--set', 'motor_poles=12', code=1)
        at = out.split(' Hz motor speed')[0].rsplit(' ', 1)[1]
        now, then = out.split(f'\n   {at} ')[1].split('\n')[:2]
        left = [float(q.replace('->', '').split(' dB')[0]) for q in (now, then)]
        self.assertGreater(left[0], left[1] + 10, out)

    def test_averaging_without_second_low_pass(self):
        ch = self.chain((2026, 12, 2), gyro_lpf2_static_hz=0, pid_process_denom=4, rpm_filter_harmonics=0)
        self.assertAlmostEqual(noise.total(50, ch.gyro(50))[1], 0.1875, delta=0.002)        # (4 - 1) / 2 gyro samples

    def test_reach(self):
        ch = self.chain((2026, 12, 2))
        self.assertEqual([ch.reach(f) for f in (80, 101, 106, 300, 640)], [False, False, True, True, False])
        ch = self.chain((2026, 12, 2), dyn_notch_min_hz=150)
        self.assertEqual([ch.reach(f) for f in (154, 160)], [False, True])

    def test_line_outside_the_notch(self):
        self.put('low', line=(140, 20), header={'dyn_notch_min_hz': 160})
        self.run_('filters', self.dir / 'low.bbl', code=1, has=('no dynamic notch reaches the line at 140 Hz', 'NO dynamic notch reaches it'))
        out = self.run_('filters', self.dir / 'low.bbl', '--set', 'dyn_notch_min_hz=100', code=1, has=('then: a dynamic notch can settle there',))
        self.assertNotIn('no dynamic notch reaches', out.split('with --set')[1])
        self.put('deep', line=(62, 20))
        self.run_('filters', self.dir / 'deep.bbl', code=1, has=('Repair it, do not filter it',))

    def test_dangerous_changes(self):
        off = ('dterm_lpf1_dyn_min_hz=0', 'dterm_lpf1_static_hz=0')
        for sets, word in ((off + ('dterm_lpf2_static_hz=0',), 'NO LOW-PASS ON D'), (off, 'only one PT1'), (('gyro_lpf2_static_hz=0',), 'both gyro low-passes are off'),
                           (('dshot_bidir=OFF',), 'the RPM filter does NOT work'), (('rpm_filter_harmonics=0',), 'the RPM filter does NOT work'), (('dyn_notch_count=0',), 'no dynamic notch: a propeller'),
                           (('dyn_notch_min_hz=200',), 'motors can burn'), (('dyn_notch_min_hz=60',), 'below 80 Hz'), (('dyn_notch_q=900',), 'above 750'), (('rpm_filter_q=1000',), 'above 750'),
                           (('rpm_filter_fade_range_hz=0',), 'parked at 100 Hz'), (('gyro_lpf2_static_hz=600',), 'simplified_gyro_filter is ON'), (('gyro_notch1_hz=200',), 'gyro_notch1 is off'),
                           (('dterm_lpf1_dyn_min_hz=160',), 'the firmware sets it to 0'), (('dterm_lpf2_static_hz=140', 'rpm_filter_q=600'), '2 groups change at once'),
                           (('simplified_dterm_filter_multiplier=130',), 'rewrites the PID values'), (('rpm_filter_weights=50,0,80',), 'the strongest line'), (('rpm_filter_weights=0,0,0',), 'the RPM filter does NOT work (every number'), (('dterm_lpf2_static_hz=250',), 'more noise reaches D: +'),
                           (('gyro_notch1_hz=80', 'gyro_notch1_cutoff=60'), 'below 100 Hz costs much delay')):
            with self.subTest(sets):
                self.f(*sets, code=1, has=(word,))

    def test_far_too_much_delay(self):
        for sets in ('gyro_notch1_hz=150', 'gyro_notch1_cutoff=1'), ('dterm_notch_hz=200', 'dterm_notch_cutoff=5'), ('gyro_lpf1_static_hz=1',), ('gyro_lpf1_static_hz=20',), ('gyro_lpf1_type=PT3', 'gyro_lpf1_static_hz=30'), \
                    ('dterm_lpf2_static_hz=1',), ('dterm_lpf2_static_hz=20',):
            with self.subTest(sets):
                self.f(*sets, code=1, has=('far too much delay at 50 Hz', 'ms more delay at 50 Hz'))
        self.f(name='late', header={'gyro_notch_hz': '150,0', 'gyro_notch_cutoff': '1,0'}, code=1, has=('! far too much delay at 50 Hz',))
        self.f('rpm_filter_q=250', code=1, has=('1.1 ms more delay at 50 Hz: a big step',), hasnt=('far too much',))
        self.f('gyro_lpf1_static_hz=100', 'gyro_lpf2_static_hz=125', code=1, has=('ms more delay',), hasnt=('far too much',))

    def test_delay_of_the_dynamic_notches_is_named(self):
        t = self.f('dyn_notch_q=1', 'dyn_notch_count=7', code=1, has=('the dynamic notches can cost 3', 'ms more delay at 50 Hz'))
        self.assertRegex(t, r'delay at 50 Hz: gyro 1.42 -> 1.42 ms, with the dynamic notches at their lowest place 2.77 -> 3\d')
        self.f('dyn_notch_q=100', code=1, has=('2.3 ms more delay',))

    def test_full_throttle_counts_in_a_calm_log(self):
        self.f('dterm_lpf1_dyn_max_hz=400', code=1, has=('wider open than in any official preset at full throttle', 'through the low-passes at full throttle'))

    def test_typed_motor_poles(self):
        self.f('motor_poles=12', code=1, has=('motor_poles 12: WRONG for this quad, the vibration in this log fits 14',))
        self.put('steady poles', swing=0)
        self.run_('filters', self.dir / 'steady poles.bbl', '--set', 'motor_poles=12', code=1, has=('cannot say which number is right',))

    def test_biquad_that_asks_the_static_value(self):
        h = {'dterm_lpf1_type': 1, 'dterm_lpf1_static_hz': 1000, 'looptime': 125, 'pid_process_denom': 4}
        for name, version, code, words in ('static bug', '2025.12.5', 1, ('dterm_lpf1 is OFF: before 2026.6', 'only one PT1 low-pass on D')), ('static fine', '2026.12.2', 0, ()):
            p = self.put(name, loop=500, den=2, header={**h, 'Firmware revision': f'Betaflight {version} (abcdef012) STM32F405'})
            self.run_('filters', p, code=code, has=words, hasnt=() if words else ('dterm_lpf1 is OFF', 'only one PT1'))

    def test_open_low_pass_on_d(self):
        """Two low-passes on D that let nearly everything through are as dangerous as none."""
        word = 'wider open than in any official preset'
        self.f(name='open d', header={'dterm_lpf1_dyn_hz': '0,150', 'dterm_lpf1_static_hz': 1000, 'dterm_lpf2_static_hz': 1000}, code=1, has=(word,))
        self.f('dterm_lpf2_static_hz=1000', code=1, has=(word,))
        self.f(name='most open preset', header={'dterm_lpf1_dyn_hz': '82,165', 'dterm_lpf2_static_hz': 165}, hasnt=('! ',))

    def test_settings_that_the_log_does_not_name(self):
        self.f(name='no rpm keys', header={k: None for k in FILTERS if k.startswith('rpm_')}, code=1, has=('cannot tell why: the log does not name rpm_filter_harmonics',), hasnt=('rpm_filter_harmonics is 0',))

    def test_small_change_shows_both(self):
        self.f('rpm_filter_q=600', has=('Q 600', '->', 'delay at 50 Hz'), hasnt=('! ',))

    def test_planted_header(self):
        for name, h, word in (('2k', {**{'Firmware revision': 'Betaflight 2026.6.2 (abcdef012) STM32F405'}, 'pid_process_denom': 4, 'looptime': 125}, 'exactly 2 kHz'),
                              ('slow', {'pid_process_denom': 5, 'looptime': 125}, 'needs a PID loop of 2 kHz'),
                              ('freeze', {'Firmware revision': 'Betaflight 2026.6.2 (abcdef012) STM32F405', 'dyn_notch_min_hz': 25}, 'the notches can freeze'),
                              ('folds', {'pid_process_denom': 2, 'gyro_lpf2_static_hz': 0}, 'noise folds down inside the quad')):
            with self.subTest(name):
                out = self.f(name=name, header=h, code=1, has=(word,))
                if name == '2k':        # a notch that is off has no place and no delay
                    row = out.split('\n    50 ')[1].split('\n')[0].split()
                    self.assertEqual(row[:4], row[4:8])
        self.put('slow motors', base=100, swing=15, seconds=20)
        self.run_('filters', self.dir / 'slow motors.bbl', code=1, has=('RPM notch is less than half open',))

    def test_wrong_use(self):
        for s in ('nonsense=1', 'rpm_filter_q', 'rpm_filter_q=9999', 'dterm_lpf1_type=FAST', 'rpm_filter_weights=100,0', 'dyn_notch_count=two'):
            with self.subTest(s):
                self.f(s, code=2)
        self.run_('filters', self.put('bare', seconds=4, header={'dyn_notch_q': None}), code=2, has=('does not name', 'dyn_notch_q'))
        self.run_('filters', self.put('old', header=OLD), '--set', 'dyn_notch_count=6', code=2, has=('0 to 5',))
        self.run_(code=2)
        self.run_('sources', self.dir / 'nothing.bbl', code=2)
        self.run_('sources', self.put('clean'), '--log', 7, code=2)
        self.run_('sources', self.put('clean'), '--nonsense', code=2)

    def test_log_without_flight(self):
        self.run_('filters', self.put('short', seconds=1.6), code=1, has=('cannot tell',))


class Compare(Base):
    def test_same(self):
        self.run_('compare', self.put('clean'), self.put('b', seed=2), has=('same controller', 'settings are the same', 'none in either log'), hasnt=('! ',))

    def test_new_line_is_hardware(self):
        self.run_('compare', self.put('clean'), self.put('osc', line=(140, 20)), code=1, has=('! NEW: SUSTAINED OSCILLATION, 140 Hz', 'hardware fault until', 'times as strong'))

    def test_one_shaking_is_one_line(self):
        """The weaker copy on the other axis is no second fault."""
        out = self.run_('compare', self.put('clean'), self.put('big osc', line=(140, 50)), code=1, has=('NEW: SUSTAINED', 'Also on roll'))
        self.assertEqual(out.count('! NEW:'), 1, out)

    def test_other_findings_are_named(self):
        self.run_('compare', self.put('clean'), self.put('poles14', poles=14, real_poles=12, motor=(15, 15, 15, 15)), code=1, has=('! `sources` has 1 finding(s) in the NEW log',))
        both = self.put('poles14 b', poles=14, real_poles=12, motor=(15, 15, 15, 15), seed=2)
        self.run_('compare', self.dir / 'poles14.bbl', both, code=1, has=('in the OLD log', '! `sources` has 1'), hasnt=('times as strong', '! NEW'))
        self.run_('compare', both, self.put('clean'), has=('  `sources` has 1 finding(s) in the OLD log',), hasnt=('! ',))
        self.run_('compare', self.put('clean'), self.put('ff', header={'ff_weight': '120,125,120'}), has=('ff_weight',), hasnt=('settings are the same',))

    def test_line_gone_is_no_proof(self):
        self.run_('compare', self.put('osc', line=(140, 20)), self.put('set', header={'dyn_notch_count': 3}), has=('dyn_notch_count: 2 -> 3', 'gone or weak now: 140 Hz', 'One good flight proves nothing'))

    def test_not_comparable(self):
        self.run_('compare', self.put('clean'), self.put('other', header={'DeviceUID': '89abcdef0123456789abcdef'}), code=1, has=('two different controllers',))
        self.run_('compare', self.put('clean'), self.put('fast', base=280), code=1, has=('the motors turned at',))
        self.run_('compare', self.put('clean'), self.put('clean uneven', loop=312, den=4), code=1, has=('what folds down is different',))
        self.run_('compare', self.put('clean'), self.put('still', quiet=True, motor=(3, 3, 3, 3)), code=1, has=('bench spin',), hasnt=('none in either',))

    def test_private_values_stay_out(self):
        p = self.put('named', header={'Craft name': 'SECRETCRAFT', 'Pilot name': 'SECRETPILOT'})
        for a in (('sources', p), ('filters', p), ('compare', self.put('clean'), p)):
            self.run_(*a, hasnt=('SECRET', '0123456789abcdef01234567', 'SAMPLE'))


class Shell(Base):
    def test_from_the_shell(self):
        s = str(SCRIPTS / 'noise.py')
        r = subprocess.run([sys.executable, '-B', s, 'sources', str(self.put('osc', line=(140, 20)))], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (1, ''), r.stdout)
        r = subprocess.run([sys.executable, '-B', s, '--help'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn('Exit code', r.stdout)
        # without numpy: a clear message, and still a help text
        (self.dir / 'no').mkdir()
        (self.dir / 'no/numpy.py').write_text('raise ImportError("planted")')
        env = {**os.environ, 'PYTHONPATH': str(self.dir / 'no')}
        r = subprocess.run([sys.executable, '-B', s, 'sources', 'x'], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2)
        self.assertIn('numpy is missing', r.stderr)
        self.assertEqual(subprocess.run([sys.executable, '-B', s, '--help'], capture_output=True, env=env).returncode, 0)


if __name__ == '__main__':
    unittest.main()
