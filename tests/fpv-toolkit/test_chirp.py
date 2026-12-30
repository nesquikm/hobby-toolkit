"""Tests of chirp.py with invented flights: a simulated rate loop whose margins can be calculated from its equations. Needs uv, which brings numpy for the script.
Run: python3 tests/fpv-toolkit/test_chirp.py      Also: test_chirp.py make good FILE.bbl   writes the log of one scenario (see SCENES), for the smoke test"""
import cmath, math, random, re, subprocess, sys, tempfile, unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts/chirp.py'
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bblwrite as W

DT, KP, KI, KD, TAU, LATE = 0.0005, 0.032, 0.24, 0.0005, 0.02, 8      # one loop, size of the terms for one unit of gain, lag of the motors, loops of delay
F0, F1, SECONDS = 0.5, 200.0, 10.0                                     # the sweep
GAINS, PLANT = (45, 80, 30), 75.0                                      # PLANT: deg/s of speed gained in a second for one unit of the PID sum
HEAD = {'looptime': 500, 'debug_mode': 96, 'debug_mode_name': 'CHIRP', 'blackbox_high_resolution': 1, 'chirp_frequency_start_deci_hz': 5, 'chirp_frequency_end_deci_hz': 2000, 'chirp_time_seconds': 10,
        'dyn_notch_count': 0, 'dyn_notch_min_hz': 100, 'd_max': '0,0,0', 'rollPID': '40,70,28', 'pitchPID': '%d,%d,%d' % GAINS, 'yawPID': '45,80,0'}
PHASE = lambda t: 2 * math.pi * F0 * SECONDS / math.log(F1 / F0) * ((F1 / F0) ** (t / SECONDS) - 1)


def truth(gains, plant=PLANT):
    """Crossover, phase margin and Ms of the whole loop, and the phase margin of the App's cut, from the equations of fly()."""
    a, d, q = DT / (TAU + DT), DT / (0.001 + DT), DT / (0.0015 + DT)
    f = [3 * 2 ** (i / 200) for i in range(1000)]
    full, inner = [], []
    for x in f:
        z = cmath.exp(2j * math.pi * x * DT)
        gyro = z ** -LATE * a / (1 - (1 - a) / z) * plant * DT / (1 - 1 / z) * d / (1 - (1 - d) / z)
        pi = KP * gains[0] + KI * gains[1] * DT / (1 - 1 / z)
        dd = KD * gains[2] * (1 - 1 / z) / DT * q / (1 - (1 - q) / z)
        full.append(gyro * (pi + dd) / z)
        inner.append(gyro * pi / z / (1 + gyro * dd / z))

    def margin(L):
        i = next(i for i in range(len(f)) if abs(L[i]) < 1)
        return f[i], 180 + math.degrees(cmath.phase(L[i])) if cmath.phase(L[i]) < 0 else math.degrees(cmath.phase(L[i])) - 180
    band = [1 / abs(1 + v) for x, v in zip(f, full) if 4 <= x <= 90]
    return (*margin(full), max(band), margin(inner)[1])


def fly(plan, gains=GAINS, noise=1.0, seed=3, header=None, sticks=None, ff=0.0, gusts=0.0, plant=PLANT, every=2, flags=1, relax=0.0):
    """plan: [(kind, axis, seconds)], kind 'chirp' or 'rest'. Returns the columns and frames of the log. relax: I stands still while the target moves faster than this (deg/s, above 6 Hz)."""
    r, n = random.Random(seed), int(sum(p[2] for p in plan) / DT)
    names = [f'{k}[{i}]' for k in ('axisP', 'axisI', 'axisD', 'axisF', 'setpoint', 'gyroADC', 'rcCommand') for i in range(3)] + ['setpoint[3]', 'rcCommand[3]', *(f'debug[{i}]' for i in range(8)), *(f'motor[{i}]' for i in range(4))]
    c = {k: [] for k in names}
    a, d, q = DT / (TAU + DT), DT / (0.001 + DT), DT / (0.0015 + DT)
    I = m = w = g = gd = wind = last = slow = 0.0
    line = [0.0] * LATE
    ends, total = [], 0.0
    for kind, axis, s in plan:
        ends.append((kind, axis, total, total + s))
        total += s
    part = 0
    for i in range(n):
        t = i * DT
        while t >= ends[part][3] and part < len(ends) - 1:
            part += 1
        kind, axis, start, _ = ends[part]
        s, phase, freq = t - start, 0.0, 0.0
        on = kind == 'chirp' and s < SECONDS
        stick = sticks(t) if sticks else 0.0
        sp, exc = stick, 0.0
        if on:
            freq = F0 * (F1 / F0) ** (s / SECONDS)
            phase, exc = PHASE(s) % (2 * math.pi), math.cos(PHASE(s)) * min(freq, 1)
            sp += exc * 230 * math.sqrt((1 + (freq / 30) ** 2) / (1 + (freq / 3) ** 2))
        e = sp - g
        P, D, F = KP * gains[0] * e, -KD * gains[2] * gd, ff * (stick - last) / DT
        slow += (sp - slow) * DT / (1 / (2 * math.pi * 6) + DT)
        I, last = I + KI * gains[1] * e * DT * (max(0.0, 1 - abs(sp - slow) / relax) if relax else 1), stick
        gnow = plant(t) if callable(plant) else plant
        line.append(P + I + D + F)
        wind += (r.gauss(0, gusts) - wind) * 0.02 if gusts else 0
        m += a * (line.pop(0) - m)
        w += gnow * (m + wind) * DT
        old = g
        g += d * (w + r.gauss(0, noise) - g)
        gd += q * ((g - old) / DT - gd)
        if i % every:
            continue
        ax = axis if axis is not None else 1
        for k in range(3):
            me = k == ax
            for name, v in (('axisP', P), ('axisI', I), ('axisD', D), ('axisF', F)):
                c[f'{name}[{k}]'].append(round(v) if me else 0)
            c[f'setpoint[{k}]'].append(round(sp * 10) if me else 0)
            c[f'gyroADC[{k}]'].append(round(old * 10) if me else round(r.gauss(0, 5)))
            c[f'rcCommand[{k}]'].append(round(stick * 10) if me else 0)
        c['setpoint[3]'].append(350)
        c['rcCommand[3]'].append(3500)
        for k, v in enumerate((round(5000 * phase), ax if kind == 'chirp' else -1, round(10 * freq), round(1000 * exc), 0, 0, 0, 0)):
            c[f'debug[{k}]'].append(v)
        mix = P + I + D
        for k, sign in enumerate((1, -1, 1, -1)):
            c[f'motor[{k}]'].append(max(48, min(2047, round(700 + sign * mix))))
    return c


def log(plan, change=None, header=None, slow=None, turned=None, **kw):
    """The log as bytes. change(columns) plants a fault. turned: frame at which a gain was changed in flight."""
    c = fly(plan, **kw)
    if change:
        change(c)
    at = W.frames(len(c['setpoint[0]']) * DT * kw.get('every', 2) + 1, 500, None, kw.get('every', 2))[:len(c['setpoint[0]'])]
    return W.write(c, {**HEAD, 'rc_command_scale': 1000 if not header or 'rc_command_scale' not in header else header['rc_command_scale'], **(header or {})},
                   slow=slow or [(0, 1, 0, 0, 1, 1)], events=[*([(turned, 'adjustment', 17, 40)] if turned else []), (len(at) - 1, 'disarm', 4)], at=at, loop_us=500, den=kw.get('every', 2))


REST = ('rest', 1, 0.5)
ONE = [REST, ('chirp', 1, 10.2), REST]
TWO = [*ONE, ('chirp', 1, 10.2), REST]
OLD = {'Firmware revision': 'Betaflight 2025.12.5 (abcdef012) STM32F405', 'debug_mode': 97, 'debug_mode_name': None, 'rc_command_scale': None}
at = lambda f, sweep=0: int((0.5 + sweep * 10.7 + SECONDS * math.log(f / F0) / math.log(F1 / F0)) / DT / 2)      # frame at which a sweep of TWO has this frequency


def old(c):
    """2025.12 logs only the phase."""
    for k in range(1, 8):
        c[f'debug[{k}]'] = [0] * len(c[f'debug[{k}]'])


def bump(name, a, z, by):
    def change(c):
        for i in range(a, z):
            c[name][i] += by
    return change


def full(c):
    for i in range(at(5), at(60)):
        c['motor[2]'][i] = 2047


def drop(*names):
    def change(c):
        for n in names:
            del c[n]
    return change


def both(c):
    """2025.12: roll moves like pitch, so the axis of the sweep cannot be known."""
    old(c)
    c['setpoint[0]'] = [round(0.8 * v) for v in c['setpoint[1]']]


def restless(c):
    """Throttle goes up in the middle, and a stick moves by 20 %."""
    c['setpoint[3]'] = [350 if i < at(20) else 650 for i in range(len(c['setpoint[3]']))]
    bump('rcCommand[0]', at(20), at(20) + 200, 2000)(c)


def jump(c):
    """2026.12: a gain changed in flight sends the rest of the sweep to roll, at the same frequency."""
    for i in range(at(12), at(200)):
        c['debug[1]'][i] = 0


def restart(c):
    """A new PID profile starts the sweep again from the bottom, without a pause; written as 2025.12 does."""
    old(c)
    a, n = at(12), len(c['debug[0]'])
    for i in range(a, n):
        c['debug[0]'][i] = round(5000 * (PHASE((i - a) * 2 * DT) % (2 * math.pi))) if (i - a) * 2 * DT < SECONDS else 0


def paused():
    """Logging was off for a second in the middle of the first sweep."""
    c = fly(TWO)
    n = len(c['setpoint[0]'])
    every = W.frames(n * DT * 2 + 1, 500, None, 2)[:n]
    a = at(12) // 32 * 32
    z = a + 1024
    c = {k: v[:a] + v[z:] for k, v in c.items()}
    k = every[:a] + every[z:]
    return W.write(c, {**HEAD, 'rc_command_scale': 1000}, slow=[(0, 1, 0, 0, 1, 1)], events=[(a, 'resume', *k[a])], at=k, loop_us=500, den=2)


def stick(size, hz=6, seed=9):
    """Restless sticks: noise through two low-passes, in deg/s."""
    r, k, one, two, out = random.Random(seed), 2 * math.pi * hz * DT, 0.0, 0.0, []
    for _ in range(int(45 / DT)):
        one += k * (r.gauss(0, 1) - one)
        two += k * (one - two)
        out.append(two)
    unit = size / math.sqrt(sum(v * v for v in out) / len(out))
    return lambda t: unit * out[int(t / DT + 0.5)]


FLIGHT = [('rest', 1, 44.0)]
NORMAL = {'debug_mode': 0, 'debug_mode_name': 'NONE'}
LITTLE = (75, 130, 30)          # gains with little reserve
SCENES = {
    'good': lambda: log(TWO),
    'little': lambda: log(TWO, gains=LITTLE, header={'pitchPID': '%d,%d,%d' % LITTLE}),
    'old': lambda: log(TWO, old, OLD),
    '2026.6': lambda: log(TWO, header={'Firmware revision': 'Betaflight 2026.6.2 (abcdef012) STM32F405', 'debug_mode_name': None}),
    'one': lambda: log(ONE),
    'relaxed': lambda: log(TWO, relax=30),
    'aborted': lambda: log([REST, ('chirp', 1, 4.5), REST, ('chirp', 1, 10.2), REST], lambda c: None),
    'knock': lambda: log(TWO, bump('gyroADC[0]', at(20), at(20) + 8, 6000)),
    'early knock': lambda: log(TWO, bump('gyroADC[0]', at(1), at(1) + 8, 6000)),
    'saturated': lambda: log(TWO, full),
    'thrown': lambda: log(TWO, bump('rcCommand[0]', at(20), at(20) + 200, 8000)),
    'mode': lambda: log(TWO, slow=[(0, 1, 0, 0, 1, 1), (at(20), 3, 0, 0, 1, 1)]),
    'angle': lambda: log(TWO, header={'simplified_pids_mode': 2}, slow=[(0, 3, 0, 0, 1, 1)]),
    'gains': lambda: log(TWO, header={'pitchPID': '55,80,30'}),
    'notch': lambda: log(TWO, header={'dyn_notch_count': 2, 'dyn_notch_min_hz': 40}),
    'noise': lambda: log(TWO, noise=50),
    'differ': lambda: log(TWO, plant=lambda t: PLANT if t < 11 else 1.5 * PLANT),
    'jump': lambda: log(TWO, jump),
    'restart': lambda: log([*ONE, ('rest', 1, 6.0)], restart, OLD),
    'paused': paused,
    'blind': lambda: log(TWO, drop('axisP[1]')),
    'no D': lambda: log(TWO, drop('axisD[1]')),
    'no F': lambda: log(TWO, drop('axisF[1]')),
    'no debug': lambda: log(TWO, drop(*(f'debug[{i}]' for i in range(8)))),
    'turned in': lambda: log(TWO, turned=at(20)),
    'turned before': lambda: log(TWO, turned=100),
    'P 0': lambda: log(TWO, header={'pitchPID': '0,80,30'}),
    'no gains': lambda: log(TWO, header={'pitchPID': None}),
    'd_max': lambda: log(TWO, header={'d_max': '0,46,0'}),
    'unreadable': lambda: log(TWO) + log([REST]).replace(b'H Data version:2', b'H Data version:9'),
    'two axes': lambda: log(TWO, both, OLD),
    'ground': lambda: log(TWO, lambda c: c.update({'setpoint[3]': [20] * len(c['setpoint[3]'])})),
    'limit': lambda: log(TWO, bump('axisI[1]', at(10), at(20), 520)),
    'restless': lambda: log(TWO, restless),
    'noisy': lambda: log(TWO, noise=12),
    'changing': lambda: log(FLIGHT, header=NORMAL, sticks=stick(150), plant=lambda t: 0.5 * PLANT if t < 22 else 1.5 * PLANT),
    'no motors': lambda: log(ONE, drop('motor[0]', 'motor[1]', 'motor[2]', 'motor[3]', 'rcCommand[0]')),
    'pair': lambda: log(ONE) + log(ONE, seed=4),
    'two tunes': lambda: log(ONE) + log(ONE, gains=LITTLE, header={'pitchPID': '%d,%d,%d' % LITTLE}),
    'normal': lambda: log(FLIGHT, header=NORMAL, sticks=stick(150), gusts=100),
    'feedforward': lambda: log(FLIGHT, header=NORMAL, sticks=stick(150), gusts=100, ff=0.03),
    'level': lambda: log(FLIGHT, header=NORMAL, sticks=stick(150), slow=[(0, 3, 0, 0, 1, 1)]),
    'still': lambda: log([('rest', 1, 12.0)], header=NORMAL, sticks=stick(3)),
    'number': lambda: log(ONE, header={'debug_mode': 97, 'debug_mode_name': None, 'Firmware revision': 'Betaflight 2026.6.0 (abcdef012) STM32F405'}),
    '4.5': lambda: log([REST], header={'Firmware revision': 'Betaflight 4.5.2 (abcdef012) STM32F405', 'debug_mode': 0, 'debug_mode_name': None}),
}
NEW = ('p_pitch=38', 'i_pitch=68'), ('d_pitch=10',), ('d_pitch=33',), ('d_pitch=60',), ('p_pitch=48', 'd_pitch=28')
WILD = 'p_pitch=150', 'i_pitch=250'
RUNS = {**{k: [('sweeps',), ('analyse', '--axis', 'pitch')] for k in SCENES if k not in ('normal', 'feedforward', 'level', 'still', 'changing')},
        **{k: [('follow',)] for k in ('normal', 'feedforward', 'level', 'still', 'changing')}}
RUNS['no debug'] += [('follow',)]
RUNS['good'] += [('follow',)]
RUNS['good'] += [('analyse', '--axis', 'pitch', '--try', *t) for t in (*NEW, WILD)] + [('analyse',), ('analyse', '--axis', 'roll'), ('analyse', '--try', 'p_roll=44'), ('analyse', '--log', '1')]
RUNS['relaxed'] += [('analyse', '--axis', 'pitch', '--try', 'i_pitch=160')]
RUNS['good'] += [('analyse', '--axis', 'pitch', '--try', 'i_pitch=0')]
RUNS['one'] += [('analyse', '--try', 'p_pitch=46')]
RUNS['two tunes'] += [('analyse', '--log', '2')]
RUNS['normal'] += [('analyse',)]


def run(*argv):
    r = subprocess.run(['uv', 'run', '-q', '--script', str(SCRIPT), *map(str, argv)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def job(name):
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / 'a b.bbl'
        f.write_bytes(SCENES[name]())
        return name, {r: run(r[0], f, *r[1:]) for r in RUNS[name]}


OUT = {}


def setUpModule():
    with ProcessPoolExecutor(4) as pool:
        OUT.update(pool.map(job, SCENES))


def loops(text):
    """[(crossover, phase margin, Ms)] of the sweeps."""
    return [tuple(map(float, m)) for m in re.findall(r'crossover +([\d.]+) Hz, phase margin +(-?\d+) deg, Ms ([\d.]+)', text)]


class Base(unittest.TestCase):
    def says(self, scene, run_, code, *words, never=()):
        got, text = OUT[scene][run_]
        self.assertEqual(got, code, text)
        self.assertNotIn('Traceback', text)
        self.assertNotIn('Warning', text)
        for w in words:
            self.assertIn(w, text)
        for w in never:
            self.assertNotIn(w, text)
        return text

    def near(self, got, want, pm=3, ms=0.1):
        self.assertAlmostEqual(got[0], want[0], delta=0.08 * want[0])
        self.assertAlmostEqual(got[1], want[1], delta=pm)
        self.assertAlmostEqual(got[2], want[2], delta=ms)


PITCH = 'analyse', '--axis', 'pitch'


class Sweeps(Base):
    def test_clean(self):
        t = self.says('good', ('sweeps',), 0, 'log 1: Betaflight 2026.12.2 STM32F405, 21.9 s', '1000 Hz, so nothing above 500 Hz can be seen', '2 sweep(s)', never=['no good', 'NOT complete', 'note:', '!'])
        self.assertEqual(len(re.findall(r'pitch, Acro, 10\.\d s, 0\.5 to (?:19|20)\d Hz \(complete\)', t)), 2, t)

    def test_2025_12_has_no_axis_channel(self):
        self.assertEqual(len(re.findall(r'pitch, Acro, .*\(complete\)', self.says('old', ('sweeps',), 0, never=['no good']))), 2)

    def test_private(self):
        for runs in OUT.values():
            for _, text in runs.values():
                self.assertNotIn('SAMPLE', text)
                self.assertNotIn('0123456789abcdef', text)

    def test_faults(self):
        for scene, words in {'knock': 'no good: a knock: the roll gyro', 'saturated': 'no good: a motor is at its limit', 'thrown': 'no good: a stick was thrown', 'mode': 'no good: the flight mode was changed',
                             'aborted': 'NOT complete', 'jump': 'no good: the sweep started again or changed its axis', 'restart': 'no good: the sweep started again', 'paused': 'no good: there is a gap',
                             'two axes': 'no good: the axis is not certain', 'ground': 'no good: throttle is closed', 'limit': 'no good: the PID sum is at its limit',
                             'blind': 'cannot tell anything about the loop'}.items():
            with self.subTest(scene):
                self.says(scene, ('sweeps',), 1, words)

    def test_small_disturbances_are_noted(self):
        self.says('early knock', ('sweeps',), 0, 'note: a knock below 4 Hz', never=['no good'])
        self.says('good', ('sweeps',), 0, never=['knock'])
        self.says('restless', ('sweeps',), 0, 'note: throttle was not steady', 'note: the sticks were moved (up to 20 %', never=['no good'])

    def test_not_logged_is_said(self):
        self.says('no motors', ('sweeps',), 0, 'motors were not logged: cannot tell', 'sticks were not logged: cannot tell')

    def test_what_was_not_logged_is_no_zero(self):
        self.says('no D', ('sweeps',), 1, 'no good: the D term was not logged')
        self.says('no D', PITCH, 1, 'CANNOT TELL: no good sweep')
        self.says('no F', PITCH, 0, 'feedforward was not logged')
        for run_ in ('sweeps',), PITCH:
            self.says('no debug', run_, 1, 'CANNOT TELL: the debug fields were not logged', never=['switch was not on'])
        self.says('no debug', ('follow',), 1, 'they are not left out')

    def test_gain_turned_in_flight(self):
        self.says('turned in', ('sweeps',), 1, 'no good: a setting was changed in flight')
        self.says('turned before', ('sweeps',), 0, 'may not be those that were flown', never=['no good'])

    def test_unreadable_log_beside_a_good_one(self):
        self.says('unreadable', ('sweeps',), 1, 'log 2: CANNOT READ', '2 sweep(s)')
        self.says('unreadable', PITCH, 1, 'log 2: CANNOT READ', 'RESULT: ')

    def test_angle_is_named(self):
        self.says('angle', ('sweeps',), 0, 'pitch, Angle')

    def test_notch_and_noise_end_the_band(self):
        self.says('notch', ('sweeps',), 0, 'trusted up to 36 Hz (then the dynamic notch)')
        clean, noisy = ([int(v) for v in re.findall(r'trusted up to (\d+) Hz \(then noise\)', OUT[k]['sweeps',][1])] for k in ('good', 'noisy'))
        self.assertTrue(len(clean) == len(noisy) == 2 and max(clean) < 97 and max(noisy) < 0.8 * min(clean), (clean, noisy))
        t = OUT['noise']['sweeps',][1]
        self.assertTrue(re.search(r'\(then noise\)|only noise above|cannot be seen in the gyro', t), t)


class Analyse(Base):
    def test_margins_are_those_of_the_equations(self):
        for scene, gains, code in ('good', GAINS, 0), ('old', GAINS, 0), ('2026.6', GAINS, 0), ('angle', GAINS, 0), ('little', LITTLE, 1):
            with self.subTest(scene):
                t, want = self.says(scene, PITCH, code, 'P in the frames fits the header', 'they agree'), truth(gains)
                self.assertEqual(len(loops(t)), 2, t)
                for got in loops(t):
                    self.near(got, want)
                self.assertAlmostEqual(float(re.search(r'Autotune would show a phase margin near (\d+)', t)[1]), want[3], delta=3)

    def test_verdicts(self):
        self.says('good', PITCH, 0, 'RESULT: ', never=['LITTLE RESERVE', 'CANNOT TELL', 'TOO MUCH'])
        self.says('little', PITCH, 1, 'RESULT: LITTLE RESERVE')
        self.assertLess(truth(LITTLE)[1], 35)

    def test_each_limit_of_the_verdict(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import chirp
        for pm, ms, word in (34, 1.5, 'low'), (36, 1.5, 'usual'), (50, 2.4, 'low'), (50, 2.2, 'usual'), (50, 1.9, 'usual'), (41, 1.7, 'usual'), (43, 1.7, 'good'):
            with self.subTest(pm=pm, ms=ms):
                self.assertEqual(chirp.judge([SimpleNamespace(pm=pm, ms=ms)] * 2)[0], word)
        for a, b, word in ((35, 2.0), (33, 2.0), 'low'), ((50, 2.25), (50, 2.4), 'low'), ((36, 2.0), (34.5, 2.0), 'usual'), ((50, 1.7), (41, 1.7), 'usual'):
            self.assertEqual(chirp.judge([SimpleNamespace(pm=p, ms=m) for p, m in (a, b)])[0], word, (a, b))

    def test_relax_does_not_hide_the_price_of_more_i(self):
        """Relax holds I back in the sweep. The table must show the loop with all of it."""
        t = self.says('relaxed', (*PITCH, '--try', 'i_pitch=160'), 1, 'the I term is held back', 'TOO LITTLE RESERVE')
        now, more = truth(GAINS)[1], truth((45, 160, 30))[1]
        self.assertGreater(loops(t)[0][1], now + 3)          # what the sweep alone shows
        for name, want in ('now', now), ('--try', more):
            self.assertAlmostEqual(int(re.search(name + r' .*phase margin +(-?\d+) deg', t)[1]), want, delta=2.5)
        self.says('good', PITCH, 0, never=['the I term is held back'])

    def test_prediction_is_that_of_the_equations(self):
        for words in NEW:
            with self.subTest(words):
                gains = list(GAINS)
                for w in words:
                    gains['pid'.index(w[0])] = int(w.split('=')[1])
                _, t = OUT['good'][(*PITCH, '--try', *words)]
                m = re.search(r'--try +P +(\d+) I +(\d+) D +(\d+) +phase margin +(-?\d+) deg, Ms ([\d.]+)', t)
                self.assertEqual([int(v) for v in m.groups()[:3]], gains, t)
                want = truth(gains)
                self.assertAlmostEqual(int(m[4]), want[1], delta=4)
                self.assertAlmostEqual(float(m[5]), want[2], delta=0.15 * want[2])

    def test_d_is_calculated_not_believed(self):
        """In this loop both much less and much more D cost reserve: no rule 'more D is better' or the opposite may come out."""
        less, now, more = (truth((45, 80, d))[2] for d in (10, 30, 60))
        self.assertTrue(less > now + 0.15 and more > now + 0.15, (less, now, more))
        for w in ('d_pitch=10',), ('d_pitch=60',):
            line = next(l for l in self.says('good', (*PITCH, '--try', *w), 1, 'too large for one flight').split('\n') if '--try' in l)
            self.assertRegex(line, 'less reserve|LITTLE RESERVE|UNSTABLE|mixed')
        self.says('good', (*PITCH, '--try', 'd_pitch=60'), 1, 'motors hotter')

    def test_dangerous_gains_are_refused(self):
        self.says('good', (*PITCH, '--try', 'i_pitch=0'), 1, 'does not hold its attitude')
        self.says('good', (*PITCH, '--try', 'd_pitch=10'), 1, 'TOO LITTLE RESERVE: do not fly this')
        self.assertLess(truth((150, 250, 30))[1], 0)
        self.says('good', (*PITCH, '--try', *WILD), 1, 'UNSTABLE: never fly this')

    def test_small_step(self):
        self.says('good', (*PITCH, '--try', 'p_pitch=48', 'd_pitch=28'), 0, '--try', never=['too large'])
        self.says('good', (*PITCH, '--try', 'p_pitch=38', 'i_pitch=68'), 0, never=['too large'])

    def test_refusals(self):
        for scene, words in {'one': 'NOT ENOUGH for a verdict', 'aborted': 'NOT ENOUGH', 'blind': 'CANNOT TELL: no good sweep', 'gains': 'STOP: no result for these gains', 'P 0': 'STOP: no result for these gains', 'differ': 'TOO MUCH',
                             'restart': 'CANNOT TELL', 'knock': 'NOT ENOUGH', 'jump': 'NOT ENOUGH', 'paused': 'NOT ENOUGH', 'noise': 'CANNOT TELL'}.items():
            with self.subTest(scene):
                self.says(scene, PITCH, 1, words, never=['RESULT: usual', 'RESULT: good', 'What a change would do'])
        self.says('angle', PITCH, 0, 'the sliders were on')
        self.says('d_max', PITCH, 0, 'd_max is above D')
        self.says('good', PITCH, 0, never=['d_max is above D', 'feedforward was not logged', 'changed in flight', 'the sliders were on'])
        self.says('no gains', PITCH, 1, 'P could not be compared', never=['What a change would do'])
        self.says('one', ('analyse', '--try', 'p_pitch=46'), 1, '--try is not calculated')
        self.says('good', ('analyse', '--axis', 'roll'), 1, 'ROLL: no sweep')
        self.says('good', ('analyse', '--try', 'p_roll=44'), 1, 'no good sweep of it')

    def test_worst_place_behind_the_band(self):
        self.assertGreater(truth(GAINS)[0], 10)
        t = OUT['notch'][PITCH][1]
        self.assertNotIn('RESULT: good', t)

    def test_several_logs(self):
        self.says('pair', PITCH, 0, 'of log 1', 'of log 2', 'they agree', 'RESULT')
        self.says('two tunes', PITCH, 1, 'different gains or filters', 'pitch 75/130/30', never=['RESULT'])
        self.says('two tunes', ('analyse', '--log', '2'), 1, 'NOT ENOUGH')

    def test_no_chirp(self):
        self.says('4.5', PITCH, 1, 'before 2025.12 has no chirp')
        self.says('normal', ('analyse',), 1, 'set debug_mode = CHIRP', never=['that is not guessed'])
        self.says('number', PITCH, 1, 'debug_mode 97', 'that is not guessed')

    def test_wrong_use(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / 'x.bbl'
            f.write_bytes(b'nothing')
            for argv, words in {('sweeps', f): 'no blackbox log', ('sweeps', f, '--nonsense'): '--nonsense', ('analyse', f, '--try', 'f_pitch=3'): 'feedforward cannot be seen', ('analyse', f, '--try', 'p_pitch=x'): 'p_pitch=45',
                                ('analyse', f, '--try', 'simplified_master_multiplier=110'): 'sliders', ('analyse', f, '--try', 'p_roll=300'): '0 to 250', ('analyse', f, '--try', 'p_roll=3', 'p_roll=4'): 'twice', (): 'usage'}.items():
                with self.subTest(argv):
                    code, text = run(*argv)
                    self.assertEqual(code, 2, text)
                    self.assertIn(words, text)
        code, text = run('--help')
        self.assertEqual(code, 0)
        self.assertIn('Exit code', text)

    def test_without_numpy(self):
        """A planted numpy that cannot be imported."""
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / 'numpy.py').write_text('raise ImportError')
            r = subprocess.run([sys.executable, '-B', str(SCRIPT), 'sweeps', 'x.bbl'], capture_output=True, text=True, env={'PYTHONPATH': t, 'PATH': '/usr/bin:/bin'})
            self.assertEqual(r.returncode, 2)
            self.assertIn('uv run', r.stderr)


class Follow(Base):
    def curve(self, text):
        m = re.search(r't50 (\d+) ms, peak (\d\.\d+)', text)
        self.assertTrue(m, text)
        return float(m[1]), float(m[2])

    def true_step(self):
        """The loop without wind and feedforward, asked for one step."""
        c = fly([('rest', 1, 0.5)], noise=0, sticks=lambda t: 100.0 if t > 0.05 else 0.0)
        y = [v / 1000 for v in c['gyroADC[1]']]
        return (next(i for i, v in enumerate(y) if v >= 0.5) * 2 * DT - 0.05) * 1000, max(y)

    def test_clean(self):
        t = self.says('normal', ('follow',), 1, 'mode: Acro', 'Fairly sure', 'ROLL: the sticks ask for 0 deg/s', 'never how much reserve', never=['P 4', 'Angle or Horizon:'])
        (t50, peak), (a, b) = self.curve(t), self.true_step()
        self.assertAlmostEqual(t50, a, delta=3)
        self.assertAlmostEqual(peak, b, delta=0.08)

    def test_feedforward_is_taken_out(self):
        t = self.says('feedforward', ('follow',), 1, '(feedforward taken out)', 'as the pilot feels it')
        (t50, peak), (a, b) = self.curve(t), self.true_step()
        self.assertAlmostEqual(t50, a, delta=3)
        self.assertAlmostEqual(peak, b, delta=0.08)
        felt = self.curve(t.split('as the pilot feels it')[1])
        self.assertLess(felt[0], t50 - 2)

    def test_sweeps_are_left_out(self):
        self.says('good', ('follow',), 1, 'the chirp sweeps are left out', 'PITCH: CANNOT TELL', never=['t50 1', 't50 2'])

    def test_a_flight_that_changes(self):
        self.says('changing', ('follow',), 1, 'CANNOT TELL how it follows: the curve is not reliable', never=['Fairly sure', 't50 1'])

    def test_angle_and_too_little(self):
        self.says('level', ('follow',), 1, 'mode: Angle', 'never to choose gains', 'WEAK', never=['Fairly sure'])
        self.says('still', ('follow',), 1, 'CANNOT TELL how it follows: only', never=['t50 1', 't50 2'])


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == 'make' and sys.argv[2] in SCENES:
        Path(sys.argv[3]).write_bytes(SCENES[sys.argv[2]]())
    else:
        unittest.main()
