"""Tests of flight.py with invented logs. Run: python3 tests/fpv-toolkit/test_flight.py
flight(...) makes the bytes of one invented log, also for other tests: a quad with four motors, 4 cells of 40 mOhm together, and the faults that are asked for."""
import json, math, os, random, re, subprocess, sys, tempfile, unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path[:0] = [str(SCRIPTS), str(Path(__file__).resolve().parent)]
import bbl, bblwrite as W, flight as F

LOW, HIGH = 48, 2047
AIR, ANGLE, CHIRP = 1 << 24, 1 << 1, 1 << 6
OLD45 = {'Firmware revision': 'Betaflight 4.5.2 (abcdef012) STM32F405', 'DeviceUID': None, 'd_max': None, 'd_min': '30,34,0', 'rollPID': '45,80,40', 'pitchPID': '47,84,46', 'debug_mode_name': None,
         'rc_command_scale': None, 'iterm_windup': 85, 'simplified_dmax_gain': 100}


def flight(seconds=24, seed=1, shake=0.0, shake_hz=70, shake_axis=1, swell=False, weak=0.0, corner=0.0, top=None, windup=False, still=False, ground=False, hand=False, volts=16.4, rpm=20000, flags=AIR,
           drop=(), dead=None, sweep=False, flat=(), error=0.10, sticks=1.0, loop_us=1000, den=2, header=None, events=(), end=True, pause=False, reason=4, silent=(), moved=False, dterm=4):
    """The bytes of one log. shake: deg/s (sine peak) in gyro and D term; dterm: how much stronger in the D term; swell: it grows to three times during the flight; weak: motor 4 needs that much more command at the same speed; corner: motor 4 carries more; top: a motor at the top of its
    range, 'both' with another at the bottom, 'idle' with another at 8 %, 'thrust' alone, 'sag' the same as 'both' but the top is at 85 %; silent: motors without telemetry; moved: turned by hand before the start, and one wrong frame in flight; still: motors run, nothing moves; ground: motors only idle; hand: hardly any motion; dead: second in which motor 2 stops; drop: field groups that are not logged; flat: meters without a sensor; sticks: how hard they are moved; error: this part of the target is missing in the gyro"""
    r, head = random.Random(seed), {'features': 0, 'vbatref': round(volts * 100), 'vbatcellvoltage': '330,350,430', 'iterm_windup': 80, 'dyn_idle_min_rpm': 30, 'dyn_notch_count': 2, 'dyn_notch_min_hz': 100,
                                   'dyn_notch_max_hz': 600, 'rpm_filter_harmonics': 3, 'ff_weight': '100,100,100', 'looptime': loop_us, **({'debug_mode': 96, 'debug_mode_name': 'CHIRP'} if sweep else {}), **(header or {})}
    hr = 10 if head.get('blackbox_high_resolution') else 1
    at = W.frames(seconds, loop_us, den=den)
    if pause:       # the log pauses for 3 s, at a full frame that is no border of a block
        every = 32000 // loop_us
        cut = next(k for k, (i, _) in enumerate(at) if i >= at[-1][0] * 9 // 20 and i % every == 0)
        shift = 3000 * 1000 // loop_us // every * every
        at = at[:cut] + [(i + shift, t + shift * loop_us) for i, t in at[cut:]]
        events = [*events, (cut, 'resume', at[cut][0], at[cut][1])]
    c = {f'{n}[{i}]': [] for n, k in (('axisP', 3), ('axisI', 3), ('axisD', 2), ('axisF', 3), ('setpoint', 4), ('gyroADC', 3), ('gyroUnfilt', 3), ('accSmooth', 3), ('motor', 4), ('eRPM', 4)) for i in range(k)}
    c.update({'vbatLatest': [], 'amperageLatest': []}, **({f'debug[{i}]': [] for i in range(4)} if sweep else {}))
    used, last, total = 0.0, 0, at[-1][1] / 1e6
    for i, us in at:
        t = us / 1e6
        up = 0.0 if ground or t < 1 or t > total - 1 else 1.0
        burst = t % 4 > 3           # 3 s of hover, then 1 s of climbing with stick
        thr = up * (0.45 if burst else 0.30) + (1 - up) * 0.04
        want = [up * burst * sticks * a * math.sin(2 * math.pi * t) for a in (200, 150, 100)]
        quiet = still or ground
        if quiet or hand:
            want = [0, 0, 0]
        chirp = sweep and 8 < t < 16
        if chirp:
            want[0] += 60 * math.sin(2 * math.pi * (t - 8) ** 2 * 3)
        s = up * shake * (0.5 + t / total if swell else 1) * math.sin(2 * math.pi * shake_hz * t)
        for a in range(3):
            base, v = 0.2 if quiet else 1.0, s if a == shake_axis else 0.0
            raw = want[a] * (1 - error) + up * r.gauss(0, base) + v
            c[f'setpoint[{a}]'].append(round(want[a] * hr))
            c[f'gyroADC[{a}]'].append(round(raw * hr))
            c[f'gyroUnfilt[{a}]'].append(round((raw + up * r.gauss(0, 3)) * hr))
            c[f'accSmooth[{a}]'].append(round((a == 2) * 2048 + r.gauss(0, 8 if quiet else 150)))
            c[f'axisP[{a}]'].append(round((want[a] - raw) * 1.4))
            c[f'axisI[{a}]'].append(395 if windup and a == 0 and 6 < t < 8 else round(10 * math.sin(t)))
            c[f'axisF[{a}]'].append(0)
            if a < 2:
                c[f'axisD[{a}]'].append(round(up * r.gauss(0, 3) + dterm * v))
        c['setpoint[3]'].append(round(thr * 1000))
        m, speed = [thr] * 4, [rpm * math.sqrt(thr / 0.3) if thr > 0.05 else 3300] * 4
        m[3] *= 1 + weak + corner
        speed[3] *= 1 + corner / 2
        if top and burst and up and t % 4 < 3.3:
            m = {'both': [1.0, 0.0, 0.5, 0.5], 'idle': [1.0, 0.08, 0.5, 0.5], 'part': [1.0, 0.0 if t % 4 < 3.1 else 0.4, 0.5, 0.5], 'sag': [0.85, 0.0, 0.4, 0.4], 'thrust': [1.0, 0.4, 0.6, 0.6]}[top]
        if dead and dead < t < dead + 1:
            speed[1] = 0
        speed = [0 if k in silent else v for k, v in enumerate(speed)]
        amps = 60 * thr
        used += amps * (t - last)
        last = t
        for k in range(4):
            c[f'motor[{k}]'].append(round(LOW + (HIGH - LOW) * m[k]))
            c[f'eRPM[{k}]'].append(round(speed[k] * int(head.get('motor_poles', 14)) / 2 / 100))
        c['vbatLatest'].append(round(volts * 100) if 'vbatLatest' in flat else round(100 * (volts - 1.2 * used / (20 * total) - 0.040 * amps) + r.gauss(0, 1)))
        c['amperageLatest'].append(0 if 'amperageLatest' in flat else round(100 * amps + r.gauss(0, 5)))
        if sweep:
            for k, v in enumerate((round(5000 * abs(math.sin(t))) + 1, 0, 100, 500) if chirp else (0, -1, 0, 0)):
                c[f'debug[{k}]'].append(v)
    if moved:
        c['gyroADC[0]'][:200], c['gyroADC[0]'][len(at) // 2] = [100 * hr] * 200, 1900 * hr
    c = {k: v for k, v in c.items() if not k.startswith(tuple(drop))} if drop else c
    return W.write(c, head, [*events, *([(len(at), 'disarm', reason)] if end else [])], [(0, flags, 0, 0, 1, 1)], at=at, den=den, loop_us=loop_us, end=end)


ready = {}


def write(kw):
    return flight(**kw)


def made(*many):
    """flight(**kw) of each dict, but each log only once and side by side: writing them takes most of the time."""
    new = {repr(kw): kw for kw in many if repr(kw) not in ready}
    if len(new) > 3:
        with ProcessPoolExecutor(4) as pool:
            ready.update(zip(new, pool.map(write, new.values())))
    ready.update({k: write(kw) for k, kw in new.items() if k not in ready})
    return ready[repr(many[0])] if many else None


def run(*argv, env=None, cwd=None):
    r = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'flight.py'), *map(str, argv)], capture_output=True, text=True, cwd=cwd, env={**{k: v for k, v in os.environ.items() if k != 'FPV_FLEET'}, **(env or {})})
    return r.returncode, r.stdout + r.stderr


class Files(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def put(self, name, data):
        (self.dir / name).write_bytes(data)
        return self.dir / name

    def each(self, cases, call):
        """Runs the cases side by side: {name: (arguments of call, exit code, words that must be there, words that must not)}."""
        made(*(kw for c in cases.values() for kw in c[0] if isinstance(kw, dict)))
        with ThreadPoolExecutor(4) as pool:
            got = dict(zip(cases, pool.map(lambda c: call(c[0], *c[1][0]), cases.items())))
        for name, (_, code, there, absent) in cases.items():
            with self.subTest(name):
                self.assertEqual(got[name][0], code, got[name][1])
                for w in there:
                    self.assertIn(w, got[name][1])
                for w in absent:
                    self.assertNotIn(w, got[name][1])
                for w in ('SAMPLE', '0123456789abcdef', 'Traceback'):       # craft name, number of the controller
                    self.assertNotIn(w, got[name][1])
        return got


class Report(Files):
    def report(self, name, kw, *more):
        return run('report', self.put(name.replace(' ', '-') + '.bbl', kw if isinstance(kw, bytes) else made(kw)), *more, cwd=self.dir)

    def test_clean(self):
        got = self.each({'clean': (({},), 0, ['looks like a flight', 'Betaflight 2026.12.2', 'P 45, I 80, D 30 (rises to 40)', 'Air Mode on', 'Probably 4 cell(s)', 'no motor reached the top', '500 frames in a second',
                                                'up to 250 Hz', 'no chirp', 'not looked up: no fleet file here', '30, 30, 30, 30 %, speed 20000, 20000, 20000, 20000 rpm'], ['!', 'cannot tell', 'not logged']),
                         'clean high resolution': (({'header': {'blackbox_high_resolution': 1}},), 0, ['roll    6.9 deg/s'], ['!']),
                         'clean slow motors': (({'rpm': 12000},), 0, ['good for tune-filters: yes'], ['!']),
                         'clean 12 poles': (({'header': {'motor_poles': 12}},), 0, ['motor_poles 12', 'speed 20000'], ['!'])}, self.report)
        text = got['clean'][1]
        ohm = float(re.search(r'resistance about (\d+) mOhm', text)[1])
        self.assertAlmostEqual(ohm, 40, delta=2)
        # 22 s in the air at 18 or 27 A, 2 s at 2.4 A
        self.assertAlmostEqual(float(re.search(r'(\d+) mAh', text)[1]), (22 * 20.25 + 2 * 2.4) / 3.6, delta=5)
        self.assertRegex(text, r'pitch +5\.\d deg/s rms, target 5\d, so (9|10|11) %')

    def test_planted_faults(self):
        gone = lambda *w: {'drop': w}
        self.each({
            'shaking': (({'shake': 12},), 1, ['more than usual on pitch.', 'tune-filters skill'], ['on roll', 'roll and']),
            'shaking on roll': (({'shake': 12, 'shake_axis': 0},), 1, ['more than usual on roll.'], ['roll and pitch']),
            'shaking without a D term': (({'shake': 12, 'drop': ('axisD',)},), 1, ['more than usual on pitch.'], []),
            'shaking in the D term only': (({'shake': 4, 'dterm': 12},), 1, ['more than usual on pitch.'], []),
            'weak motor': (({'weak': 0.3},), 1, ['! motor 4 gets', 'and turns +0 %: look at the motor'], ['carries more']),
            'heavy corner': (({'corner': 0.35},), 1, ['! motor 4 gets', 'that corner carries more'], ['look at the motor']),
            'authority': (({'top': 'both'},), 1, ['one motor was at the top and another at the bottom: no authority left', '30'], ['only thrust was missing']),
            'thrust': (({'top': 'thrust'},), 1, ['only thrust was missing'], ['no authority left']),
            'authority with dynamic idle': (({'top': 'idle', 'header': {'dyn_idle_max_increase': 150}},), 1, ['no authority left'], ['only thrust was missing']),
            'no dynamic idle': (({'top': 'idle', 'header': {'dyn_idle_max_increase': 150, 'dyn_idle_min_rpm': 0}},), 1, ['only thrust was missing'], ['no authority left']),
            'sag compensation': (({'top': 'sag', 'header': {'vbat_sag_compensation': 100}},), 0, ['motors at their limit: cannot tell'], ['no motor reached']),
            'authority for a part of the time at the top': (({'top': 'part'},), 1, ['no authority left', 'only thrust was missing'], ['Longest stretch 3', 'Longest stretch 2']),
            'cells far down': (({'volts': 13.5},), 1, ['look at the pack before you charge it'], []),
            'sag compensation, seen': (({'top': 'both', 'header': {'vbat_sag_compensation': 100}},), 1, ['no authority left', 'there can be more such moments'], ['cannot tell']),
            'one motor without telemetry': (({'silent': (1,)},), 1, ['! motor 2 never reported a speed', 'speed 20000, ?, 20000, 20000 rpm'], ['explain-crash', '20000, 0']),
            'weak, another without telemetry': (({'weak': 0.3, 'silent': (1,)},), 1, ['cannot be told apart'], ['carries more', 'look at the motor']),
            'all without telemetry': (({'silent': (0, 1, 2, 3)},), 1, ['! all motor speeds are 0', 'no speeds', 'the source of a peak stays open'], [' 0, 0', 'lowest speed']),
            'all without telemetry, 4.5': (({'silent': (0, 1, 2, 3), 'header': OLD45, 'flags': 1 << 20},), 1, ['! all motor speeds are 0'], [' 0, 0', 'lowest speed']),
            'windup': (({'windup': True},), 1, ['! I term above 90 % of its limit: roll', 'pitch 0.0 %'], []),
            'windup, 4.5': (({'windup': True, 'header': OLD45, 'flags': 1 << 20},), 1, ['! I term above 90 % of its limit: roll', 'limit taken as 400'], []),
            'stopped motor': (({'dead': 10.0},), 1, ['! motor 2 reports no rotation for', 'explain-crash'], ['motor 1 reports']),
            'changed in flight': (({'events': [(4000, 'adjustment', 5, 44)]},), 1, ['settings were changed in flight (1 step(s), function 5)'], []),
            'bench': (({'still': True},), 1, ['PROBABLY A BENCH TEST', 'nothing is said about battery'], ['Battery', 'Tracking', 'resistance']),
            'bench, moved before': (({'still': True, 'moved': True},), 1, ['PROBABLY A BENCH TEST'], ['Battery', 'Tracking']),
            'crash flip': (({'flags': AIR | 1 << 31},), 1, ['NO FLIGHT: crash flip'], ['Battery', 'Tracking']),
            'only full frames': (({'den': 0},), 0, ['31 frames in a second', 'cannot tell: only 31 frames', 'tune-filters: no, the log is too slow'], ['after the filters']),
            'ground': (({'ground': True, 'seconds': 6},), 1, ['NO FLIGHT', 'never worked above idle'], ['Battery', 'Tracking']),
            'held in the hand': (({'hand': True, 'shake': 20},), 1, ['CANNOT TELL IF IT FLEW', 'held in the hand'], []),
            'short': (({'seconds': 7},), 1, ['CANNOT TELL IF IT FLEW', 'needs 20 s', 'not enough data'], []),
            'cut': (({'end': False},), 1, ['no end mark'], ['stops while the motors are working']),
            'lost gyro': ((gone('gyroADC', 'gyroUnfilt'),), 1, ['CANNOT TELL IF IT FLEW', '! not logged: the filtered gyro', 'cannot tell: setpoint or gyro not logged', 'cannot tell: gyro not logged'], ['0.0 deg/s']),
            'no raw gyro': ((gone('gyroUnfilt'),), 1, ['! not logged: the gyro before the filters', 'before not logged', 'tune-filters: no'], []),
            'no telemetry': ((gone('eRPM'),), 1, ['! not logged: the motor speeds', 'no speeds', 'the source of a peak stays open'], ['rpm (0.1']),
            'weak without speeds': (({'weak': 0.4, 'drop': ('eRPM',)},), 1, ['cannot be told apart'], ['carries more', 'look at the motor']),
            'no motors': ((gone('motor'),), 1, ['! not logged: the motor commands', 'not logged: cannot tell'], []),
            'no setpoint': ((gone('setpoint'),), 1, ['! not logged: the target of the PID loop', 'cannot tell: setpoint'], []),
            'no PID terms': ((gone('axis'),), 1, ['I term at its limit: cannot tell', 'in the D term none'], ['limit: roll']),
            'no meters': ((gone('vbatLatest', 'amperageLatest'),), 0, ['voltage: not logged', 'current: not logged', 'Nothing about the battery', 'No mAh'], ['mAh in the log', '0.00 V']),
            'meters without a sensor': (({'flat': ('vbatLatest', 'amperageLatest')},), 1, ['! voltage: the field never changes', '! current: the field never changes'], ['mAh in the log']),
            'failsafe': (({'reason': 1},), 1, ['reason of the disarm: failsafe (lost radio signal, or a switch', 'explain-crash'], []),
            'sweeps': (({'sweep': True},), 0, ['it holds chirp sweeps (8 s). They are left out'], ['!']),
            'old firmware': (({'header': OLD45, 'flags': 1 << 20},), 0, ['roll  P 45, I 80, D 30 (rises to 40)', 'does not name its controller', 'limit taken as 400', 'Air Mode on'], ['!']),
            'unknown firmware': (({'header': {'Firmware revision': 'Betaflight 2027.6.0 (abcdef012) STM32F405'}},), 1, ['was not looked at when the script was written', 'Air Mode cannot tell'], []),
            'slow log': (({'den': 4},), 0, ['up to 125 Hz', 'only in part: the motors turn at up to'], ['!']),
            'no air mode': (({'flags': ANGLE},), 0, ['ANGLE 100 %', 'Air Mode off', 'lack of authority is hidden'], ['!']),
        }, self.report)

    def test_power_lost_in_the_air(self):
        data = flight(end=False)
        n = len(data) * 3 // 4
        self.each({'power': ((data[:n],), 1, ['the log stops while the motors are working', 'explain-crash'], [])}, self.report)

    def test_a_pause_is_not_calculated_over(self):
        self.each({'pause': (({'pause': True},), 1, ['gap(s)', 'logging was paused', 'resistance about'], ['more than usual', 'CANNOT TELL'])}, self.report)
        x = bbl.pick(self.dir / 'pause.bbl')
        f = F.Flight(x)
        self.assertEqual(len(x.parts), 2)
        self.assertTrue(all(any(p <= a and z <= e for p, e in x.parts) for a, z in f.blocks))
        self.assertAlmostEqual(f.seconds, 22, delta=0.8)       # the pause is not counted as flying

    def test_many_logs(self):
        data = W.flash(flight(seconds=4, ground=True), flight(), flight(still=True, seconds=8))
        self.each({'many': ((data,), 0, ['3 log(s)', 'log  1:    4.0 s, no flight', 'log  2:   24.0 s, looks like a flight', 'log  3:    8.0 s, probably a bench test', 'Log 2 (the longest)'], []),
                   'empty flash behind a short one': ((W.flash(flight(), flight(seconds=4, ground=True)) + b'\xff' * 2000000,), 0, ['Log 1 (the longest)', ' 18 kB in a second'], ['NO FLIGHT']),
                   'empty flash behind it': ((flight() + b'\xff' * 2000000, '--log', '1'), 0, [' 18 kB in a second'], []),
                   'the third': ((data, '--log', '3'), 1, ['Log 3', 'PROBABLY A BENCH TEST'], ['the longest']),
                   'broken neighbour': ((W.flash(flight(), b'H Product:Blackbox flight data recorder by Nicholas Sherlock\nH Data version:1\n'),), 1, ['! log  2: CANNOT READ', 'Log 1'], []),
                   'no such log': ((data, '--log', '4'), 2, ['there is no number 4'], []),
                   'no log': ((b'hello',), 2, ['no blackbox log'], []),
                   'empty flash': ((b'\xff' * 4096,), 2, ['nothing was recorded'], []),
                   'only a header': ((flight(seconds=1)[:3000],), 1, ['NO FLIGHT', 'no end mark'], [])}, self.report)


class Fleet(Files):
    def test_names_the_quad(self):
        log = self.put('a.bbl', flight(seconds=12))
        entry = {'version': 1, 'quads': {'small': {'name': 'Small one', 'controllers': {'0123456789abcdef01234567': 'first board'}}}}
        for name, d in (('known', entry), ('retired', {'version': 1, 'quads': {'small': {'name': 'S', 'retired': {'0123456789abcdef01234567': 'dead'}}}}), ('other', {'version': 1, 'quads': {}}), ('broken', {'version': 7})):
            (self.dir / name).mkdir()
            (self.dir / name / 'fleet.json').write_text(json.dumps(d))
        for name, word in (('known', ', quad small\n'), ('retired', 'quad small, on a RETIRED controller'), ('other', 'its controller is not in the fleet file'), ('broken', 'the fleet file has mistakes')):
            with self.subTest(name):
                code, text = run('report', log, cwd=self.dir / name)
                self.assertIn(word, text)
                self.assertNotIn('0123456789ab', text)
                self.assertEqual(code, 0)
        self.assertIn('quad small', run('report', log, '--fleet', self.dir / 'known')[1])
        self.assertEqual(run('report', log, '--fleet', self.dir / 'nowhere')[0], 2)


class Compare(Files):
    def compare(self, name, old, new, *more):
        n = name.replace(' ', '-')
        a, b = (self.put(f'{n}-{w}.bbl', d if isinstance(d, bytes) else made(d)) for w, d in (('old', old), ('new', new)))
        return run('compare', a, b, *more, cwd=self.dir)

    def test_compare(self):
        base, less = {'seed': 1}, {'dyn_notch_count': 3}
        self.each({
            'same state': ((base, {'seed': 2}), 0, ['none', 'NOT CHANGED beyond', 'one flight against one'], ['!', 'LOWER', 'HIGHER']),
            'cured': (({'shake': 12}, {'seed': 2, 'header': less}), 1, ['dyn_notch_count: 2 -> 3', 'shaking pitch, filtered', 'LOWER', '! Verdict: CHANGED', 'pitch, filtered: lower'], ['roll, filtered: ', 'no single one']),
            'worse': ((base, {'seed': 2, 'shake': 12}), 1, ['pitch, filtered: higher', 'No setting differs, so look at what else is new'], ['LOWER']),
            'varies by itself': (({'shake': 8, 'swell': True}, {'seed': 2, 'shake': 11, 'swell': True}), 0, ['NOT CHANGED'], ['LOWER', 'HIGHER']),
            'tracking': ((base, {'seed': 2, 'error': 0.25}), 1, ['tracking error roll: higher', 'tracking error yaw: higher'], ['shaking roll, filtered:']),
            'other sticks': ((base, {'seed': 2, 'sticks': 0.4, 'shake': 8, 'shake_axis': 0}), 1, ['cannot tell: other stick work', 'shaking roll, filtered: higher'], ['error roll:', 'error yaw:']),
            'motor': ((base, {'seed': 2, 'weak': 0.2}), 1, ['motor 4 against the mean: higher'], ['shaking roll, filtered:']),
            'battery': ((base, {'seed': 2, 'volts': 14.8}), 1, ['TOO DIFFERENT TO COMPARE', '! battery:'], ['no clear change', 'CHANGED']),
            'speed': ((base, {'seed': 2, 'rpm': 24000}), 1, ['TOO DIFFERENT', '! motor speed:'], ['no clear change']),
            'speed, one motor silent': ((base, {'seed': 2, 'silent': (1,)}), 0, ['NOT CHANGED'], ['motor speed:']),
            'too slow': (({'den': 0}, {'den': 0, 'seed': 2}), 1, ['! NOT COMPARED (too few frames', 'cannot tell: too few frames in a second'], ['HIGHER', 'LOWER']),
            'length': ((base, {'seed': 2, 'seconds': 80}), 1, ['TOO DIFFERENT', '! length:'], ['no clear change']),
            'mode': ((base, {'seed': 2, 'flags': AIR | ANGLE}), 1, ['TOO DIFFERENT', '! Angle: 0 % against 100 %'], ['! Air Mode']),
            'air mode': ((base, {'seed': 2, 'flags': 0}), 1, ['TOO DIFFERENT', '! Air Mode: 100 % against 0 %'], ['! Angle']),
            'firmware': (({'header': OLD45, 'flags': 1 << 20}, base), 1, ['TOO DIFFERENT', '! firmware 4.5.2 against 2026.12.2', 'changed places between'], ['D of roll', 'D of pitch', 'd_min:', '45,80,40', 'iterm_windup:',
                                                                                                                                                        'simplified_dmax_gain']),
            'firmware and D': (({'header': OLD45, 'flags': 1 << 20}, {'header': {'pitchPID': '47,84,46', 'd_max': '40,46,0'}}), 1, ['D of pitch: 34 rising to 46 -> 46 rising to 46'], ['D of roll']),
            'log rate': ((base, {'seed': 2, 'den': 4}), 1, ['P interval: 2 -> 4', 'cannot tell: other log rate', '! NOT COMPARED (other log rate', 'says nothing about vibration'], ['shaking roll, raw: ']),
            'log rate hides shaking': ((base, {'seed': 2, 'den': 4, 'shake': 30}), 1, ['! NOT COMPARED (other log rate', 'shaking pitch, filtered', 'numbers that could be compared'], []),
            'too short': ((base, {'seed': 2, 'seconds': 8}), 1, ['CANNOT COMPARE', '15 are needed'], ['against the mean']),
            'bench': ((base, {'seed': 2, 'still': True}), 1, ['CANNOT COMPARE', 'the new log is no flight'], ['against the mean']),
            'other board': ((base, {'seed': 2, 'header': {'DeviceUID': '89abcdef0123456789abcdef'}}), 1, ['! two different controllers', 'NOT CHANGED'], ['89abcdef01']),
            'missing field': ((base, {'seed': 2, 'drop': ('eRPM', 'gyroUnfilt')}), 0, ['cannot tell, not logged in the new log', '  NOT COMPARED (not logged in the new log): shaking roll, raw', 'numbers that could be compared'], ['! NOT']),
            'the same log': ((base, base), 1, ['THE SAME LOG TWICE'], ['Verdict']),
            'two in a file': ((W.flash(flight(seconds=4, ground=True), flight()), {'seed': 2}, '--old-log', '1'), 1, ['log 1, 4.0 s', 'the old log is no flight'], []),
            'the longest of a file': ((W.flash(flight(), flight(seconds=4, ground=True)) + b'\xff' * 2000000, {'seed': 2}), 0, ['log 1, 24.0 s', 'NOT CHANGED'], []),
            'changed in flight': ((base, {'seed': 2, 'events': [(4000, 'adjustment', 5, 44)]}), 1, ['! new: settings were changed in flight'], []),
        }, self.compare)


class Use(Files):
    def test_wrong_use(self):
        self.assertEqual(run()[0], 2)
        self.assertEqual(run('report')[0], 2)
        self.assertEqual(run('report', self.dir / 'none.bbl')[0], 2)
        log = self.put('a.bbl', flight(seconds=2))
        self.assertEqual(run('report', log, '--lo', '1')[0], 2)
        self.assertEqual(run('compare', log)[0], 2)
        code, text = run('--help')
        self.assertEqual(code, 0)
        self.assertIn('It only reads', text)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ['a.bbl'])


if __name__ == '__main__':
    unittest.main()
