#!/usr/bin/env python3
"""Looks in a Betaflight blackbox log for the moment when a flight went wrong, prints the seconds around it, and weighs the possible causes. It only reads.
  crash.py FILE [--log N] [--seconds S] [--at T]
  --log N      which log of the file, as numbered by `bbl.py list`. Without it the longest one, which is often NOT the one with the crash
  --seconds S  length of the timeline, 1 to 30 (3)
  --at T       look at this moment (seconds from the start of the log) instead of the end, for example a knock that the quad survived
It says what fits, what speaks against it and what is missing. No cause is ever proven by a log alone.
Exit code: 0 no crash found and nothing to read, 1 something to read, 2 wrong use, or a file that cannot be read."""
import argparse, sys
from bisect import bisect_right
from itertools import accumulate
from math import acos, degrees
from pathlib import Path
from statistics import median
sys.dont_write_bytecode = True      # the plugin folder is read only
import bbl

# Limits. Measured on ordinary flights of one 75 mm whoop design and six public flights of other quads; the real faults they are meant for were only invented (references/crash-signs.md).
LOST, LOST_S = 300, 0.05            # deg/s between gyro and setpoint (see LATE). Ordinary flights without a knock: up to 0.02 s
KNOCK = 4                           # g, change of the accelerometer within 10 ms
FROZEN_S, STALE_S = 0.05, 0.1       # healthy: the same gyro values for up to 0.017 s, the same motor speed for up to 0.024 s
LATE = 0.08                         # s that a quad may take to follow its setpoint
SLOW, SLOW_S = 0.5, 0.04            # part of the speed that belongs to the command
FAST, FAST_S = 1.4, 0.08
SHAKE = 25                          # deg/s rms above about 25 Hz, filtered gyro. Clean flights: up to 18
CORNER = ('rear right', 'front right', 'rear left', 'front left')      # standard quad X order
ROLL, PITCH = (-1, -1, 1, 1), (1, -1, 1, -1)
MODES = ('ANGLE', 'HORIZON', 'AIRMODE', 'CHIRP', 'CRASHFLIP', 'FAILSAFE', 'GPS RESCUE')
NAMES = ('roll', 'pitch', 'yaw')


def switch(x, flags, name):
    """Like Log.mode, with two more switches. None = not known for this version."""
    if name in ('FAILSAFE', 'GPS RESCUE'):
        bits = {(4, 5): (6, 7), (2025, 12): (8, 10), (2026, 6): (8, 10), (2026, 12): (8, 10)}.get(x.version[:2])
        return bits and bool(flags >> bits[name != 'FAILSAFE'] & 1)
    return x.mode(flags, name)


def modes(x, flags):
    return [m for m in MODES if switch(x, flags, m)]


class Flight:
    """The columns of one log, and the part of it from arming to disarming that is looked at: frames a to z."""

    def __init__(self, x, at=None):
        self.x, self.t, self.rate = x, x.t, x.rate
        three = lambda n: [x.get(f'{n}[{i}]') for i in range(3)] if x.has(*(f'{n}[{i}]' for i in range(3))) else None
        self.gyro, self.want, self.acc = three('gyroADC'), three('setpoint'), three('accSmooth')
        raw = 'gyroUnfilt' if x.has('gyroUnfilt[0]', 'gyroUnfilt[1]', 'gyroUnfilt[2]') else 'gyroADC'
        self.same = [x.raw[f'{raw}[{i}]'] for i in range(3)] if self.gyro or raw == 'gyroUnfilt' else None
        self.motors = sum(f'motor[{i}]' in x.names for i in range(8))
        lo, hi = x.motor_range
        self.cmd = [[(v - lo) / ((hi - lo) or 1) for v in x.raw[f'motor[{i}]']] for i in range(self.motors)]
        self.hz = [x.get(f'eRPM[{i}]') for i in range(self.motors)] if self.motors and x.has(*(f'eRPM[{i}]' for i in range(self.motors))) else None
        if self.hz and not any(any(h) for h in self.hz):
            self.hz = None                      # a column of zeros is no telemetry
        self.quad = self.motors == 4
        self.thr, self.volt, self.amp = x.throttle(), x.get('vbatLatest'), x.get('amperageLatest')
        q = three('imuQuaternion')
        self.up = [1 - 2 * (a * a + b * b) / 32767 ** 2 for a, b in zip(q[0], q[1])] if q else None        # cosine of the tilt
        self.starts = [a for a, _ in x.parts]
        n = len(self.t)
        cuts = [0]                              # logging mode ALWAYS: several flights in one log
        for s, kind, _ in x.events:
            if kind == 'disarm' and self.at(s) < n - self.n(1):
                cuts.append(self.at(s) + 1)
        cuts.append(n)
        parts = [(a, z) for a, z in zip(cuts, cuts[1:]) if z - a > 1]
        fits = [p for p in parts if at is not None and self.t[p[0]] <= at <= self.t[p[1] - 1]]
        busy = [p for p in parts if self.thr is None or max(self.thr[p[0]:p[1]]) > 0.1]
        self.a, self.z = (fits or busy or parts)[-1]
        self.flights = len(busy)
        t0, t1 = self.t[self.a], self.t[self.z - 1]
        self.disarm = next((v for s, kind, v in reversed(x.events) if kind == 'disarm' and t0 <= s <= t1 + 0.01), None)
        self.err = [max(abs(g - w) for g, w in zip(a, b)) for a, b in zip(zip(*self.gyro), zip(*self.want))] if self.gyro and self.want else None
        power = self.thr or ([sum(v) / self.motors for v in zip(*self.cmd)] if self.motors else None)
        self.power, fly = power, [v for v in power[self.a:self.z] if v > 0.1] if power else []
        self.forgive()
        self.cruise, self.fly_s = (median(fly), len(fly) / self.rate) if fly else (0, 0.0)
        self.grid = self.table = None
        if self.motors:
            self.speeds()
        self.dead = self.powerless()

    def forgive(self):
        """A quad answers late, above all with the throttle down. So a gyro inside of what was asked during the last LATE seconds is no error."""
        for i in range(self.a, self.z) if self.err else ():
            if self.err[i] > 100:
                k = self.back(i, LATE)
                self.err[i] = max(0, *(max(g[i] - max(w[k:i + 1]), min(w[k:i + 1]) - g[i]) for g, w in zip(self.gyro, self.want)))

    def n(self, seconds):
        return max(1, round(seconds * self.rate))

    def at(self, seconds):
        return max(0, min(len(self.t) - 1, bisect_right(self.t, seconds + 1e-7) - 1))

    def whole(self, i, j):
        """Are the frames i to j one unbroken piece?"""
        return bisect_right(self.starts, i) == bisect_right(self.starts, j)

    def back(self, i, seconds):
        """The frame that many seconds earlier, but not beyond a gap or the start of the flight."""
        return max(self.a, self.starts[bisect_right(self.starts, i) - 1], i - self.n(seconds))

    def mean(self, v, i, j):
        v = v[max(0, i):max(i, j) + 1]
        return sum(v) / len(v) if v else 0

    def runs(self, true, shortest, step=1):
        """[(first, last frame)] of the pieces where true(k) holds long enough. Never across a gap."""
        out, first, last = [], None, None
        for k in range(self.a, self.z, step):
            if true(k) and (first is None or self.whole(last, k)):
                first, last = k if first is None else first, k
                continue
            if first is not None and self.t[last] - self.t[first] >= shortest:
                out.append((first, last))
            first = last = None
        if first is not None and self.t[last] - self.t[first] >= shortest:
            out.append((first, last))
        return out

    def speeds(self):
        """Every 10 ms: the command of each motor (mean of 50 ms, a motor follows late) and its speed. And which speed belongs to which command, learned from this flight."""
        self.step = step = self.n(0.01)
        cs = [list(accumulate(c, initial=0)) for c in self.cmd]
        w = self.n(0.05)
        self.grid = {}
        for k in range(self.a, self.z, step):
            i = self.back(k, 0.05)
            if k - i >= min(w, k - self.a) and self.whole(i, k):
                self.grid[k] = ([(c[k + 1] - c[i]) / (k + 1 - i) for c in cs], [h[k] for h in self.hz] if self.hz else None)
        if not self.hz:
            return
        bins = {}
        for c, h in self.grid.values():
            for a, b in zip(c, h):
                bins.setdefault(int(a * 25), []).append((a, b))
        rows = [(median(a for a, _ in v), median(b for _, b in v)) for _, v in sorted(bins.items()) if len(v) >= 40]
        if self.fly_s >= 3 and len(rows) > 2:           # never falling: else a motor that fails for long at full command would teach that this is normal
            self.table = list(zip([c for c, _ in rows], accumulate([h for _, h in rows], max)))

    def belongs(self, c):
        """The motor speed that belongs to a command, None outside of what this flight has shown."""
        r = self.table
        if not r or not r[0][0] <= c <= r[-1][0] + 0.02:
            return None
        for (a, b), (d, e) in zip(r, r[1:]):
            if c <= d:
                return b + (e - b) * (c - a) / ((d - a) or 1)
        return r[-1][1]

    def least(self, c):
        """Like belongs(), but a command above all that the flight has shown needs at least the highest known speed."""
        return self.table[-1][1] if self.table and c > self.table[-1][0] else self.belongs(c)

    # ---- signs
    def episodes(self):
        """Moments when the quad did not do what was asked, or was hit: [{first, last, lost (s), err, knock (g), hit (frame)}]"""
        out, d = [], self.n(0.01)
        err, acc = self.err, list(zip(*self.acc)) if self.acc else None
        for i in range(self.a, self.z):
            e, g = err[i] if err else 0, 0
            if acc and i - self.a >= d and self.whole(i - d, i):
                (p, q, r), (u, v, w) = acc[i], acc[i - d]
                g = ((p - u) ** 2 + (q - v) ** 2 + (r - w) ** 2) ** 0.5
            if e <= LOST and g < KNOCK:
                continue
            if not out or self.t[i] - self.t[out[-1]['last']] > 0.3:
                out.append({'first': i, 'last': i, 'lost': 0, 'err': 0, 'knock': 0, 'hit': None})
            o = out[-1]
            o['last'], o['err'], o['lost'] = i, max(o['err'], e), o['lost'] + (e > LOST) / self.rate
            if g >= KNOCK:
                o['hit'] = i if o['hit'] is None else o['hit']
            o['knock'] = max(o['knock'], g)
        return [o for o in out if o['hit'] is not None or o['lost'] >= LOST_S]

    def flew_on(self, i):
        """Did it fly for a whole second somewhere after frame i?"""
        good, block = 0, self.n(0.1)
        for k in range(i + 1, self.z - block + 1, block):
            j = k + block - 1
            ok = self.whole(k, j) and not any(p <= j and q >= k for p, q, _ in self.dead) and (not self.err or max(self.err[k:j + 1]) < 150) and (not self.power or self.mean(self.power, k, j) > 0.5 * self.cruise > 0) and not (self.up and self.up[j] < -0.17)
            good = good + 1 if ok else 0
            if good >= 10:
                return True
        return False

    def departure(self, i):
        """Goes back from a bad frame to where the quad began to leave its setpoint."""
        first = k = i
        while self.err and k > self.back(i, 1.5) and self.t[first] - self.t[k] < 0.04:
            k -= 1
            if self.err[k] > 100:
                first = k
        return first

    def motor_signs(self):
        """[(first, last, motor, kind, text)]"""
        out, early = [], self.t[self.a] + 0.5
        for m in range(self.motors):
            who = self.name(m)
            if self.hz:
                h = self.x.raw[f'eRPM[{m}]']

                def slow(k):
                    if k not in self.grid:
                        return False
                    c, v = self.grid[k]
                    b = self.least(c[m]) if c[m] > 0.2 else None
                    others = [j for j in range(self.motors) if j != m]
                    return b is not None and v[m] < SLOW * b or len(others) > 2 and c[m] > 0.1 and c[m] >= median(c[j] for j in others) and v[m] < 0.4 * median(v[j] for j in others)

                def fast(k):
                    before = self.grid.get(k - 10 * self.step)
                    if k not in self.grid or not before:
                        return False
                    c, v = self.grid[k]
                    b = self.belongs(c[m]) if c[m] > 0.2 else None
                    return b is not None and v[m] > FAST * b and c[m] >= 0.95 * before[0][m]
                for i, j in self.runs(slow, SLOW_S, self.step):
                    if self.t[i] >= early or self.t[j] - self.t[i] >= 0.15:
                        lowest = min(range(i, j + 1), key=lambda k: self.hz[m][k])
                        out.append((i, j, m, 'slow', f'{who} turned far too slowly for its command for {self.ms(i, j)}: down to {self.hz[m][lowest]:.0f} turns a second at {self.cmd[m][lowest]:.0%} command'))
                for i, j in self.runs(fast, FAST_S, self.step):
                    out.append((i, j, m, 'fast', f'{who} turned much faster than its command explains for {self.ms(i, j)}, as without a load'))
                for i, j in self.runs(lambda k: k > self.a and h[k] == h[k - 1], STALE_S):
                    part = self.cmd[m][i:j + 1]
                    if max(part) - min(part) > 0.15 and self.hz[m][i] > 20:         # below that it simply stands
                        out = [s for s in out if not (s[2] == m and s[3] == 'slow' and s[0] <= j and s[1] >= i)]
                        out.append((i, j, m, 'stale', f'the logged speed of {who} stood still for {self.ms(i, j)} while its command moved by {max(part) - min(part):.0%}: its ESC sent nothing new, so its real speed is unknown'))
            top = 0.95 * (self.x.num1('motor_output_limit', 100) or 100) / 100
            for i, j in self.runs(lambda k: self.cmd[m][k] >= top, 0.06):
                if median(self.mean(self.cmd[o], i, j) for o in range(self.motors) if o != m) < 0.7 * top:
                    out.append((i, j, m, 'full', f'{who} was at full command for {self.ms(i, j)}, the others were not'))
        return sorted(out)

    def name(self, m):
        return f'motor {m + 1}' + (f' ({CORNER[m]})' if self.quad else '')

    def ms(self, i, j):
        s = self.t[j] - self.t[i]
        return f'{s:.1f} s' if s >= 1 else f'{s * 1000:.0f} ms'

    def powerless(self):
        """[(first, last frame, text)] where no motor drives the quad although they are told to: all stand still, or (without speeds) it falls freely."""
        if not self.motors or not self.grid or not self.cruise:
            return []
        asked = lambda k: sum(self.grid[k][0]) / self.motors if k in self.grid else 0
        if self.hz:
            usual = median([max(h) for c, h in self.grid.values() if sum(c) / self.motors > 0.15] or [0])
            got = self.runs(lambda k: asked(k) > 0.15 and max(self.grid[k][1]) < 0.3 * usual, 0.1, self.step)
            return [(i, j, f'all motors stood nearly still for {self.ms(i, j)} at {self.mean([sum(c) / self.motors for c in zip(*self.cmd)], i, j):.0%} command') for i, j in got if self.t[i] > self.t[self.a] + 0.5]
        if not self.acc:
            return []
        usual, w = median([asked(k) for k in self.grid if asked(k) > 0.15] or [1]), self.n(0.05)
        light = lambda k: sum(self.mean(a, k - w, k) ** 2 for a in self.acc) ** 0.5 < 0.2
        got = []
        for i, j in self.runs(lambda k: asked(k) > 0.7 * usual and k - w >= self.a and light(k), 0.4, self.step):
            while j + self.step < self.z and self.whole(j, j + self.step) and light(j + self.step):      # it still falls when the pilot gives up the throttle
                j += self.step
            if not got or i > got[-1][1]:
                got.append((i, j))
        return [(i, j, f'the quad fell freely for {self.ms(i, j)} (the accelerometer shows nearly nothing) although the motors had their usual command') for i, j in got]

    def frozen(self):
        """Pieces with exactly the same three gyro values while the motors turn."""
        if not self.same:
            return []
        a, b, c = self.same
        got = self.runs(lambda k: k > self.a and a[k] == a[k - 1] and b[k] == b[k - 1] and c[k] == c[k - 1], FROZEN_S)
        return [(i, j) for i, j in got if self.power and self.mean(self.power, i, j) > 0.1]

    def shaking(self, i, j):
        """(deg/s rms, axis, Hz) of what is faster than about 25 Hz in the filtered gyro from frame i to j; None in a gap."""
        half = self.n(0.0125)
        lo, hi = max(self.a, i - half), min(self.z - 1, j + half)
        if not self.gyro or j - i < 8 or not self.whole(lo, hi):
            return None
        best = (0, 0, 0)
        for k, g in enumerate(self.gyro):
            s = list(accumulate(g[lo:hi + 1], initial=0))
            h = [g[n] - (s[min(n + half, hi) - lo + 1] - s[max(n - half, lo) - lo]) / (min(n + half, hi) - max(n - half, lo) + 1) for n in range(i, j + 1)]
            r = (sum(v * v for v in h) / len(h)) ** 0.5
            if r > best[0]:
                best = (r, k, sum(u * v < 0 for u, v in zip(h, h[1:])) / 2 / (self.t[j] - self.t[i]))
        return best

    def radio(self):
        """[(from, to seconds, rx, valid)] of the pieces without a good receiver, and [(seconds, phase)]"""
        out, phases, t0, t1 = [], [], self.t[self.a], self.t[self.z - 1]
        state = None
        for s, f in self.x.slow:
            if s > t1:
                break
            now = (f.get('rxSignalReceived', 1), f.get('rxFlightChannelsValid', 1))
            if state and state[1:] != now:
                out.append((state[0], s, *state[1:]))
                state = None
            if 0 in now and not state:
                state = (s, *now)
            p = f.get('failsafePhase', 0)
            if (phases[-1][1] if phases else 0) != p:
                phases.append((s, p))
        if state:
            out.append((state[0], t1, *state[1:]))
        return [r for r in out if r[1] >= t0], [p for p in phases if p[0] >= t0]

    def flags(self, seconds):
        """The switch flags at that moment."""
        now = 0
        for s, f in self.x.slow:
            if s > seconds and now:
                break
            now = f.get('flightModeFlags', 0)
        got = [v[0] for s, kind, v in self.x.events if kind == 'mode' and s <= seconds]
        return got[-1] if got else now


def tail(x, size):
    """What stands behind a log without end mark: 'full' (data up to the last byte of a file as big as a memory chip), 'edge' (data up to the last byte of any other file: a flash that is written in whole pages can end like that after a power loss), 'room' (empty flash follows), None (cannot tell)."""
    blank = len(x.data) - len(x.data.rstrip(b'\xff'))
    chip = size >= 1 << 20 and not size & size - 1
    return 'room' if blank >= 16 else ('full' if chip else 'edge') if len(x.data) == size and blank < 2 else None


class Case:
    """Everything found, and the weighing."""

    def __init__(self, f, size, at):
        self.f, x = f, f.x
        self.t0, self.t1 = f.t[f.a], f.t[f.z - 1]
        self.lines, self.causes, self.notes, self.cannot, self.clear = [], [], [], [], []
        self.cut = x.end == 'no end' and f.z == len(f.t) and f.disarm is None
        self.tail = tail(x, size) if self.cut else None
        self.size = size
        self.eps, self.motor, self.freeze = f.episodes(), f.motor_signs() if f.motors else [], f.frozen()
        self.lost, self.phases = f.radio()
        self.flipping = any(kind == 'mode' and switch(x, v[0], 'CRASHFLIP') for s, kind, v in x.events if s <= self.t0 + 0.05) or bool(switch(x, f.flags(self.t0 + 0.05), 'CRASHFLIP')) or f.disarm == 10
        self.ep = self.moment = None
        self.kind = 'none'
        self.first_lift()
        if self.flipping:
            self.kind = 'flip'
        elif at is not None:
            i = f.at(at)
            near = [e for e in self.eps if f.t[e['first']] - 1.5 <= at <= f.t[e['last']] + 1.5]
            self.ep = min(near, key=lambda e: abs(f.t[e['first']] - at)) if near else None
            self.kind, self.moment = 'asked', f.departure(self.ep['first']) if self.ep else i
        else:
            self.ending()
        self.survived = [e for e in self.eps if e is not self.ep and f.flew_on(e['last'])] if self.kind != 'flip' else []

    def first_lift(self):
        f = self.f
        self.lift = next((k for k in range(f.a, f.z) if f.power[k] > 0.1), None) if f.power else None

    def ending(self):
        f = self.f
        ep = next((e for e in self.eps if not f.flew_on(e['last'])), None)
        self.touchdown = None
        if ep:
            i = ep['first']
            before = f.mean(f.power, f.back(i, 0.15), f.back(i, 0.02)) if f.power else None
            cut = before is not None and before < max(0.05, 0.35 * f.cruise)
            level = f.mean(f.up, f.back(f.z - 1, 0.02), f.z - 1) if f.up else None
            turned = max(max(abs(v) for v in g[i:f.z]) for g in f.gyro) if f.gyro else 0
            if cut and ep['lost'] < LOST_S and turned < 1000 and not (level is not None and level < 0.7):
                self.touchdown = ep
            elif ep['lost'] >= LOST_S or level is not None and level < 0.7 or turned >= 1000 or not cut and ep['knock'] >= 2 * KNOCK:
                self.ep, self.kind, self.moment = ep, 'crash', f.departure(i)
        # a fault that began before the loss of control, or that needs none to end a flight
        end = self.moment if self.moment is not None else f.z - 1
        early = [i for i, j in self.freeze if self.kind == 'crash' and f.t[end] - 5 <= f.t[i] <= f.t[end] and f.t[j] >= f.t[end] - 0.3 or f.t[j] > self.t1 - 0.3 and self.kind == 'none']
        early += [i for i, j, _, k, _ in self.motor if k in ('slow', 'fast', 'stale') and f.t[end] - 1 <= f.t[i] <= f.t[end] and self.kind == 'crash']
        early += [i for i, j, _ in f.dead if not f.flew_on(j) and f.t[end] - 5 <= f.t[i] <= f.t[end]]
        early += [f.at(s) for s, e, _, _ in self.lost if e >= f.t[end] - 0.3 and s <= f.t[end]]
        odd = f.disarm not in (None, 3, 4, 10) or self.cut
        if self.kind == 'none' and (odd or early):
            self.kind = 'end'
            self.moment = end
        if early and self.kind != 'none':
            self.moment = min(self.moment, *early)

    # ---- the causes
    def cause(self, name, score, yes=(), no=(), unknown=()):
        if score > 0:
            self.causes.append((score, name, [*yes], [*no], [*unknown]))
        else:
            self.clear.append((name, [*no]))

    def when(self, i, hit):
        """How a sign stands in time to the first abnormal moment and the first knock."""
        f = self.f
        return 'after' if hit is not None and i > hit + f.n(0.02) else 'before' if f.t[i] <= f.t[self.off] + 0.03 else 'during'

    def weigh(self):
        f, x, ep = self.f, self.f.x, self.ep
        m = self.moment
        self.off = off = f.departure(ep['first']) if ep else m          # where the quad left its setpoint
        hit = ep['hit'] if ep else None
        end_s, off_s = self.t1, f.t[off]
        near = lambda i, j=None: f.t[j if j is not None else i] >= off_s - 5 and f.t[i] <= max(off_s, f.t[ep['last']] if ep else off_s) + 0.5
        calm = f.err and off > f.a + f.n(0.1)
        asked = max((abs(w[k]) for w in f.want for k in range(f.back(off, 0.5), off + 1)), default=0) if f.want else None
        errs = sorted(f.err[f.back(off, 0.5):max(f.a + 1, off - f.n(0.02))]) if calm else []
        under = errs[int(len(errs) * 0.9)] < max(80, 0.35 * asked) if errs else None
        ending = self.kind != 'asked' or end_s - off_s < 2      # does the end of the log belong to this moment?
        technical = 0
        reason = bbl.DISARM.get(f.disarm, f.disarm)

        # radio and failsafe
        gone = [r for r in self.lost if r[1] >= off_s - 5 and r[0] <= min(end_s, off_s + 5)]
        link, sw = [r for r in gone if r[2] == 0], [r for r in gone if r[2] == 1]
        good = 'the receiver flags were good to the end; they are logged at every change' if x.slow and not self.lost else 'the receiver flags were good around that moment' if x.slow and not gone else None
        yes, no, score = [], [], 0
        for s, e, *_ in link[:3]:
            late, over = s > off_s + 0.05, e < off_s - 0.3
            yes.append(f'no receiver signal from {s:.2f} s' + (' to the end' if e >= end_s - 0.01 else f' to {e:.2f} s') + (', but only after it had gone wrong: it can be a result of the crash' if late else ''))
            if over:
                no.append(f'the signal was back {off_s - e:.1f} s before that moment')
            score = max(score, 1 if late or over else 4)
        if f.disarm == 1 and link and ending:
            yes.append('it was disarmed by failsafe')
        for s, p in self.phases:
            if p and off_s - 5 <= s <= off_s + 5:
                yes.append(f'failsafe phase "{bbl.FAILSAFE.get(p, p)}" from {s:.2f} s')
        if good:
            no.append(good)
        elif link and all(r[0] > off_s + 0.05 for r in link):
            no.append('the signal was still good at the first abnormal moment')
        lq = x.raw.get('rssi') if x.has('rssi') else None
        self.cause('radio link lost', score if link else 0, yes, no, ['why the link was lost: link quality is not in a log' + (f'. RSSI at that moment: {lq[off] / 10.23:.0f} %' if lq else '')])
        technical = max(technical, score)
        yes, no, score = [], [good] if good else [], 0
        turned = [s for s, kind, v in x.events if kind == 'mode' and off_s - 5 <= s <= min(end_s, off_s + 5) and switch(x, v[0], 'FAILSAFE') and not switch(x, v[1], 'FAILSAFE')]
        on = switch(x, f.flags(off_s + 0.05), 'FAILSAFE')
        for s, e, *_ in sw[:3]:
            yes.append(f'signal present, but the flight channels were not valid from {s:.2f} s: that is what a failsafe switch does')
            score = max(score, 1 if s > off_s + 0.05 or e < off_s - 0.3 else 3)
        if on or turned:
            yes.append('the failsafe switch was on' + ('' if on else f' from {turned[0]:.2f} s'))
            score = max(score, 4 if on else 1)
        if f.disarm == 1 and not link and ending:
            yes.append('disarmed by failsafe although the receiver had signal. Betaflight writes the same reason for a failsafe switch and for a GPS rescue that gave up')
            score = max(score, 1 if ep else 3)
        if score == 1:
            no.append('not at the moment when it went wrong: it can be a reaction to the crash')
        self.cause('failsafe switch, or GPS rescue that gave up', score, yes, no, ['whether one bad channel did the same: ask which switch is set to FAILSAFE'])
        technical = max(technical, score)

        # the end of the log, battery
        volts = None
        if f.volt:
            a, z = f.back(m, 1), m
            step = f.n(0.1)
            blocks = [median(f.volt[k:k + step]) for k in range(a, max(a + 1, z - step + 2), step)]
            most = x.ints('vbatcellvoltage')
            cells = int(x.num1('vbatref', 0) / (most[2] if most and len(most) > 2 and most[2] else 430)) + 1
            volts = min(blocks) / cells
            said = f'{min(blocks):.2f} V, about {volts:.2f} V a cell if it has {cells} (cells are estimated)'
        if self.cut and ending and ep:
            self.cause('power lost, or the flight controller stopped', 1, ['the log stops without a disarm and without an end mark'], [f'it stops {end_s - off_s:.2f} s after the quad went out of control, so this is more likely a result'], ['why it stops: ' + ('a full flash, as data runs to the very last byte of the file' if self.tail == 'full' else 'a battery that came off, a full flash or a stopped controller')])
        elif self.cut and ending:
            yes, no = ['the log stops without a disarm and without an end mark'], []
            if self.tail == 'room':
                yes.append('empty memory follows, so it did not stop because the flash was full')
            if self.tail == 'full':
                no.append('data runs to the very last byte of the file, and the file is as big as a memory chip: that is a full flash')
            if volts:
                (yes if volts < 3 else no).append(f'lowest voltage in the second before that moment: {said}')
            self.cause('power lost, or the flight controller stopped', {'room': 4, 'full': 1}.get(self.tail, 2), yes, no,
                       ['a controller that hangs looks the same. On an SD card old data can follow a cut log', 'the last moments before a power loss are never written'])
            self.cause('no fault at all: the flash was full and logging stopped', {'full': 4, 'edge': 2, 'room': 0}.get(self.tail, 1), ['the log stops without an end mark'] + (['data runs to the very last byte of the file'] if self.tail in ('full', 'edge') else []),
                       ['empty memory follows this log'] if self.tail == 'room' else [f'the file is no whole memory chip ({self.size / 1048576:.1f} MB), and some flash chips end like this after a power loss too. It was full if `usedSize` equals the size in `flash_info`, or if all files copied from this memory are together as big as the chip'] if self.tail == 'edge' else [], ['what the quad did afterwards'])
        elif not self.cut and (x.end == 'complete' or f.disarm is not None):
            self.clear.append(('power lost', ['the disarm was written, so the controller had power until then']))
        if volts is None:
            self.cannot.append('battery: voltage is not logged')
        elif ep or not (self.cut and ending):
            self.cause('battery empty or too weak', 2 if volts < 3 else 0, [f'lowest voltage before that moment: {said}'], [f'{volts:.2f} V a cell or more (estimated cells)'], ['the voltage of each cell'])

        # motors
        shown, best, silent = [], 0, None
        for i, j, k, kind, text in self.motor:
            if not near(i, j):
                continue
            w = self.when(i, hit)
            if kind == 'full' and f.hz and not any(s[2] == k and s[3] != 'full' and near(s[0], s[1]) for s in self.motor):
                continue                        # its speed followed: a correction, no fault
            shown.append((w, i, k, kind, text, j))
        yes, no = [], []
        for w, i, k, kind, text, _ in [s for s in shown if s[0] != 'after'][-4:]:
            yes.append(f'{f.t[i]:.2f} s: {text}' + (', at the same time as the quad went out of control: which came first cannot be told' if w == 'during' else ''))
            best = max(best, {'full': 2}.get(kind, 4) - (w == 'during'))
            silent = k
        ended = max((f.t[s[5]] for s in shown if s[0] != 'after'), default=off_s)
        if ended < off_s - 1:                   # a cause does not wait
            best = 1
            no.append(f'that was over {off_s - ended:.1f} s before, and the quad flew on')
        down = self.corner()
        if yes and down is not None:
            (yes if down == silent else no).append(f'the {CORNER[down]} corner dropped first (standard motor order)')
        after = [s for s in shown if s[0] == 'after']
        if after and not yes:
            no.append(f'{f.name(after[0][2])} was wrong only after the first knock: a result, not the cause')
        elif f.hz and not yes:
            no.append('the speed of every motor followed its command until then' if f.table else 'too little flight to learn which speed belongs to a command; no motor was far slower than the others')
        dead = [d for d in f.dead if near(d[0], d[1]) and f.t[d[0]] <= off_s + 0.03]
        if dead and best:
            best = 1
            no.append('all motors stopped together, so it is rather something that they share')
        kinds = {s[3] for s in shown if s[0] != 'after'}
        name = 'a motor stopped or was blocked (desync, wire, ESC, jammed or broken propeller)' if 'slow' in kinds or not kinds else 'a propeller came off or broke' if kinds == {'fast'} \
            else 'an ESC went silent, so its motor may have stopped' if 'stale' in kinds else 'one motor gave no thrust (stopped motor, lost propeller, damage)'
        if f.hz or yes:
            self.cause(name, best, yes, no, ['which of these it was: look at the motor, its wires and its propeller. A branch in the propeller looks the same'] + ([] if f.hz else ['the speed of the motors is not logged (needs bidirectional DShot)']))
        else:
            self.cannot.append('a stopped motor: motor speed is not logged (needs bidirectional DShot)' + ('. No motor stood at full command alone' if f.motors else ', nor the motor commands'))
        if dead:
            i, j, text = dead[-1]
            self.cause('all motors stopped together (power for the ESCs, the ESC board, or the motor signal)', 4, [f'{f.t[i]:.2f} s: {text}'], (), ['which of these: look at the plug between controller and ESC, the battery wires and the ESC'])
            best = 4
        technical = max(technical, best)

        # gyro
        if self.freeze and any(near(i, j) for i, j in self.freeze):
            i, j = [(i, j) for i, j in self.freeze if near(i, j)][-1]
            late, over = ep and f.t[i] > off_s + 0.05, f.t[j] < off_s - 0.3
            self.cause('the gyro stopped sending', 1 if late else 2 if over else 4, [f'{f.t[i]:.2f} s: the gyro repeated exactly the same three values for {f.ms(i, j)} while the motors ran'], ['it began only when the quad was already out of control'] if late else [f'it sent again {off_s - f.t[j]:.1f} s before that moment'] if over else [],
                       ['whether it is firmware, chip or solder. Betaflight has open reports about 2026.6.2 on some F722 boards'])
            technical = max(technical, 1 if late else 2 if over else 4)
        elif f.same:
            self.cause('the gyro stopped sending', 0, (), ['its values kept changing'])
        else:
            self.cannot.append('a frozen gyro: the gyro is not logged')

        # shaking
        v = []
        clean = off - f.n(0.025)                # the running mean must not reach into the crash
        for k in range(5, 0, -1):
            i, j = clean - f.n(0.1 * k), clean - f.n(0.1 * (k - 1)) - 1
            if i >= f.back(off, 0.6):
                v.append(f.shaking(i, j))
        v = [s for s in v if s]
        if len(v) >= 3:
            normal = [s[0] for k in range(f.a, max(f.a + 1, off - f.n(1)), f.n(0.5)) if (s := f.shaking(k, k + f.n(0.1)))]
            normal = median(normal) if len(normal) > 3 else None
            low, last = min(s[0] for s in v[-3:]), v[-1]
            strong = low >= SHAKE or last[0] >= 2 * SHAKE and last[0] > 2 * v[0][0]
            grew = normal is None or last[0] > 2 * normal
            text = f'{NAMES[last[1]]} shook with {last[0]:.0f} deg/s rms at about {last[2]:.0f} Hz just before' + (f'; usual in this flight: {normal:.0f}' if normal is not None else '')
            self.cause('oscillation (tune, filters, or a loose or broken part)', (4 if grew else 2) if strong else 0, [text] + ([] if grew else ['it shook like that during the whole flight, which does not explain why it failed at this moment']),
                       [] if strong else [f'fast shaking before that moment was only {last[0]:.0f} deg/s rms'], ['what shakes: use the skill for vibration on the log of an earlier flight, not on a crash'])
            technical = max(technical, 4 if strong and grew else 0)
        else:
            self.cannot.append('oscillation: ' + ('too little flight before that moment' if f.gyro else 'the gyro is not logged'))

        # take-off
        seen = self.lift is not None and self.lift > f.a        # a log can also begin in the air
        flew = off_s - f.t[self.lift] if seen else None
        against = self.fights(off, hit)
        if ep and seen and flew < 1.5 or f.disarm == 6 and ending:
            yes = [f'it went wrong {max(0, flew):.1f} s after the throttle was first raised'] if ep and seen else []
            if f.disarm == 6 and ending:
                yes.insert(0, 'the runaway takeoff protection disarmed it: strong correction for 75 ms and the quad still turned')
            if against:
                yes.append(f'it kept turning in {against[0]} for {against[1] * 1000:.0f} ms although the motors pushed the other way')
            self.cause('take-off with a wrong propeller, motor order, motor direction or board alignment, or a leg that was caught', (4 if f.disarm == 6 and ending else 2) + bool(against), yes,
                       [f'{f.name(silent)} did not run normally, which explains the same picture'] if silent is not None and best >= 3 else [], ['whether it flew after the last repair or change of settings: if it did, these are unlikely'])
        elif ep and seen:
            self.clear.append(('wrong propeller, motor order or board alignment', [f'it had flown for {flew:.0f} s']))
        elif ep:
            self.cannot.append('a fault at take-off: ' + ('no take-off is in this log' if f.power else 'neither throttle nor motors are logged'))

        # pilot
        yes, no, score = [], [], 0
        cut = self.throttle_cut(off)
        if cut and any(s <= cut <= e for s, e, *_ in self.lost):
            no.append(f'the throttle went to zero at {cut:.2f} s because the receiver gave no valid channels: a fallback value, not the stick')
        elif cut and ep:
            yes.append(f'the throttle went to zero at {cut:.2f} s, {off_s - cut:.2f} s before: without throttle it falls')
            score = 4 if under and technical < 3 else 3
        if f.disarm in (3, 4) and not ep and ending:
            yes.append(f'the pilot disarmed ({reason})')
            score = max(score, 2)
        elif f.disarm in (3, 4) and ep and end_s - off_s < 5:
            no.append(f'the disarm by {"sticks" if f.disarm == 3 else "switch"} came {end_s - off_s:.2f} s after the first abnormal moment: a reaction')
        if asked and asked > 200 and under and ep:
            yes.append(f'the sticks asked for up to {asked:.0f} deg/s just before, and the quad followed')
            score = max(score, 2)
        elif asked is not None and ep:
            no.append(f'the sticks asked for {asked:.0f} deg/s at most just before')
        if ep and switch(x, f.flags(off_s), 'CHIRP'):
            yes.append('the CHIRP switch was on: the firmware shakes the quad on purpose, and at the slow start of a sweep it wanders')
            score = max(score, 2)
        self.cause('pilot input', score, yes, no, ['what the pilot saw and wanted: ask'])
        if not f.want:
            self.cannot.append('whether the quad followed the sticks: setpoint is not logged')

        # contact
        if ep:
            yes, no, score = [], [], 1
            if under:
                yes.append('until then the quad did what it was told')
                score += 1
            elif under is False:
                no.append('it was already not following its setpoint before')
            if hit is not None and f.t[hit] - off_s < 0.1:
                yes.append(f'a hard knock at the same moment: the accelerometer jumped by {ep["knock"]:.0f} g')
                score += 2
            elif hit is not None:
                no.append(f'the first hard knock came {f.t[hit] - off_s:.2f} s later. A soft touch (branch, curtain, another quad) needs no hard knock')
            elif f.acc:
                no.append('no hard knock was measured')
            if technical >= 3:
                no.append('an earlier technical sign explains it better')
                score = 1
            elif f.hz and technical < 2 and not best:
                low = f.mean(f.power, f.back(off, 0.5), off)
                if low < 0.7 * f.cruise:
                    yes.append(f'it was probably coming down: throttle {low:.0%} in the last half second, usual {f.cruise:.0%}')
                yes.append('no technical sign came right before it')
            self.cause('it hit or touched something (ground, branch, other quad)', score, yes, no, ['what it touched: the video or the pilot must tell'])

        # the firmware disarmed
        if f.disarm in (0, 2, 5, 7, 8, 9, 11, 255) and ending:
            text = {5: 'crash protection (crash_recovery, or GPS rescue) reacts to a sudden jolt with the motors at their limit. That is usually a hit that has already happened, but a failed motor can do it too', 9: 'meant for the ground: a jolt with centred sticks and the throttle at zero. With altitude hold (and from 2026.6 GPS rescue) the sticks and the throttle do not count, so a jolt in the air can do it. Betaflight has an open report of it in the air. `landing_disarm_threshold = 0` switches it off',
                    2: 'motor stop is on and the throttle was at zero for too long', 0: 'something forbade arming, for example a connected configurator', 8: 'a command over MAVLink', 7: 'GPS rescue felt a jolt and took it for the ground'}.get(f.disarm, 'the firmware itself')
            now = f.mean(f.power, f.back(f.z - 1, 0.1), f.z - 1) if f.power else 0
            up = [f'just before, the throttle was at {now:.0%} ({f.cruise:.0%} is usual in this flight), so it was probably in the air'] if now > 0.6 * f.cruise > 0 else []
            self.cause(f'the firmware disarmed by itself ({reason})', 1 if ep else 3, [text, *up], (), ['whether the quad was still in the air: ask' if not ep else 'why'])
        self.causes.sort(key=lambda c: -c[0])

    def corner(self):
        """The corner that dropped first, or None if it is not clear."""
        f, ep = self.f, self.ep
        if not (ep and f.err and f.quad):
            return None
        i, j = self.off, min(ep['first'] + f.n(0.01), f.z - 1)
        r, p = (f.mean(f.gyro[k], i, j) - f.mean(f.want[k], i, j) for k in (0, 1))
        s = sorted(((-(r * ROLL[m] + p * PITCH[m]), m) for m in range(4)), reverse=True)
        return s[0][1] if min(abs(r), abs(p)) > 0.3 * max(abs(r), abs(p)) and s[0][0] > 80 else None

    def fights(self, off, hit):
        """(axis, seconds) if the quad kept turning against its own correction."""
        f, x, best = self.f, self.f.x, None
        for a, name in enumerate(NAMES):
            terms = [x.raw[f'axis{t}[{a}]'] for t in 'PIDF' if x.has(f'axis{t}[{a}]')]
            if not f.gyro or not x.has(f'axisP[{a}]', f'axisI[{a}]'):
                continue
            k, n = off, 0
            while k < f.z and (hit is None or k < hit) and f.t[k] < f.t[off] + 0.5:
                s, g = sum(t[k] for t in terms), f.gyro[a][k]
                n += abs(s) > 300 and s * g < 0 and abs(g) > 50
                k += 1
            if n / f.rate >= 0.07 and (not best or n / f.rate > best[1]):
                best = (name, n / f.rate)
        return best

    def throttle_cut(self, i):
        """When the throttle was taken away, if that was in the two seconds before frame i."""
        f = self.f
        if not f.thr or f.thr[i] > max(0.05, 0.2 * f.cruise):
            return None
        k = i
        while k > f.back(i, 2) and f.thr[k] <= max(0.05, 0.2 * f.cruise):
            k -= 1
        return f.t[k] if k > f.back(i, 2) else None

    # ---- printing
    def timeline(self, seconds):
        f, x = self.f, self.f.x
        mid = f.t[self.moment] if self.moment is not None else self.t1
        a = max(self.t0, min(mid - seconds / 2, self.t1 - seconds))
        i, z = f.at(a), f.at(min(self.t1, a + seconds))
        rc = [x.raw[f'rcCommand[{k}]'] if x.has(f'rcCommand[{k}]') else None for k in range(3)]
        hr, scale = 10 if x.num1('blackbox_high_resolution', 0) else 1, x.num1('rc_command_scale')
        full = hr * (scale or 500) / 100
        marks = [(f.t[self.moment], '<== first abnormal moment')] if self.moment is not None and self.kind != 'asked' and self.moment < f.z - 1 else []
        if self.ep and self.ep['hit'] is not None:
            marks.append((f.t[self.ep['hit']], 'first hard knock'))
        marks += [(f.t[p[0]], p[4]) for p in self.motor if i <= p[0] <= z][:40] + [(f.t[p], f'the gyro repeats the same values for {f.ms(p, q)}') for p, q in self.freeze]
        marks += [(s, f'receiver: signal {"yes" if r else "NO"}, flight channels {"valid" if v else "NOT valid"}') for s, _, r, v in self.lost] + [(e, 'receiver good again') for s, e, r, v in self.lost if e < self.t1]
        marks += [(s, f'failsafe phase: {bbl.FAILSAFE.get(p, p)}') for s, p in self.phases]
        for s, kind, v in x.events:
            if kind == 'mode':
                on, off = set(modes(x, v[0])) - set(modes(x, v[1])), set(modes(x, v[1])) - set(modes(x, v[0]))
                marks += [(s, 'switch ' + ', '.join([f'{n} on' for n in sorted(on)] + [f'{n} off' for n in sorted(off)]))] if on or off else []
            elif kind == 'disarm':
                marks.append((s, f'DISARM: {bbl.DISARM.get(v, v)}'))
            elif kind in ('adjustment', 'resume'):
                marks.append((s, {'adjustment': 'a setting was changed in flight', 'resume': 'logging goes on after a pause'}[kind]))
        marks += [(f.t[k], f'GAP: {f.t[k] - f.t[k - 1]:.2f} s of the log are missing here') for k in f.starts[1:]]
        marks = sorted(m for m in set(marks) if f.t[i] <= m[0] <= f.t[z] + 0.01)
        cols = [('sticks % r/p/y', rc[0] and rc[1] and rc[2], lambda p, q: ' '.join(f'{f.mean(c, p, q) / full:4.0f}' for c in rc)), ('thr %', f.thr, lambda p, q: f'{f.mean(f.thr, p, q) * 100:5.0f}')]
        far = lambda v, p, q: max(v[p:q + 1], key=abs)
        cols += [('setpoint deg/s', f.want, lambda p, q: ' '.join(f'{far(v, p, q):5.0f}' for v in f.want)), ('gyro deg/s r/p/y', f.gyro, lambda p, q: ' '.join(f'{far(v, p, q):5.0f}' for v in f.gyro)),
                 ('motors % 1..', f.motors, lambda p, q: ' '.join(f'{f.mean(v, p, q) * 100:3.0f}' for v in f.cmd)), ('turns/s 1..', f.hz, lambda p, q: ' '.join(f'{f.mean(v, p, q):3.0f}' for v in f.hz)),
                 ('volt', f.volt, lambda p, q: f'{f.mean(f.volt, p, q):5.2f}'), ('amp', f.amp, lambda p, q: f'{f.mean(f.amp, p, q):5.1f}'),
                 ('g max', f.acc, lambda p, q: f'{max(sum(c * c for c in v) for v in zip(*(a[p:q + 1] for a in f.acc))) ** 0.5:5.1f}'),
                 ('tilt', f.up, lambda p, q: f'{degrees(acos(max(-1, min(1, f.up[q])))):4.0f}')]
        cols = [(h, c) for h, there, c in cols if there]
        rows, p = [], i
        while p <= z:
            q = min(z, max(p, f.at(f.t[p] + seconds / 30 - 0.5 / f.rate)))
            while not f.whole(p, q):
                q -= 1
            rows.append((f.t[p], f.t[q], [c(p, q) for _, c in cols]))
            p = q + 1
        wide = [max(len(h), *(len(r[2][k]) for r in rows)) for k, (h, _) in enumerate(cols)]
        print(f'\nTIMELINE, {f.t[i]:.2f} to {f.t[z]:.2f} s of the log. Gyro, setpoint and g: the largest value of each row; the rest: the mean')
        print('   time | ' + ' | '.join(h.rjust(w) for (h, _), w in zip(cols, wide)))
        for s, e, c in rows:
            print(f'{s:7.2f} | ' + ' | '.join(v.rjust(w) for v, w in zip(c, wide)))
            while marks and marks[0][0] <= e + 0.5 / f.rate or marks and s == rows[-1][0]:
                print(f'        > {marks[0][0]:.2f} s: {marks.pop(0)[1]}')

    def how(self):
        f = self.f
        if self.cut:
            fly = f.power and f.mean(f.power, f.back(f.z - 1, 0.3), f.z - 1) > 0.5 * f.cruise > 0
            return 'the log stops without a disarm' + (', while the quad was flying' if fly else '')
        if f.disarm is None:
            return 'end mark, but no disarm event'
        return f'disarmed after {self.t1:.2f} s, reason in the log: {bbl.DISARM.get(f.disarm, f.disarm)}'

    def report(self, seconds):
        f, x = self.f, self.f.x
        print(f'log {x.number}: {x.fw}, {x.length:.1f} s, {x.rate:.0f} frames a second: nothing faster than {x.rate / 2:.0f} Hz can be seen')
        for p in x.problems:
            print(f'  ! {p}')
        if f.flights > 1:
            print(f'  ! {f.flights} flights in this log. This is about the one from {self.t0:.1f} to {self.t1:.1f} s; choose another with --at')
        at = f.flags(self.t1)
        print(f'How it ended: {self.how()}' + (f'. Switches on: {", ".join(modes(x, at))}' if modes(x, at) else ''))
        if switch(x, 0, 'FAILSAFE') is None:
            print('  ! the switch numbers of this Betaflight version are not known here: a failsafe switch, GPS rescue or crash flip cannot be recognised')
        missing = [w for w, there in (('gyro', f.gyro), ('setpoint', f.want), ('accelerometer', f.acc), ('motor speed', f.hz), ('voltage', f.volt), ('receiver state', x.slow)) if not there]
        if missing:
            print(f'Not in this log: {", ".join(missing)}. What needs them cannot be judged')
        # the name of the file is not printed: the Betaflight App puts the craft name into it
        code = 1
        blind = not f.gyro or not f.want
        if self.kind == 'flip':
            print('\nRESULT: this log is a CRASH FLIP (turtle mode), no flight. The motors turn backwards and the quad does not follow the setpoint, so nothing here explains the crash.\nThe crash is in the log before this one: use --log')
            return 1
        if self.kind == 'none':
            tired = self.extra()
            if blind:
                print('\nRESULT: CANNOT TELL whether it crashed: without gyro and setpoint a loss of control does not show')
            else:
                code = 1 if self.survived or tired or x.damaged or x.gap > 0 or switch(x, 0, 'FAILSAFE') is None else 0
                print('\nRESULT: no crash found.' + (' The motors never got more than idle: it did not fly in this log.' if not f.fly_s else ''))
            if self.touchdown:
                e = self.touchdown
                print(f'  The end is a touch-down: throttle down first, then a knock at {f.t[e["first"]]:.2f} s' + (f' of {e["knock"]:.0f} g' if e['knock'] else '') + ', and it did not tip over')
            now = f.mean(f.power, f.back(f.z - 1, 0.1), f.z - 1) if f.power else 0
            if f.disarm in (3, 4) and f.cruise and now > 0.6 * f.cruise:
                print(f'  It was disarmed by the pilot with the motors still at {now:.0%} ({f.cruise:.0%} is usual in this flight). The log ends there: whether it stood on the ground or fell is not in it')
            for e in sorted(sorted(self.survived, key=lambda e: -e['err'] - 50 * e['knock'])[:5], key=lambda e: e['first']):
                print(f'  {"Knock" if e["hit"] is not None else "Out of control"} at {f.t[e["first"]]:.2f} s, and it flew on' + (f': {e["err"]:.0f} deg/s off its setpoint' if e['err'] else '') + (f', {e["knock"]:.0f} g' if e['hit'] is not None else '') + f'. More: --at {f.t[e["first"]]:.1f}')
            for t in tired:
                print(f'  ! {t}')
            print('If you know that it crashed, look at the other logs of the file, or give the moment with --at')
            return code
        self.weigh()
        begin = 'THE LOG STOPS IN THE MIDDLE, no crash is in it. It stops' if self.cut and self.moment >= f.z - 2 else 'THE FLIGHT ENDED ABNORMALLY, without a crash in the log. It begins'
        where = f'{f.t[self.moment]:.2f} s ({self.t1 - f.t[self.moment]:.2f} s before the end)'
        head = {'crash': 'CRASH OR LOSS OF CONTROL. First abnormal moment', 'end': begin, 'asked': 'you asked about the moment'}[self.kind]
        print(f'\nRESULT: {head} at {where}')
        if self.ep:
            e = self.ep
            print(f'  {f.t[self.off]:.2f} s: the quad leaves its setpoint; in the worst moment {e["err"]:.0f} deg/s off' if e['err'] > 100 else f'  {f.t[e["first"]]:.2f} s: a knock')
            if e['hit'] is not None:
                print(f'  {f.t[e["hit"]]:.2f} s: first hard knock, the accelerometer jumps by up to {e["knock"]:.0f} g')
            print(f'  Everything after {f.t[e["hit"] if e["hit"] is not None else e["first"]]:.2f} s is a result, not a cause')
        if f.up and self.kind == 'crash':
            up = f.mean(f.up, f.back(f.z - 1, 0.02), f.z - 1)
            print('  At the end it ' + ('lay on its back' if up < -0.7 else 'was tipped over' if up < 0.7 else 'was upright') + ' (from the attitude estimate, which can be wrong after a hard knock)')
        self.timeline(seconds)
        print('\nCAUSES, best fit first. This is a weighing, not a proof')
        for score, name, yes, no, unknown in self.causes:
            print(f'  {"FITS WELL" if score > 3 else "POSSIBLE " if score > 1 else "WEAK     "}  {name}')
            print(''.join([f'      + {t}\n' for t in yes] + [f'      - {t}\n' for t in no] + [f'      ? not known: {t}\n' for t in unknown]), end='')
        if not self.causes and self.kind == 'asked':
            print('  Nothing abnormal was found around this moment')
        elif len(self.causes) > 1 and self.causes[0][0] - self.causes[1][0] < 1 or not self.causes or self.causes[0][0] < 4:
            print('  No single cause stands out: say so, and check all that are not ruled out')
        print('Nothing in the log points to:')
        print(''.join(f'  {n}' + (f' ({"; ".join(no)})' if no else '') + '\n' for n, no in self.clear), end='')
        for c in self.cannot:
            print(f'Cannot be judged: {c}')
        print('In no log: solder joints, connectors, temperature of the motors, video, wind, what the pilot saw. Temperature of the ESCs only with debug_mode ESC_SENSOR_TMP')
        return 1

    def extra(self):
        """Signs in a flight without a crash."""
        f, out = self.f, []
        ok = [f.t[e['first']] - 0.05 for e in self.eps]
        for i, j, m, kind, text in self.motor:
            if kind in ('slow', 'stale', 'fast') and not any(0 <= f.t[i] - s < 1 for s in ok):
                out.append(f'{f.t[i]:.2f} s: {text}')
        out = out[:4] + ([f'... and {len(out) - 4} more of this kind'] if len(out) > 4 else [])
        out += [f'{f.t[i]:.2f} s: {text}' for i, j, text in f.dead[:3]]
        out += [f'{f.t[i]:.2f} s: the gyro repeated the same values for {f.ms(i, j)} while the motors ran' for i, j in self.freeze[:3]]
        out += [f'{s:.2f} to {e:.2f} s: ' + ('no receiver signal' if not r else 'flight channels not valid (failsafe switch, or a bad channel)') for s, e, r, v in self.lost[:5]]
        n, run, best = f.n(0.25), [], None
        if f.gyro:
            for k in range(f.a, f.z - n, n):
                s = f.shaking(k, k + n - 1)
                run = run + [(s[0], k, s)] if s and s[0] >= SHAKE else []
                if len(run) >= 3 and (not best or min(r[0] for r in run[-3:]) > best[0]):
                    best = min(run[-3:])
        if best:
            out.append(f'{f.t[best[1]]:.1f} s: strong fast shaking, {NAMES[best[2][1]]} {best[0]:.0f} deg/s rms at about {best[2][2]:.0f} Hz. That is a question for the skill about vibration')
        return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    p.add_argument('file')
    p.add_argument('--log', type=int)
    p.add_argument('--seconds', type=float, default=3)
    p.add_argument('--at', type=float)
    a = p.parse_args()
    if not 1 <= a.seconds <= 30:
        bbl.stop('--seconds: 1 to 30')
    x = bbl.pick(a.file, a.log)
    if len(x.t) < 20 or not x.rate:
        bbl.stop(f'log {x.number} holds only {len(x.t)} frames: nothing to look at')
    if a.at is not None and not 0 <= a.at <= x.length:
        bbl.stop(f'--at: log {x.number} is {x.length:.1f} s long')
    others = [o for o in bbl.logs(a.file) if not isinstance(o, bbl.Log) or o.number != x.number]
    if others and a.log is None:
        print(f'  ! {len(others) + 1} logs in this file, this is the longest one. A crash is often in a short one: see all with `bbl.py list`, choose with --log')
    sys.exit(Case(Flight(x, a.at), Path(a.file).stat().st_size, a.at).report(a.seconds))


if __name__ == '__main__':
    main()
