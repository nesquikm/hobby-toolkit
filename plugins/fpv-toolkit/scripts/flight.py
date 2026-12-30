#!/usr/bin/env python3
"""What is in a Betaflight blackbox log, and did a change help? It only reads. It gives no settings advice.
  flight.py report FILE               firmware, settings, all logs of the file, then one log in full: flight or bench, battery, motors, tracking, shaking, log quality
  flight.py compare OLD NEW           which settings differ, the numbers of both flights side by side, and whether they differ by more than they vary inside each flight
Options: --log N (report), --old-log N and --new-log N (compare): which log of a file, as numbered by `report`. Without it the longest one.
         --fleet FILE_OR_FOLDER: names the quad by the number of its controller (see fleet.py). It works without a fleet file.
Lines with ! need your eyes. A field that was not logged is "cannot tell", never zero. Names and the number of the controller are not printed.
Exit code: 0 nothing stands out, 1 something to read, 2 wrong use, or a file that cannot be read."""
import argparse, bisect, contextlib, io, math, sys
from itertools import accumulate
from operator import mul
from pathlib import Path
from statistics import fmean, median
sys.dont_write_bytecode = True      # the plugin folder is read only
import bbl, fleet

AXES = ('roll', 'pitch', 'yaw')
BLOCK = 0.25            # s. All numbers are made from blocks of this length, and no block goes over a gap
ON = 0.10               # motors above this part of their range (mean of all) count as working, below it as idle
PIECES = 6              # compare cuts a flight into this many pieces, to see how much a number varies by itself
SHORT = 15              # s of motors working that compare needs
# Start values, set on the logs of one 75 mm design. They choose what gets a "!", nothing else
SLOW = 100              # frames in a second. A slower log says nothing about vibration
SHAKE, SHAKE_D = (4, 15), (25, 65)      # filtered gyro above about 20 Hz, deg/s rms, and the same in the D term: middle of the flight, worst tenth
STILL, CALM = 15, 60            # deg/s: a quad that never turns faster was hardly flown / may have been held in the hand
MAIN = [('gyroADC[0]', 'the filtered gyro', 'nothing about shaking or tracking can be said'), ('gyroUnfilt[0]', 'the gyro before the filters', 'tune-filters needs it (blackbox_disable_gyrounfilt = OFF)'),
        ('setpoint[0]', 'the target of the PID loop', 'no tracking error (blackbox_disable_setpoint = OFF)'), ('axisP[0]', 'the PID terms', 'nothing about I at its limit (blackbox_disable_pids = OFF)'),
        ('motor[0]', 'the motor commands', 'nothing about balance and limits (blackbox_disable_motors = OFF)'),
        ('eRPM[0]', 'the motor speeds', 'no weak motor, no motor line in the vibration. Needs bidirectional DShot, and blackbox_disable_rpm = OFF'),
        ('vbatLatest', 'the voltage', 'nothing about the battery (no voltage meter, or blackbox_disable_bat = ON)'),
        ('amperageLatest', 'the current', 'no mAh and no resistance (no current sensor, a virtual one, or blackbox_disable_bat = ON)'),
        ('accSmooth[0]', 'the accelerometer', 'flight and bench are harder to tell apart (blackbox_disable_acc = OFF)')]


def rank(v, p):
    """The value below which the part p of the list lies."""
    s = sorted(v)
    return s[min(len(s) - 1, int(p * len(s)))]


def rms(v):
    return math.sqrt(fmean(x * x for x in v))


def solve(a, b):
    """Least squares: the numbers c for which the rows of a times c come closest to b. None if the rows do not decide it."""
    n = len(a[0])
    m = [[sum(r[i] * r[j] for r in a) for j in range(n)] + [sum(r[i] * y for r, y in zip(a, b))] for i in range(n)]
    for i in range(n):
        k = max(range(i, n), key=lambda q: abs(m[q][i]))
        if abs(m[k][i]) < 1e-9:
            return None
        m[i], m[k] = m[k], m[i]
        for q in range(n):
            if q != i:
                f = m[q][i] / m[i][i]
                m[q] = [x - f * y for x, y in zip(m[q], m[i])]
    return [m[i][n] / m[i][i] for i in range(n)]


class Flight:
    """The numbers of one decoded log, by blocks of BLOCK seconds. None = cannot tell."""

    def __init__(self, x):
        self.x, self.n = x, max(4, round(BLOCK * x.rate))
        self.blocks = [(a, a + self.n) for p, z in x.parts for a in range(p, z - self.n + 1, self.n)]
        self.motors = [f'motor[{i}]' for i in range(8) if x.has(f'motor[{i}]')]
        self.erpm = [f'eRPM[{i}]' for i in range(8) if x.has(f'eRPM[{i}]')]
        self.silent = [m for m, e in enumerate(self.erpm) if not any(x.raw[e])]         # the field is there, but the ESC never sent a speed
        if len(self.silent) == len(self.erpm):
            self.erpm = []
        self.lo, self.hi = x.motor_range
        self.power = None
        if self.motors and self.hi > self.lo:
            self.command = [[(v - self.lo) / (self.hi - self.lo) for v in self.mean(m)] for m in self.motors]
            self.power = [fmean(c) for c in zip(*self.command)]
        self.stick = self.means(x.throttle())
        self.spans = self.working(self.power or self.stick)
        # without the first and last half second of each stretch: spin-up and touch-down are no flight
        self.air = [i for a, z in self.spans for i in (range(a + 2, z - 2) if z - a > 8 else range(a, z))]
        self.seconds = sum(z - a for a, z in self.spans) * self.n / x.rate if x.rate else 0.0
        self.sweeps = set()
        if x.debug_mode == 'CHIRP' and x.has('debug[0]'):
            d = x.raw['debug[0]']
            self.sweeps = {i for i, (a, z) in enumerate(self.blocks) if any(d[a:z])}
        self.used = [i for i in self.air if i not in self.sweeps]
        self.speed = [[v * x.factor(e) for v in self.mean(e)] for e in self.erpm]       # Hz
        self.turning = [s for m, s in enumerate(self.speed) if m not in self.silent]
        self.gyro_max = None
        if x.has('gyroADC[0]', 'gyroADC[1]', 'gyroADC[2]'):
            c = [x.raw[f'gyroADC[{i}]'] for i in range(3)]
            fast = sorted(max(max(max(g[a:z]), -min(g[a:z])) for g in c) for a, z in (self.blocks[i] for i in self.air))
            # only while the motors work: arming in the hand is no flight. And not the fastest block of a longer run: one knock or one damaged frame is none either
            self.gyro_max = (fast[-2] if len(fast) >= 20 else fast[-1] if fast else 0) * x.factor('gyroADC[0]')

    # ---- blocks
    def mean(self, name):
        return self.means(self.x.raw[name])

    def means(self, column):
        return None if column is None else [sum(column[a:z]) / self.n for a, z in self.blocks]

    def working(self, level):
        """Stretches of blocks with the motors above idle. Pauses up to 2 s (a dive, a throttle chop) belong to them."""
        out = []
        for i, v in enumerate(level or []):
            if v >= ON:
                if out and i - out[-1][1] <= 2 / BLOCK:
                    out[-1][1] = i + 1
                else:
                    out.append([i, i + 1])
        return [(a, z) for a, z in out if z - a >= 1 / BLOCK]

    def split(self, *names):
        """(slow, fast) rms of each block for a field, or for the first field minus the second. fast = what is left after a running mean of 25 ms: above about 20 Hz."""
        x = self.x
        if not x.has(*names):
            return None
        f, col = x.factor(names[0]), x.raw[names[0]]
        if len(names) > 1:
            col = [a - b for a, b in zip(col, x.raw[names[1]])]
        w = max(3, round(0.025 * x.rate) | 1)
        h, slow, fast = w // 2, {}, {}
        for p, z in x.parts:
            if z - p < w + self.n:
                continue
            c = list(accumulate(col[p:z], initial=0))
            s = [(q - o) / w for o, q in zip(c, c[w:])]             # s[0] belongs to frame p + h
            r = [v - m for v, m in zip(col[p + h:z - h], s)]
            first = bisect.bisect_left(self.blocks, (p, 0))
            for i in range(first, len(self.blocks)):
                a, e = self.blocks[i]
                if e > z:
                    break
                k, m = max(0, a - p - h), e - p - h
                sb, rb = s[k:m], r[k:m]
                if rb:
                    slow[i], fast[i] = math.sqrt(sum(map(mul, sb, sb)) / len(sb)) * f, math.sqrt(sum(map(mul, rb, rb)) / len(rb)) * f
        return slow, fast

    def over(self, table):
        """The values of a {block: value} table or list in the used blocks."""
        if table is None:
            return []
        return [table[i] for i in self.used if i in table] if isinstance(table, dict) else [table[i] for i in self.used]

    # ---- what kind of log
    def flags(self):
        """The switch flags at the start of each block, or None."""
        if not self.x.slow:
            return None
        t = [s for s, _ in self.x.slow]
        return [self.x.slow[max(0, bisect.bisect_right(t, self.x.t[a]) - 1)][1]['flightModeFlags'] for a, _ in self.blocks]

    def share(self, name):
        """Part of the working time with this switch on; None = cannot tell."""
        f = self.flags()
        v = [self.x.mode(f[i], name) for i in self.air] if f else []
        return fmean(v) if v and None not in v else None

    def airmode(self):
        """Air Mode is on by the feature (bit 22) or by a switch."""
        f = self.x.num1('features')
        return 1.0 if f is not None and f >> 22 & 1 else self.share('AIRMODE')

    def kind(self):
        """(word, reason). Words: flight, unclear, bench, ground, unknown."""
        if self.power is None and self.stick is None:
            return 'unknown', 'neither motors nor throttle were logged'
        if self.seconds < 1:
            return 'ground', 'the motors never worked above idle for a second'
        if (self.share('CRASHFLIP') or 0) > 0.5:
            return 'ground', 'crash flip (turtle mode) was switched on while the motors worked'
        if self.gyro_max is None:
            return 'unknown', 'no gyro in the log'
        turn = f'motors worked for {self.seconds:.0f} s, fastest turn {self.gyro_max:.0f} deg/s apart from single moments'
        acc = [self.x.get(f'accSmooth[{i}]') for i in range(3)]
        shake = max(rms([v - m for v in c]) for c in acc for m in [fmean(c)]) if None not in acc else None
        more = '' if shake is None else f', the accelerometer varies by {shake:.2f} g'
        rpm = max((rank(v, 0.95) for v in self.speed), default=0) * 60
        if self.gyro_max < STILL:
            return 'bench', turn + more + (f', up to {rpm:.0f} rpm' if rpm else '')
        if self.gyro_max < CALM or self.seconds < 10:
            return 'unclear', turn + more + ': a short hop, a very calm hover, or a quad held in the hand'
        return 'flight', turn

    # ---- motors
    def hover(self):
        """Blocks of steady hover: slow turning, slow target, power like in the block before."""
        x = self.x
        if self.power is None or self.gyro_max is None:
            return []
        g = [self.mean(f'gyroADC[{i}]') for i in range(3)]
        f, p = x.factor('gyroADC[0]'), self.power
        return [i for i in self.used if i and all(abs(c[i]) * f < 15 for c in g) and abs(p[i] - p[i - 1]) < 0.05 * p[i]]

    def limits(self):
        """(share with a motor at the top, share with another at the bottom at the same time, longest stretch of the second in s) while working.
        Dynamic idle lifts the bottom by up to dyn_idle_max_increase (0.1 %)."""
        if self.power is None or not self.used or len(self.motors) < 2:
            return None
        r = self.hi - self.lo
        lift = (self.x.num1('dyn_idle_max_increase') or 0) / 1000 if self.x.num1('dyn_idle_min_rpm') else 0
        top, low = self.lo + 0.995 * r, self.lo + max(0.02, lift) * r
        cols = [self.x.raw[m] for m in self.motors]
        n = hit = both = run = best = 0
        last = None
        for i in self.used:
            a, z = self.blocks[i]
            run = run if last == a else 0
            last = z
            for v in zip(*(c[a:z] for c in cols)):
                n += 1
                full = max(v) >= top
                hit += full
                if full and min(v) <= low:
                    both, run = both + 1, run + 1
                    best = max(best, run)
                else:
                    run = 0
        return hit / n, both / n, best / self.x.rate

    def i_limit(self, axis):
        """The limit of the I term. 4.5 does not write it into the log: its default is 400."""
        x = self.x
        if x.version < (2025, 12):
            return 400
        wind, top = x.num1('iterm_windup'), x.num1('pidsum_limit_yaw' if axis == 2 else 'pidsum_limit')
        return wind * top / 100 if wind and top else None

    def at_limit(self, axis):
        """Share of the working time with |I| above 90 % of its limit."""
        top, name = self.i_limit(axis), f'axisI[{axis}]'
        if not top or not self.x.has(name) or not self.used:
            return None
        c = self.x.raw[name]
        return sum(sum(abs(v) > 0.9 * top for v in c[a:z]) for a, z in (self.blocks[i] for i in self.used)) / len(self.used) / self.n

    # ---- battery
    def meter(self, name):
        """The block means of a meter, or None if it is missing or never moves (no sensor behind it)."""
        c = self.x.raw.get(name)
        return None if not c or min(c) == max(c) else [v * 0.01 for v in self.mean(name)]

    def cells(self):
        ref, top = self.x.num1('vbatref'), self.x.ints('vbatcellvoltage')
        return int(ref / top[2]) + 1 if ref and top and len(top) == 3 and top[2] else None

    def resistance(self):
        """(mOhm, of the first half, of the second half, None), or three times None and the reason.
        Voltage = a smooth curve over the charge used, minus current times resistance."""
        v, i = self.meter('vbatLatest'), self.meter('amperageLatest')
        if v is None or i is None:
            return None, None, None, 'needs voltage and current'
        k = self.air
        if len(k) * BLOCK < 20:
            return None, None, None, 'needs 20 s with the motors working'
        amps = [i[b] for b in k]
        if rank(amps, 0.95) - rank(amps, 0.05) < 0.3 * fmean(amps):
            return None, None, None, 'the current was too steady to show it'
        q = list(accumulate(i))

        def fit(part, power):
            a, z = q[part[0]], q[part[-1]] or 1
            c = solve([[((q[b] - a) / ((z - a) or 1)) ** n for n in range(power + 1)] + [-i[b]] for b in part], [v[b] for b in part])
            return c and c[-1] * 1000
        half = len(k) // 2
        r = fit(k, 3), fit(k[:half], 2), fit(k[half:], 2)
        if None in r or r[0] <= 0 or min(r[1:]) <= 0 or max(r[1:]) > 1.5 * min(r[1:]):
            return None, None, None, 'the two halves of the flight do not agree'
        return (*r, None)


# ---------------------------------------------------------------- report
def out(text, warn=False):
    """One line of the report. Returns 1 if it needs reading."""
    print(('! ' if warn else '  ') + text)
    return int(bool(warn))


def quad(x, where):
    """Which quad of the fleet file. A search that finds no file is no error, a wrong --fleet is."""
    if not x.uid:
        return 'this log does not name its controller (Betaflight before 2025.12, or an unusual number): ask which quad it is'
    if where:
        f = fleet.load(where)
    else:
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                f = fleet.load()
        except SystemExit:
            return 'not looked up: ' + ('no fleet file here' if 'No fleet.json' in err.getvalue() or 'no fleet file at' in err.getvalue() else 'the fleet file has mistakes, see fleet.py check')
    known = f.controller(x.uid)
    return 'its controller is not in the fleet file' if not known else f'quad {known[0]}' + (', on a RETIRED controller' if known[2] else '')


def damping(x):
    """[(resting D, highest D)] of roll and pitch. The two numbers in the header changed places between 4.5 and 2025.12."""
    r = []
    for i, k in enumerate(('rollPID', 'pitchPID')):
        pid, other = x.ints(k), x.ints('d_max' if x.version >= (2025, 12) else 'd_min')
        if not pid or len(pid) < 3:
            return None
        d, o = pid[2], other[i] if other and len(other) > i else 0
        r.append((d, max(d, o)) if x.version >= (2025, 12) else (o if 0 < o < d else d, d))
    return r


def settings(x):
    d = damping(x)
    # 4.5: the gain switches both ways of raising D; later the stick part (advance) works without it
    moving = x.num1('d_min_gain', 1) if x.version < (2025, 12) else x.num1('d_max_gain', 1) or x.num1('d_max_advance', 1)
    for k, axis in (('rollPID', 0), ('pitchPID', 1), ('yawPID', 2)):
        v, ff = x.ints(k), x.ints('ff_weight')
        if v and len(v) > 2:
            top = f' (rises to {d[axis][1]})' if d and axis < 2 and d[axis][1] > d[axis][0] and moving else ''
            out(f'{AXES[axis]:5} P {v[0]}, I {v[1]}, D {d[axis][0] if d and axis < 2 else v[2]}{top}' + (f', F {ff[axis]}' if ff and len(ff) > axis else ''))
    out(f"dynamic notch {x.h.get('dyn_notch_count', '?')} from {x.h.get('dyn_notch_min_hz', '?')} to {x.h.get('dyn_notch_max_hz', '?')} Hz, RPM filter harmonics {x.h.get('rpm_filter_harmonics', 'not in the log')}, "
        f"bidirectional DShot {'on' if x.num1('dshot_bidir') else 'off'}, motor_poles {x.poles}. More: bbl.py header")


def report_power(f):
    x, n = f.x, 0
    v, i = f.meter('vbatLatest'), f.meter('amperageLatest')
    print('Battery')
    if v is None:
        n += out('voltage: ' + ('the field never changes, so no meter works behind it' if x.has('vbatLatest') else 'not logged'), x.has('vbatLatest'))
    elif f.air:
        c = f.cells()
        before = [v[b] for b in range(f.spans[0][0]) if f.power is None or f.power[b] < ON / 2]
        rest = median(before) if before else (x.num1('vbatref') or 0) / 100
        load = [v[b] for b in f.air]
        n += out(f'{rest:.2f} V at the start' + ('' if before else ' (when the log began)') + f', {median(load):.2f} V in the middle of the flight, lowest {min(load):.2f} V (means of {BLOCK} s)' + (f'. Probably {c} cell(s): {min(load) / c:.2f} V each at the lowest' if c else '') + ('. Under 3 V a cell can damage a pack: look at the pack before you charge it, a swollen one never' if c and min(load) / c < 3 else ''), bool(c) and min(load) / c < 3)
    if i is None:
        n += out('current: ' + ('the field never changes, so no sensor works behind it' if x.has('amperageLatest') else 'not logged: no sensor, or a virtual one'), x.has('amperageLatest'))
    elif f.air:
        used = sum(i) * f.n / x.rate / 3.6
        a = [i[b] for b in f.air]
        out(f'{fmean(a):.1f} A on average, {max(a):.1f} A at most, {used:.0f} mAh in the log. The scale of the sensor is not checked: compare with what the charger puts back')
        if v is not None:
            r, one, two, why = f.resistance()
            out(f'resistance about {r:.0f} mOhm for the whole pack with plug and wires (first half {one:.0f}, second {two:.0f}). Compare only with the same pack, quad and temperature' if r else f'resistance: cannot tell, {why}')
    return n


def report_motors(f):
    x, n = f.x, 0
    print('Motors')
    if f.power is None:
        return out('not logged: cannot tell')
    if f.silent and not f.erpm:
        n += out('all motor speeds are 0 in the whole log: no telemetry arrived, so the speeds are not known', True)
    elif f.silent:
        n += out(f'motor {", ".join(str(m + 1) for m in f.silent)} never reported a speed: its telemetry does not work, or it never turned. The RPM filter cannot follow it', True)
    still = f.hover()
    if len(still) * BLOCK < 5:
        out(f'balance: not enough data, only {len(still) * BLOCK:.0f} s of steady hover (5 are needed)')
    else:
        c = [median(m[b] for b in still) for m in f.command]
        out(f'steady hover, {len(still) * BLOCK:.0f} s: command ' + ', '.join(f'{100 * v:.0f}' for v in c) + ' %' + (', speed ' + ', '.join('?' if m in f.silent else f'{median(s[b] for b in still) * 60:.0f}' for m, s in enumerate(f.speed)) + ' rpm' if f.erpm else ', no speeds'))
        if len(f.motors) == 4:
            out('motors 1-4 are rear right, front right, rear left, front left if the mixer is the normal X')
        s = [median(m[b] for b in still) for m in f.speed]
        for m, v in enumerate(c):
            off = v / fmean(c) - 1
            if abs(off) < 0.10:
                continue
            text = f'motor {m + 1} gets {abs(100 * off):.0f} % {"more" if off > 0 else "less"} command than the average'
            turn = s[m] / fmean(s) - 1 if len(s) == len(c) and not f.silent and fmean(s) else None
            if off < 0:
                out(text)
            elif turn is None:
                n += out(text + ': more load on that corner, or a weak motor. Without speeds it cannot be told apart', off >= 0.20)
            elif turn < 0.25 * off:
                n += out(text + f' and turns {100 * turn:+.0f} %: look at the motor, its propeller, bearing and ESC', True)
            else:
                n += out(text + f' and turns {100 * turn:+.0f} %: that corner carries more (centre of gravity, bent arm), or its propeller lifts less', off >= 0.20)
    lim = f.limits()
    if lim:
        hit, both, longest = lim
        sag = 'vbat_sag_compensation is on, and with a full battery the firmware keeps the motors below the top of their range'
        if not hit and x.num1('vbat_sag_compensation'):
            out(f'motors at their limit: cannot tell. {sag}')
        elif not hit:
            out('no motor reached the top of its range')
        else:
            thrust = hit - both
            part = lambda v: f'{100 * v:.2f} %' if v >= 0.0001 else 'under 0.01 %'
            if both:
                n += out(f'{part(both)} of the time one motor was at the top and another at the bottom: no authority left in these moments, the quad could not turn as asked. Longest stretch {1000 * longest:.0f} ms', both > 0.002)
            if thrust:
                n += out(f'{part(thrust)} of the time a motor was at the top but none at the bottom: only thrust was missing, attitude was still held', thrust > 0.03)
            if x.num1('vbat_sag_compensation'):
                out(f'there can be more such moments: {sag}')
        if f.airmode() is not None and f.airmode() < 0.9:
            out('without Air Mode the firmware holds the motors back below half throttle, so a lack of authority is hidden here')
    if f.erpm and f.used:
        low = ['?' if m in f.silent else f'{rank([v for b in f.used for v in x.raw[e][slice(*f.blocks[b])]], 0.001) * x.factor(e) * 60:.0f}' for m, e in enumerate(f.erpm)]
        aim = x.num1('dyn_idle_min_rpm') or 0
        out('lowest speed in flight ' + ', '.join(low) + ' rpm (0.1 % of the time below it), ' + (f'dynamic idle aims at {aim * 100}' if aim else 'dynamic idle is off'))
        for m, e in enumerate(f.erpm):
            if m >= len(f.command):
                break
            dead = sum(1 for b in f.used if f.command[m][b] > 0.05 and not any(x.raw[e][slice(*f.blocks[b])]))
            if dead and any(x.raw[e]):
                n += out(f'motor {m + 1} reports no rotation for {dead * BLOCK:.2f} s while it is driven: stopped, or its telemetry failed. Use the explain-crash skill', True)
    return n


def report_control(f):
    x, n = f.x, 0
    print('Tracking: target minus gyro, slow part (below about 20 Hz)')
    for i, axis in enumerate(AXES):
        e, s = f.split(f'setpoint[{i}]', f'gyroADC[{i}]'), f.split(f'setpoint[{i}]')
        if not e:
            out(f'{axis:5} cannot tell: setpoint or gyro not logged')
            continue
        err, want = f.over(e[0]), f.over(s[0])
        if not err:
            out(f'{axis:5} no data')
            continue
        r, w = rms(err), rms(want)
        out(f'{axis:5} {r:5.1f} deg/s rms, target {w:.0f}' + (f', so {100 * r / w:.0f} %' if w >= 10 else ': hardly any stick, so no percentage'))
    limits = [f.at_limit(i) for i in range(3)]
    if None in limits:
        out('I term at its limit: cannot tell')
    else:
        n += out('I term above 90 % of its limit: ' + ', '.join(f'{a} {100 * v:.1f} %' for a, v in zip(AXES, limits)) + ' of the time' + (' (limit taken as 400, the default: 4.5 does not log it)' if x.version < (2025, 12) else '')
                 + ('. Look for a bent arm, a weak motor, the centre of gravity, or motors at their limit' if max(limits) > 0.01 else ''), max(limits) > 0.01)
    print('Shaking above about 20 Hz, deg/s rms: middle of the flight / worst tenth')
    raw = [f.split(f'gyroUnfilt[{i}]') for i in range(3)]
    unfit = []
    for i, axis in enumerate(AXES):
        g, d = f.split(f'gyroADC[{i}]'), f.split(f'axisD[{i}]')
        v = f.over(g[1]) if g else []
        if not v or x.rate < SLOW:
            out(f'{axis:5} cannot tell: ' + ('gyro not logged' if not g else f'only {x.rate:.0f} frames in a second' if v else 'no data'))
            continue
        show = lambda t: f'{median(t):.1f} / {rank(t, 0.9):.1f}'
        dv, rv = f.over(d[1]) if d else [], f.over(raw[i][1]) if raw[i] else []
        out(f'{axis:5} after the filters {show(v)}, before {show(rv) if rv else "not logged"}, in the D term {show(dv) if dv else "none"}')
        if any(t and (median(t) > mid or rank(t, 0.9) > top) for t, (mid, top) in ((v, SHAKE), (dv, SHAKE_D))):
            unfit.append(axis)
    if unfit:
        n += out(f'more than usual on {" and ".join(unfit)}. The tune-filters skill says where it comes from. (The limits are {SHAKE[0]} / {SHAKE[1]} after the filters and {SHAKE_D[0]} / {SHAKE_D[1]} in the D term. '
                 'They come from one 75 mm design: an earlier good flight of this quad is a better measure)', True)
    return n


def quality(f):
    x, n = f.x, 0
    print('The log')
    out(f'{x.rate:.0f} frames in a second: vibration up to {x.rate / 2:.0f} Hz can be seen, everything faster shows up at a false frequency')
    if x.length > 5:
        out(f'{x.size / x.length / 1000:.0f} kB in a second: 16 MB of memory last about {16e6 / (x.size / x.length) / 60:.0f} minutes at this rate and with these fields')
    n += sum(out(p, True) for p in x.problems)
    for name, what, lost in MAIN:
        if not x.has(name):
            n += out(f'not logged: {what}. {lost[0].upper() + lost[1:]}', name not in ('accSmooth[0]', 'amperageLatest', 'vbatLatest'))
    changed = [v for _, k, v in x.events if k == 'adjustment']
    if changed:
        n += out(f'settings were changed in flight ({len(changed)} step(s), function {", ".join(sorted({str(a) for a, _ in changed}))}): the settings above are those at the start of the log', True)
    kind, _ = f.kind()
    flown = kind in ('flight', 'unclear') and f.seconds >= 10
    top = max((rank(v, 0.95) for v in ([s[b] for b in f.air] for s in f.speed) if v), default=0)
    if not flown:
        noise = 'no, it needs 10 s in the air or more'
    elif not x.has('gyroUnfilt[0]', 'gyroADC[0]'):
        noise = 'no, gyro fields are missing'
    elif x.rate < SLOW:
        noise = 'no, the log is too slow'
    else:
        noise = 'yes' + ('' if f.erpm else ', but without motor speeds the source of a peak stays open')
        if top and top > x.rate / 2:
            noise = f'only in part: the motors turn at up to {top:.0f} Hz and the log shows {x.rate / 2:.0f}. Log faster'
        elif top * 2 > x.rate / 2:
            noise += ', up to the speed of the motors. To see twice and three times that speed log faster'
    out(f'good for tune-filters: {noise}')
    out('good for tune-pids: ' + (f'it holds chirp sweeps ({len(f.sweeps) * BLOCK:.0f} s). They are left out of the numbers above' if f.sweeps else 'chirp was set as debug mode, but no sweep ran' if x.debug_mode == 'CHIRP' else 'only to see how the quad follows the sticks: no chirp in it'))
    if x.debug_mode not in ('NONE', 'CHIRP'):
        out(f'debug mode {x.debug_mode}')
    return n


def ending(f):
    """How the log ended, if that needs a look."""
    x = f.x
    why = [v for _, k, v in x.events if k == 'disarm']
    if why and why[-1] not in (3, 4):
        return f'reason of the disarm: {bbl.DISARM.get(why[-1], why[-1])}' + (' (lost radio signal, or a switch set to failsafe)' if why[-1] == 1 else '') + '. If that was not planned: explain-crash'
    if x.end == 'no end' and f.spans and len(f.blocks) - f.spans[-1][1] <= 2:
        return 'the log stops while the motors are working. Full memory is harmless, lost power is not: explain-crash tells them apart as far as a log can'


WORD = {'flight': 'looks like a flight', 'unclear': 'short or calm', 'bench': 'probably a bench test', 'ground': 'no flight', 'unknown': 'cannot tell what it is'}


def report(a):
    every, n = bbl.logs(a.file), 0
    good = [x for x in every if isinstance(x, bbl.Log)]
    chosen = bbl.pick(a.file, a.log) if a.log is not None or not good else max(good, key=lambda x: x.size)      # pick() stops with a reason
    seen = {}
    print(f'{Path(a.file).name}: {len(every)} log(s)')
    for x in every:
        if not isinstance(x, bbl.Log):
            n += out(bbl.line(x).strip(), True)
            continue
        if x.number == chosen.number:
            x = chosen
        x.decode()
        x.data = b''
        f = Flight(x)
        if x is chosen:
            main = f
        kind, why = f.kind()
        n += out(f'log {x.number:2}: {x.length:6.1f} s, {WORD[kind]}' + f' ({why.split(", the acc")[0]})' + (f', {len(x.problems)} problem(s)' if x.problems else ''), x.problems)
        seen[x.number] = kind
        if x is not chosen:
            x.raw = {}
    x, f = chosen, main
    print(f'\nLog {x.number}' + (' (the longest)' if a.log is None and len(good) > 1 else ''))
    out(f'{x.fw}, {x.length:.1f} s, ' + quad(x, a.fleet))
    if x.version[:2] not in ((4, 5), (2025, 12), (2026, 6), (2026, 12)):
        n += out('this version of Betaflight was not looked at when the script was written: read the numbers with care', True)
    settings(x)
    mode = [f'{w} {100 * s:.0f} %' for w in ('ANGLE', 'HORIZON') for s in [f.share(w)] if s]
    air = f.airmode()
    if f.air:
        out('switches: ' + (', '.join(mode) + ' of the working time' if mode else 'no Angle or Horizon' if x.slow else 'cannot tell') + ', Air Mode ' + ('cannot tell' if air is None else 'on' if air > 0.9 else 'off' if air < 0.1 else f'{100 * air:.0f} %'))
    kind, why = f.kind()
    if kind != 'flight':
        n += out({'ground': 'NO FLIGHT: ', 'bench': 'PROBABLY A BENCH TEST, NOT A FLIGHT: ', 'unclear': 'CANNOT TELL IF IT FLEW: ', 'unknown': 'CANNOT TELL IF IT FLEW: '}[kind] + why, True)
    end = ending(f)
    if end:
        n += out(end, True)
    if f.used and kind not in ('ground', 'bench'):
        n += report_power(f) + report_motors(f) + report_control(f)
    elif kind in ('ground', 'bench'):
        out('so nothing is said about battery, motors, tracking and shaking')
    n += quality(f)
    return min(n, 1)


# ---------------------------------------------------------------- compare
SKIP = ('Field ', 'Product', 'Data version', 'Firmware', 'Build key', 'Release name', 'Board information', 'P ratio', 'vbatref', 'rc_smoothing_active', 'rc_smoothing_rx', 'fields_disabled', 'debug_mode', 'gyro_scale')
RENAMED = {'simplified_dmax_gain': 'simplified_d_max_gain', 'dshot_idle_value': 'motor_idle'}


def differ(p, q):
    """Settings that differ in the two headers, as lines of text. The D values are compared by what they do, not by their names."""
    r, cross = [], (p.version >= (2025, 12)) != (q.version >= (2025, 12))
    keep = lambda x: {RENAMED.get(k, k): v for k, v in x.h.items() if not k.startswith(SKIP) and not bbl.PRIVATE.search(k)}
    a, b = keep(p), keep(q)
    if cross:
        d, e = damping(p), damping(q)
        for h in a, b:
            h.pop('d_min', 0), h.pop('d_max', 0), h.pop('iterm_windup', 0)
            for k in ('rollPID', 'pitchPID'):
                h[k] = ','.join(h.get(k, '').split(',')[:2]) + ' (P, I)'
        r += ['D and d_min / d_max changed places between Betaflight 4.5 and 2025.12, so they are compared here as resting and highest value. Never copy them by name',
              'iterm_windup is a percentage with another meaning on each side: not compared']
        for i in range(2):
            if d and e and d[i] != e[i]:
                r.append(f'D of {AXES[i]}: {d[i][0]} rising to {d[i][1]} -> {e[i][0]} rising to {e[i][1]}')
    r += [f'{k}: {a[k]} -> {b[k]}' for k in a if k in b and a[k] != b[k]]
    only = [[k for k in s if k not in t] for s, t in ((a, b), (b, a))]
    for where, keys in zip(('old', 'new'), only):
        if keys:
            r.append(f'only in the {where} log ({len(keys)}): {", ".join(keys[:12])}' + (', ...' if len(keys) > 12 else ''))
    return r


def pieces(f, values, group):
    """One number for each of PIECES equal pieces of the flight: the median, or for the tracking error the rms (it lives in the short moments with stick).
    values: {block: number} or a list over all blocks."""
    if values is None:
        return None
    k = [i for i in f.used if not isinstance(values, dict) or i in values]
    if len(k) < 2 * PIECES:
        return None
    return [(rms if group == 'stick' else median)([values[i] for i in k[len(k) * p // PIECES:len(k) * (p + 1) // PIECES]]) for p in range(PIECES)]


def measures(f):
    """{name: (unit, smallest difference worth a word, group, values)}"""
    r = {}
    pct = lambda c: None if c is None else [100 * v for v in c]
    for i, axis in enumerate(AXES):
        e, g, u, d = f.split(f'setpoint[{i}]', f'gyroADC[{i}]'), f.split(f'gyroADC[{i}]'), f.split(f'gyroUnfilt[{i}]'), f.split(f'axisD[{i}]')
        r[f'tracking error {axis}'] = ('deg/s', 1.0, 'stick', e and e[0])
        r[f'shaking {axis}, filtered'] = ('deg/s', 0.4, 'rate', g and g[1])
        r[f'shaking {axis}, raw'] = ('deg/s', 2.0, 'rate', u and u[1])
        if i < 2:
            r[f'shaking in D {axis}'] = ('', 2.0, 'rate', d and d[1])
    r['motor command, mean'] = ('%', 1.0, '', pct(f.power))
    for m, s in enumerate(f.command if f.power else []):
        r[f'motor {m + 1} against the mean'] = ('%', 3.0, '', [100 * (v / p - 1) if p else 0 for v, p in zip(s, f.power)])
    r['motor speed, mean'] = ('rpm', 300, '', [60 * fmean(v) for v in zip(*f.turning)] if f.turning else None)
    r['current'] = ('A', 0.3, '', f.meter('amperageLatest'))
    return r


def apart(p, q):
    """Why these two flights cannot answer the question."""
    r = []
    for word, f in (('old', p), ('new', q)):
        kind, why = f.kind()
        if kind not in ('flight', 'unclear'):
            r.append(f'the {word} log is no flight: {why}')
        elif len(f.used) * BLOCK < SHORT:
            r.append(f'the {word} flight has only {len(f.used) * BLOCK:.0f} s that can be used, {SHORT} are needed')
    if r:
        return r
    x, y = p.x, q.x
    if x.version[:2] != y.version[:2]:
        r.append(f'firmware {".".join(map(str, x.version))} against {".".join(map(str, y.version))}')
    if not 1 / 3 <= p.seconds / q.seconds <= 3:
        r.append(f'length: {p.seconds:.0f} s against {q.seconds:.0f} s in the air')
    v, w = p.meter('vbatLatest'), q.meter('vbatLatest')
    if v and w:
        v, w = median(p.over(v)), median(q.over(w))
        if abs(v / w - 1) > 0.05:
            r.append(f'battery: {v:.2f} V against {w:.2f} V in the middle of the flight')
    if p.turning and q.turning:
        s, t = (median(f.over([fmean(c) for c in zip(*f.turning)])) for f in (p, q))
        if s and t and abs(s / t - 1) > 0.10:
            r.append(f'motor speed: {60 * s:.0f} against {60 * t:.0f} rpm (normal after new propellers or motors, or with another weight; then only repeated flights help)')
    for name, a, b in (('Angle', p.share('ANGLE'), q.share('ANGLE')), ('Horizon', p.share('HORIZON'), q.share('HORIZON')), ('Air Mode', p.airmode(), q.airmode())):
        if a is not None and b is not None and abs(a - b) > 0.3:
            r.append(f'{name}: {100 * a:.0f} % against {100 * b:.0f} % of the time')
    return r


def compare(a):
    x, y = (bbl.pick(path, number) for path, number in ((a.old, a.old_log), (a.new, a.new_log)))
    x.data, y.data, n = b'', b'', 0
    for word, z, path in (('old', x, a.old), ('new', y, a.new)):
        print(f'{word}: {Path(path).name}, log {z.number}, {z.length:.1f} s, {z.rate:.0f} frames in a second (up to {z.rate / 2:.0f} Hz), {z.fw}, {quad(z, a.fleet)}')
        for t in z.problems:
            n += out(f'{word}: {t}', True)
        if any(k == 'adjustment' for _, k, _ in z.events):
            n += out(f'{word}: settings were changed in flight, so the header below shows only how it began', True)
    if len(x.t) and x.h == y.h and x.raw == y.raw:
        return out('THE SAME LOG TWICE. If the memory was not erased, a later download still holds the earlier logs: choose with --old-log and --new-log', True)
    if x.uid and y.uid and x.uid != y.uid:
        n += out('two different controllers: another quad, or a new board', True)
    print('\nSettings that differ (from the header, the state at the start of each log)')
    d = differ(x, y)
    n += len(d)
    for t in d:
        out(t)
    if not d:
        out('none')
    p, q = Flight(x), Flight(y)
    bad = apart(p, q)
    if any('is no flight' in t or 'can be used' in t for t in bad):
        print('\nVerdict: CANNOT COMPARE')
        for t in bad:
            out(t, True)
        return 1
    # rows that these two logs cannot compare although the rest can be compared
    weak = {}
    if min(x.rate, y.rate) < SLOW:
        weak['rate'] = 'too few frames in a second'
    elif abs(x.rate / y.rate - 1) > 0.05:
        weak['rate'] = 'other log rate: fast vibration folds down differently'
    want = [[rms(f.over(s[0])) if (s := f.split(f'setpoint[{i}]')) and f.over(s[0]) else None for i in range(3)] for f in (p, q)]
    print(f'\n{"":26}{"old":>9}{"new":>9}         range inside each flight ({PIECES} pieces)')
    moved, same, left, m, k = [], [], {}, measures(p), measures(q)
    for name, (unit, least, group, values) in m.items():
        o, w = pieces(p, values, group), pieces(q, k[name][3], group) if name in k else None
        if not o or not w:
            why = 'not logged in ' + ('both' if not o and not w else 'the old log' if not o else 'the new log')
            out(f'{name:24}cannot tell, {why}')
            left.setdefault(why, []).append((name, group))
            continue
        i, j = median(o), median(w)
        if group == 'stick':
            s = [c[AXES.index(name.split()[-1])] for c in want]
            why = 'other stick work' if None in s or max(s) > 1.5 * max(min(s), 10) else None
        else:
            why = weak.get(group)
        # different only if the two ranges do not touch, and by an amount that matters
        split = (max(o) < min(w) or max(w) < min(o)) and abs(i - j) > max(least, 0.1 * abs(i) if '%' not in unit else 0)
        word = f'cannot tell: {why}' if why else ('LOWER' if j < i else 'HIGHER') if split else 'no clear change'
        if why:
            left.setdefault(why, []).append((name, group))
        else:
            (moved if split else same).append((name, 'lower' if j < i else 'higher'))
        digits = 0 if unit == 'rpm' else 1
        line = f'{name:24}{i:9.{digits}f}{j:9.{digits}f} {unit:6}  {f"{min(o):.{digits}f} to {max(o):.{digits}f}":17}| {min(w):.{digits}f} to {max(w):.{digits}f}'
        out(line if bad else f'{line:84} {word}')
    for word, f in (('old', p), ('new', q)):
        lim, r = f.limits(), f.resistance()
        out(f'{word}: ' + (f'a motor at the top {100 * lim[0]:.2f} % of the time, ' if lim else '') + (f'battery about {r[0]:.0f} mOhm' if r[0] else f'resistance cannot tell ({r[3]})') + '. No verdict: one number for each flight has no range')
    print()
    if bad:
        print('Verdict: TOO DIFFERENT TO COMPARE. The numbers above are facts about each flight, not the effect of a change')
        for t in bad:
            out(t, True)
        return 1
    if moved:
        n += out('Verdict: CHANGED beyond the range inside each flight: ' + '; '.join(f'{a}: {b}' for a, b in moved), True)
        if len(moved) == 1:
            out(f'Only one of {len(moved) + len(same)} numbers moved. That also happens between two flights in the same state')
        if not d:
            out('No setting differs, so look at what else is new: parts, repairs, battery, wind, flying style')
    else:
        out(('Verdict: NOT CHANGED beyond the range inside each flight' + (f', in the {len(same)} numbers that could be compared' if left else '')) if same else 'Verdict: CANNOT TELL, no number could be compared')
        n += not same
    for why, names in left.items():
        # without the shaking after the filters a quad that got much worse would look unchanged
        blind = any(g == 'rate' and 'filtered' in t for t, g in names)
        n += out(f'NOT COMPARED ({why}): {", ".join(t for t, _ in names)}' + ('. This pair says nothing about vibration: run `report` on each log, and compare two flights with the same logging' if blind else ''), blind)
    out('This is one flight against one. Wind, battery and flying style differ too, and a fault can come and go: fly the new state again, or go back once, before you call it the cause')
    if len(d) > 1:
        out('More than one setting differs, so no single one can be named as the cause')
    return min(n, 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    sub = p.add_subparsers(dest='command', metavar='report | compare')
    r, c = sub.add_parser('report', allow_abbrev=False), sub.add_parser('compare', allow_abbrev=False)
    r.add_argument('file')
    r.add_argument('--log', type=int)
    for k in ('old', 'new'):
        c.add_argument(k)
        c.add_argument(f'--{k}-log', type=int)
    for s in (r, c):
        s.add_argument('--fleet')
    a = p.parse_args()
    if not a.command:
        p.print_usage(sys.stderr)
        sys.exit(2)
    sys.exit(report(a) if a.command == 'report' else compare(a))


if __name__ == '__main__':
    main()
