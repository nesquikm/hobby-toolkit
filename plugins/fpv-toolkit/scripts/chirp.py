#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["numpy>=1.26,<3"]
# ///
"""Reads a Betaflight chirp flight: one axis is shaken from slow to fast, and the log shows how much reserve the PID loop has. It only reads.
  chirp.py sweeps FILE [--log N]     every sweep: axis, mode, band, what disturbed it, up to which frequency it can be trusted
  chirp.py analyse FILE [--log N] [--axis roll|pitch|yaw] [--try p_pitch=45 ...]
                                     stability reserve of the whole loop, how well the sweeps agree, what the App's Autotune would show,
                                     and what other gains would do (calculated, not flown). --try takes p_, i_, d_ with roll, pitch, yaw
  chirp.py follow FILE [--log N]     a normal flight: how well the quad follows the sticks. No gains
Without --log: sweeps and analyse take every chirp log of the file, follow takes the longest log.
Needs numpy: start it with `uv run -q --script chirp.py ...`.
Exit code: 0 nothing to read, 1 something to read (a sweep that is no good, little reserve, not enough data), 2 wrong use, or a file that cannot be read."""
import argparse
import math
import re
import sys

sys.dont_write_bytecode = True      # the plugin folder is read only
try:
    import numpy as np
except ImportError:
    np = None
import bbl  # noqa: E402
from bbl import stop  # noqa: E402

AXES = 'roll', 'pitch', 'yaw'
# Size of the P and I term for one unit of gain. Measured in logs of 2025.12, 2026.6 and 2026.12: P on all axes, I on yaw only, where nothing holds it back. That roll and pitch get 2.5 times less I was read in the source
KP, KI = 0.032, 0.24
LOW = 4.0                           # Hz. Below it the I term is held back by I-term relax, and the pilot steers there
SURE = 0.95                         # coherence with the sweep that a frequency needs
AGREE = 15, 10                      # two sweeps of one axis: percent of |L|, degrees
SAME_PM, SAME_MS = 4, 0.15          # smaller differences are inside the spread of repeated sweeps
OK_PM, OK_MS, LOW_PM, LOW_MS = 42, 1.8, 35, 2.3     # between the two pairs: where three public Acro quads were measured (38 to 47 deg, 1.8 to 2.3)
STEP = 15                           # percent: the largest change of a gain for one flight


def median(v):
    return float(np.median(v)) if len(v) else float('nan')


# ---------------------------------------------------------------- the log as arrays
class Data:
    """A decoded log with numpy columns: col(name) in real units, or None if it was not logged."""

    def __init__(self, x):
        x.decode()
        self.x, self.t, self.rate = x, np.asarray(x.t), x.rate
        raw = {k: np.asarray(v, dtype=float) for k, v in x.raw.items() if k.split('[')[0] in ('axisP', 'axisI', 'axisD', 'axisF', 'setpoint', 'gyroADC', 'rcCommand', 'debug', 'motor')}
        self.raw, x.raw, x.data, x.t = raw, {}, b'', []

    def col(self, name):
        return self.raw[name] * self.x.factor(name) if name in self.raw else None

    def gains(self, axis):
        """P, I, D of the header; D is the resting value from 2025.12 on, the highest one in 4.5."""
        v = self.x.ints(('rollPID', 'pitchPID', 'yawPID')[axis])
        return v if v and len(v) == 3 else None

    def stick(self, axis):
        """-1 to 1."""
        v = self.raw.get(f'rcCommand[{axis}]')
        if v is None:
            return None
        scale = self.x.num1('rc_command_scale')
        return v / (10 if self.x.num1('blackbox_high_resolution', 0) else 1) / (scale or 500)

    def flags(self, a, z):
        """All switch positions between two frames, or None if not logged."""
        t0, t1, now, seen = self.t[a], self.t[z - 1], None, set()
        for t, f in self.x.slow:
            v = f.get('flightModeFlags')
            if t <= t0:
                now = v
            elif t <= t1:
                seen.add(v)
        return {v for v in seen | {now} if v is not None} or None

    def mode(self, a, z):
        f = self.flags(a, z)
        if not f:
            return None
        names = {'Angle' if self.x.mode(v, 'ANGLE') else 'Horizon' if self.x.mode(v, 'HORIZON') else 'Acro' for v in f}
        return names.pop() if len(names) == 1 else 'changed'

    def title(self):
        return f'log {self.x.number}: {self.x.fw}, {self.x.length:.1f} s, {self.rate:.0f} Hz, so nothing above {self.rate / 2:.0f} Hz can be seen' + ''.join(f'\n  ! {p}' for p in self.x.problems)


# ---------------------------------------------------------------- finding the sweeps
def pieces(d):
    """[(first, end, axis or None, why it starts or stops there)] of everything that looks like a sweep."""
    phase, axis, freq = (d.raw.get(f'debug[{i}]') for i in range(3))
    if phase is None:
        return []
    out, named = [], d.x.version >= (2026,)
    for a, z in d.x.parts:
        if named and axis is not None and freq is not None:
            on, near = (freq[a:z] > 0) & (axis[a:z] >= 0), 1
            axis_, fall = axis[a:z], freq[a:z]
            cut = set((np.flatnonzero((np.diff(axis_) != 0) | (np.diff(fall) < -1 - 0.2 * fall[:-1])) + 1).tolist())
        else:                               # 2025.12 writes only the phase. It passes through 0 now and then: short zeros belong to the sweep
            on, near, cut = phase[a:z] > 0, max(2, int(0.02 * d.rate)), set()
        i = np.flatnonzero(on)
        if not len(i):
            continue
        edge = np.flatnonzero(np.diff(i) > near)
        for s, e in zip(np.r_[i[0], i[edge + 1]].tolist(), (np.r_[i[edge], i[-1]] + 1).tolist()):
            marks = [s, *sorted(c for c in cut if s < c < e), e]
            if not cut and not named:
                marks = [s, *(s + c for c in restarts(phase[a + s:a + e], d.rate)), e]
            for k, (p, q) in enumerate(zip(marks, marks[1:])):
                if (q - p) / d.rate < 0.5:
                    continue
                why = ['the sweep started again or changed its axis on the way (PID profile or gain changed?)'] if len(marks) > 2 else []
                if a + q == z and z != len(d.t) or a + p == a and a:
                    why.append('there is a gap in the log')
                out.append((a + p, a + q, int(axis[a + p]) if named and axis is not None else None, why))
    return out


def speeds(phase, rate):
    """Frequency of the sweep in blocks of 50 ms, from the phase. True only below about 0.4 x the log rate."""
    n = max(4, int(0.05 * rate))
    turn = np.mod(np.diff(phase / 5000), 2 * np.pi) / (2 * np.pi) * rate
    k = len(turn) // n
    return (np.arange(k) + 0.5) * n / rate, np.median(turn[:k * n].reshape(k, n), axis=1)


def restarts(phase, rate):
    """Frames where the phase falls back from fast to slow."""
    n = max(4, int(0.05 * rate))
    _, f = speeds(phase, rate)
    return [k * n for k in range(1, len(f) - 10) if f[k - 1] > 2 and 0 < f[k:k + 10].max() < 1]


class Sweep:
    def __init__(self, d, number, a, z, axis, why):
        self.d, self.number, self.a, self.z, self.bad, self.notes = d, number, a, z, list(why), []
        h, s = d.x, slice(a, z)
        self.start, self.length = float(d.t[a]), float(d.t[z - 1] - d.t[a])
        if axis is None:                    # not in the log of 2025.12: the axis whose setpoint moves most
            size = [np.std(d.col(f'setpoint[{k}]')[s]) if d.x.has(f'setpoint[{k}]') else 0 for k in range(3)]
            axis = int(np.argmax(size))
            if max(size) < 2 * sorted(size)[1]:
                self.bad.append('the axis is not certain: two axes move (2025.12 does not log which one it is)')
        self.axis, self.mode = axis, d.mode(a, z)
        # the law of the sweep: from the phase itself, because the header can be that of another PID profile
        f0, f1, T = (h.num1('chirp_frequency_start_deci_hz', 2) / 10, h.num1('chirp_frequency_end_deci_hz', 6000) / 10, h.num1('chirp_time_seconds', 20))
        self.f0, self.k = f0, math.log(f1 / f0) / T if f1 > f0 and T else 0.0
        t, f = speeds(d.raw['debug[0]'][s], d.rate)
        top = np.flatnonzero(f > 0.35 * d.rate)
        ok = np.flatnonzero(f > 0.8)
        ok = ok[ok < (top[0] if len(top) else len(f))]
        if len(ok) >= 20:
            k, b = np.polyfit(t[ok], np.log(f[ok]), 1)
            if np.median(np.abs(np.log(f[ok]) - k * t[ok] - b)) > 0.1 or k <= 0:
                self.bad.append('the phase in the log is not that of a sweep')
            else:
                if abs(k - self.k) > 0.05 * self.k or abs(b - math.log(f0)) > 0.3:
                    self.notes.append('the sweep is not the one in the header (after a change of PID profile the firmware keeps the old chirp settings, or the start is missing); the measured one is used')
                self.k, self.f0 = float(k), float(math.exp(b))
        self.top = self.f0 * math.exp(self.k * self.length)
        self.complete = self.top >= 0.93 * f1 and self.f0 < 2 * f0 + 0.3
        if self.f0 >= 2 * f0 + 0.3:
            self.notes.append(f'the start is missing: it begins at {self.f0:.1f} Hz')
        self.disturbed()
        self.f, self.trust = None, 0.0
        self.why_end = ''
        if not all(d.x.has(f'{n}[{axis}]') for n in ('setpoint', 'gyroADC', 'axisP', 'axisI')):
            self.bad.append('setpoint, gyro or PID terms were not logged: cannot tell anything about the loop')
        elif not d.x.has(f'axisD[{axis}]') and (d.gains(axis) or [0, 0, 0])[2]:
            self.bad.append('the D term was not logged, but D is not 0: cannot tell anything about the loop')
        elif self.top < 20:
            self.bad.append(f'it stopped at {self.top:.1f} Hz' + ('' if self.top >= 1 else ', still in the slow part'))
        else:
            self.measure()

    def at(self, f):
        """Frame at which the sweep has this frequency."""
        t = math.log(f / self.f0) / self.k if self.k else 0
        return self.a + int(round(t * self.d.rate))

    def disturbed(self):
        d, a, z = self.d, max(self.a, min(self.at(LOW), self.z)), max(self.a, min(self.at(100), self.z))
        if self.mode == 'changed':
            self.bad.append('the flight mode was changed during the sweep')
        turned = [t for t, kind, _ in d.x.events if kind == 'adjustment' and t <= self.start + self.length]
        if any(t >= self.start for t in turned):
            self.bad.append('a setting was changed in flight (adjustment) during the sweep')
        elif turned:
            self.notes.append('a setting was changed in flight (adjustment) before this sweep: I and D in the header may not be those that were flown')
        if z - a < 0.5 * d.rate:
            return
        n = max(1, int(0.01 * d.rate))
        for k in range(3):
            g = d.col(f'gyroADC[{k}]')
            if g is not None and np.abs(g[a + n:z] - g[a:z - n]).max() > 200:
                self.bad.append(f'a knock: the {AXES[k]} gyro jumps by more than 200 deg/s in 10 ms')
                break
            if g is not None and a - self.a > n and np.abs(g[self.a + n:a] - g[self.a:a - n]).max() > 200 and not any('knock' in s for s in self.notes):
                self.notes.append(f'a knock below {LOW:.0f} Hz, before the part that is used: look at the quad')
        motors = [d.raw[f'motor[{k}]'][a:z] for k in range(8) if f'motor[{k}]' in d.raw]
        if motors:
            low, high = d.x.motor_range
            full = 100 * float(np.mean(np.max(motors, axis=0) >= low + 0.995 * (high - low)))
            if full >= 1:
                (self.bad if full >= 5 else self.notes).append(f'a motor is at its limit for {full:.0f} % of the sweep')
        else:
            self.notes.append('motors were not logged: cannot tell if one was at its limit')
        terms = [d.raw[f'{n}[{self.axis}]'][a:z] for n in ('axisP', 'axisI', 'axisD', 'axisF') if f'{n}[{self.axis}]' in d.raw]
        most = d.x.num1('pidsum_limit_yaw' if self.axis == 2 else 'pidsum_limit')
        if terms and most and np.mean(np.abs(np.sum(terms, axis=0)) >= 0.99 * most) > 0.01:
            self.bad.append('the PID sum is at its limit')
        thr = self.throttle(a, z)
        if thr is None:
            self.notes.append('throttle was not logged')
        else:
            if np.median(thr) < 0.05:
                self.bad.append('throttle is closed: was the quad in the air?')
            elif np.percentile(thr, 95) - np.percentile(thr, 5) > 0.2:
                self.notes.append('throttle was not steady')
        sticks = [d.stick(k) for k in range(3)]
        if any(v is None for v in sticks):
            self.notes.append('sticks were not logged: cannot tell if they were still')
        else:
            n = max(1, int(0.1 * d.rate))
            fast = max(float(np.abs(v[a + n:z] - v[a:z - n]).max()) for v in sticks)
            if fast > 0.5:
                self.bad.append(f'a stick was thrown: {100 * fast:.0f} % of its way in 0.1 s')
            elif fast > 0.1:
                self.notes.append(f'the sticks were moved (up to {100 * fast:.0f} % in 0.1 s)')

    def throttle(self, a, z):
        d = self.d
        if 'setpoint[3]' in d.raw:
            return d.col('setpoint[3]')[a:z]
        v = d.raw.get('rcCommand[3]')
        if v is None:
            return None
        v, scale = v[a:z] / (10 if d.x.num1('blackbox_high_resolution', 0) else 1), d.x.num1('rc_command_scale')
        return v / scale if scale else (v - 1000) / 1000

    def measure(self):
        """At each frequency: how large and how late setpoint R, gyro Y and the PID terms are, by fitting a sine and cosine with the phase of the sweep in a window
        around the moment when the sweep has that frequency. What the fit leaves over near that frequency is the noise."""
        d, ax = self.d, self.axis
        phase, t = d.raw['debug[0]'] / 5000, d.t
        names = [f'setpoint[{ax}]', f'gyroADC[{ax}]', *(f'axis{n}[{ax}]' for n in 'PIDF')]
        cols = [d.col(n) if d.x.has(n) else None for n in names]
        cols_f, self.has_f = cols[5], cols[5] is not None and np.abs(cols[5][self.a:self.z]).max() > 5
        cols = np.array([c if c is not None else np.zeros(len(t)) for c in cols])
        top = min(self.top * 0.93, 0.4 * d.rate)
        grid = 2 * 2 ** (np.arange(int(math.log2(top / 2) * 24) + 1) / 24)
        f, X, N = [], [], []
        for q in grid:
            half, mid = int(max(5 / q, 0.25) / 2 * d.rate), self.at(q)
            a, z = mid - half, mid + half + 1
            if a < self.a or z > self.z:
                continue
            u, p = (t[a:z] - t[mid]) / (half / d.rate), phase[a:z]
            w = 0.5 + 0.5 * np.cos(np.pi * np.clip(u, -1, 1))
            v = cols[:, a:z]
            v = np.vstack([v, v[2:].sum(axis=0)])                      # the last row: the whole PID sum
            M = np.stack([np.cos(p), -np.sin(p), np.ones_like(u), u], axis=1)
            sol = np.linalg.lstsq(M * w[:, None] ** 0.5, (v * w ** 0.5).T, rcond=None)[0]
            left = v - (M @ sol).T
            turn = np.exp(-1j * (p[None] + np.pi * u[None] * np.array([-3, -2, 2, 3])[:, None])) * w * 2 / w.sum()
            f.append(q)
            X.append(sol[0] + 1j * sol[1])
            N.append(np.mean(np.abs(left @ turn.T) ** 2, axis=1))
        if len(f) < 24:
            self.bad.append('too short to measure anything')
            return
        self.f, X, N = np.array(f), np.array(X).T, np.array(N).T
        smooth = lambda v: np.convolve(np.pad(v, 4, mode='edge'), np.ones(9) / 9, 'valid')
        self.coh = np.min([smooth(np.abs(X[k]) ** 2) / (smooth(np.abs(X[k]) ** 2) + smooth(N[k]) + 1e-12) for k in (1, 6)], axis=0)
        R, Y, P, I, D, F, U = X
        if cols_f is None:
            self.notes.append('feedforward was not logged: if the sticks moved, it is missing in this result')
        self.G = Y / U
        self.CP, self.CI, self.CD, self.inner = P / (R - Y), I / (R - Y), -D / Y, Y / (R - Y)       # inner: the loop as the App cuts it, T / (1 - T)
        self.L = self.G * (self.CP + self.CI + self.CD)
        # where to stop: noise, the dynamic notch (it follows the sweep and removes it from the gyro), half of the log rate, the end of the sweep
        low = np.flatnonzero((self.f >= LOW) & (self.coh < SURE))
        limit, why = (self.f[low[0]], 'noise') if len(low) else (self.f[-1] * 1.01, 'the end of the sweep or the log rate')
        notch = d.x.num1('dyn_notch_min_hz', 0) if d.x.num1('dyn_notch_count', 0) else 0
        if notch and 0.9 * notch < limit:
            limit, why = 0.9 * notch, 'the dynamic notch'
        self.trust, self.why_end = float(limit), why
        if self.f[0] > LOW:
            self.bad.append(f'nothing below {self.f[0]:.0f} Hz')
        if self.trust < 15:
            self.bad.append(f'only noise above {self.trust:.0f} Hz' if self.trust > LOW else 'the sweep cannot be seen in the gyro')

    @property
    def good(self):
        return not self.bad and self.f is not None

    def label(self):
        return f'sweep {self.number}' + (f' of log {self.d.x.number}' if self.d.x.many else '') + f' at {self.start:.0f} s'

    def text(self):
        s = f'  {self.label()}: {AXES[self.axis]}, {self.mode or "mode not logged"}, {self.length:.1f} s, {self.f0:.1f} to {self.top:.0f} Hz ({"complete" if self.complete else "NOT complete"})'
        if self.f is not None:
            s += f', trusted up to {self.trust:.0f} Hz (then {self.why_end})'
        return s + ''.join(f'\n    ! no good: {b}' for b in self.bad) + ''.join(f'\n    note: {n}' for n in self.notes)


# ---------------------------------------------------------------- the loop
def crossings(f, L):
    """[(Hz, phase margin)] at every place where |L| falls through 1."""
    m, p, out = np.abs(L), np.degrees(np.unwrap(np.angle(L))), []
    for i in np.flatnonzero((m[:-1] > 1) & (m[1:] <= 1)):
        w = math.log(m[i]) / math.log(m[i] / m[i + 1])
        out.append((float(f[i] * (f[i + 1] / f[i]) ** w), float((p[i] + w * (p[i + 1] - p[i])) % 360 - 180)))
    return out


class Loop:
    """Crossover, phase margin (the worst one) and Ms of a loop between LOW and the trusted end. peak = the worst place lies inside the band, not at its edge."""

    def __init__(self, f, L, trust):
        ok = (f >= LOW) & (f < trust)
        f, L = f[ok], L[ok]
        L = np.convolve(np.pad(L, 2, mode='edge'), np.ones(5) / 5, 'valid')         # over a fifth of an octave
        S = 1 / np.abs(1 + L)
        k = int(np.argmax(S))
        self.ms, self.fms = float(S[k]), float(f[k])
        # the worst place counts only if it was seen: either S falls again behind it, or the loop is so weak at the end of the band that S stays below OK_MS as long as |L| falls on
        self.peak = bool(S[k:].min() < 0.93 * S[k] and trust > 1.2 * self.fms or self.ms < OK_MS and np.abs(L[-3:]).max() < 1 - 1 / OK_MS)
        c = crossings(f, L)
        self.fc, self.pm = min(c, key=lambda v: v[1]) if c else (None, None)
        self.wild = bool(c) and self.pm <= 0
        self.sure = self.peak and bool(c)

    def text(self):
        a = f'crossover {self.fc:4.1f} Hz, phase margin {self.pm:3.0f} deg' if self.fc else 'no crossover inside the band, so no phase margin'
        return a + f', Ms {self.ms:.2f} at {self.fms:.0f} Hz' + ('' if self.peak else ' or more (the worst place is not inside the trusted band)')


def judge(loops):
    """-> (word, sentence) for several sweeps of one axis. "Good" needs every sweep; for "little" the middle of them is enough."""
    if len(loops) < 2:
        return 'unknown', 'CANNOT TELL: the worst frequency or the crossover is outside the trusted band'
    pm, ms = (sum(v) / len(loops) for v in ([l.pm for l in loops], [l.ms for l in loops]))
    if pm < LOW_PM or ms > LOW_MS or all(l.pm < LOW_PM or l.ms > LOW_MS for l in loops):
        return 'low', 'LITTLE RESERVE: less than in the good tunes this was compared with. Do not raise P or I'
    if all(l.pm >= OK_PM and l.ms <= OK_MS for l in loops):
        return 'good', 'good reserve'
    return 'usual', 'usual: where good public tunes lie too. No reason to change anything; no room for much more P or I'


def spread(sweeps):
    """How far the loops of repeated sweeps differ at most, from 5 Hz to 1.2 x the worst frequency: (percent, degrees)."""
    end = min(min(s.trust for s in sweeps), 1.2 * max(Loop(s.f, s.L, s.trust).fms for s in sweeps))
    grid = 5 * 2 ** (np.arange(max(2, int(math.log2(max(end, 7) / 5) * 12))) / 12)
    ln = np.array([np.interp(np.log(grid), np.log(s.f), np.log(np.abs(s.L))) for s in sweeps])
    ph = np.array([np.interp(np.log(grid), np.log(s.f), np.unwrap(np.angle(s.L))) for s in sweeps])
    ph -= np.round((ph - ph[:1]).mean(axis=1, keepdims=True) / 2 / np.pi) * 2 * np.pi
    three = lambda v: np.convolve(v, np.ones(3) / 3, 'valid')
    pair = lambda v: math.sqrt(2) * np.std(v, axis=0, ddof=1)       # for two sweeps their difference, for more what a pair differs by
    size, late = (three(pair(v)).max() if len(grid) > 2 else pair(v).max() for v in (ln, ph))
    return 100 * (math.exp(size) - 1), math.degrees(late)


def p_check(s):
    """The P gain as measured in the log beside the header: does the log belong to these gains, is it the right axis and scale?"""
    ok = (s.f >= LOW) & (s.f <= 12)
    return median(np.abs(s.CP[ok])) / KP


def settings(d):
    keep = 'rollPID pitchPID yawPID d_min d_max d_max_gain d_max_advance ff_weight iterm_relax iterm_relax_cutoff tpa_rate tpa_breakpoint tpa_mode yaw_lowpass_hz'.split()
    return (d.x.fw, *((k, d.x.h.get(k)) for k in sorted(d.x.h) if k in keep or re.match('dterm_|gyro_(lpf|notch)|dyn_notch|rpm_filter|dyn_idle', k)))


def chirp_logs(path, number):
    """The logs with sweeps in them, as [(Data, [Sweep])], and how many logs of the file could not be read. Stops with 1 if there is no chirp log."""
    lost = 0
    if number is not None:
        found = [bbl.pick(path, number)]
    else:
        every = bbl.logs(path)
        for x in every:
            if not isinstance(x, bbl.Log):
                print(f'log {x[0]}: CANNOT READ, {x[1]}')
                lost += 1
        found = [x for x in every if isinstance(x, bbl.Log)]
        if not found:
            stop(f'{path}: no log in it can be read')
    chirps = [x for x in found if x.debug_mode == 'CHIRP']
    if not chirps:
        print('No chirp in this file: ' + '; '.join(sorted({f'{x.fw} with debug_mode {x.debug_mode}' for x in found})) + '.')
        print('Betaflight before 2025.12 has no chirp.' if all(x.version < (2025, 12) for x in found) else 'A chirp log needs `set debug_mode = CHIRP` before the flight, or the sweep cannot be used.')
        if any(x.debug_mode.isdigit() for x in found):
            print('A number instead of a name: this script knows the numbers of 2025.12 and 2026.6 only. In a development version chirp can have another one; that is not guessed.')
        print('For a normal flight use `follow`.')
        sys.exit(1)
    out = []
    for x in chirps:
        x.many = len(chirps) > 1
        d = Data(x)
        if len(d.t) < 100:
            print(f'log {x.number}: empty')
            continue
        out.append((d, [Sweep(d, i, *p) for i, p in enumerate(pieces(d), 1)]))
    return out, lost


def no_sweep(d):
    if 'debug[0]' not in d.raw:
        return 'CANNOT TELL: the debug fields were not logged (blackbox_disable_debug), and without them a sweep cannot be found'
    return 'no sweep: the CHIRP switch was not on long enough, or this build has no chirp'


def sweeps(a):
    data, bad = chirp_logs(a.file, a.log)
    count = 0
    for d, found in data:
        print(d.title())
        if not found:
            print(f'  {no_sweep(d)}')
        for s in found:
            print(s.text())
        count += len(found)
        bad += sum(not s.good for s in found) + bool(d.x.problems)
    print(f'{count} sweep(s). One axis for each switch-on, in the order roll, pitch, yaw. Every axis needs two good ones.')
    sys.exit(bool(bad) or not count)


# ---------------------------------------------------------------- analyse
def wishes(words):
    out = {}
    for w in words:
        m = re.fullmatch(r'([pid])_(roll|pitch|yaw)=(\d+)', w)
        if not m:
            k = w.split('=')[0]
            stop(f'--try {w}: ' + ('feedforward cannot be seen in a sweep: it is made from the sticks' if re.match('f_|ff|simplified_feed', k) else
                                   'sliders and filters are not calculated here. The App shows the P, I and D that a slider gives: use those' if re.search('simpl|lpf|filter|notch|master', k) else
                                   'use p_, i_ or d_ with roll, pitch or yaw and a whole number, for example p_pitch=45'))
        if int(m[3]) > 250:
            stop(f'--try {w}: a gain is 0 to 250')
        if (AXES.index(m[2]), 'pid'.index(m[1])) in out:
            stop(f'--try {w}: named twice')
        out[AXES.index(m[2]), 'pid'.index(m[1])] = int(m[3])
    return out


def predict(s, old, new):
    """The loop with other gains, with the whole I term: relax holds it back in a sweep, but not when the sticks are still."""
    r = [b / a if a else 1.0 for a, b in zip(old, new)]
    return Loop(s.f, s.G * (r[0] * s.CP + r[1] * whole_i(s, old) + r[2] * s.CD), s.trust)


def middle(loops):
    pm = [l.pm for l in loops if l.pm is not None]
    return (float(np.mean(pm)) if len(pm) == len(loops) else None), float(np.mean([l.ms for l in loops]))


def compare(now, then):
    """In words: does the new set have more or less reserve? Differences inside the spread of repeated sweeps are none."""
    if any(l.wild for l in then):
        return 'UNSTABLE: never fly this'
    if any(not l.sure for l in then):
        return 'cannot tell: its worst place lies outside the trusted band'
    (p0, m0), (p1, m1) = middle(now), middle(then)
    up, down = p1 > p0 + SAME_PM or m1 < m0 - SAME_MS, p1 < p0 - SAME_PM or m1 > m0 + SAME_MS
    low = p1 < LOW_PM or m1 > LOW_MS
    if low and down:
        return 'TOO LITTLE RESERVE: do not fly this'
    said = 'mixed: better in one number, worse in the other' if up and down else 'more reserve' if up else 'less reserve' if down else 'no clear difference'
    return said + (', and still little reserve' if low else '')


def analyse(a):
    want, only = wishes(a.try_), AXES.index(a.axis) if a.axis else None
    data, lost = chirp_logs(a.file, a.log)
    if len({settings(d) for d, _ in data}) > 1:
        print('The logs of this file have different gains or filters. Analyse one at a time with --log:')
        for d, found in data:
            print(f'  log {d.x.number}: ' + ', '.join(f'{n} {"/".join(map(str, d.gains(k) or ["?"]))}' for k, n in enumerate(AXES)) + f', {len(found)} sweep(s)')
        sys.exit(1)
    read, every = bool(lost), [s for _, found in data for s in found]
    for d, found in data:
        print(d.title())
        read |= bool(d.x.problems)
        if not found:
            print(f'  {no_sweep(d)}')
    if not every:
        sys.exit(1)
    d = data[0][0]
    notes = []
    if any(s.has_f for s in every if s.f is not None):
        notes.append('feedforward was not zero (the sticks moved). It is part of what is measured here, but a sweep says nothing about its setting')
    if any(m > g[2] for m, g in zip(d.x.ints('d_max') or [], map(d.gains, range(3))) if g) and (d.x.num1('d_max_gain', 1) or d.x.num1('d_max_advance', 1)):
        notes.append('D rises with fast motion (d_max is above D): the numbers hold for motions like those of the sweep, and a changed D has a little less effect than calculated')
    if d.x.num1('simplified_pids_mode', 0):
        notes.append('the sliders were on (simplified_pids_mode): they overwrite a P, I or D that was set by hand, at the next slider change')
    for n in notes:
        print(f'  note: {n}')
    for (k, _) in want:
        if not any(s.axis == k and s.good for s in every):
            print(f'  ! --try names {AXES[k]}, but there is no good sweep of it: nothing is calculated')
            read = True
    for k in range(3):
        mine = [s for s in every if s.axis == k]
        if only is not None and k != only:
            continue
        if not mine:
            print(f'\n{AXES[k].upper()}: no sweep')
            read |= only is not None
            continue
        read |= axis_report(d, k, mine, want)
    print('\nThe App opens the loop only at P and I and leaves D closed inside. Its margin says how far P and I can go; the margin here is that of the whole loop, D included, so it also covers'
          '\ndelay of filters and motors, other props and a full battery. Neither number is wrong, but a target for one does not fit the other.'
          '\nMs: how much the loop enlarges a disturbance at its worst frequency (1 = not at all). Phase margin: how many degrees the loop may get later before it swings by itself.'
          '\nThe numbers hold for this quad, its props, this throttle and this battery. Nothing here was flown with other gains.')
    sys.exit(bool(read))


def axis_report(d, k, mine, want):
    gains = d.gains(k)
    print(f'\n{AXES[k].upper()}' + (f'  P {gains[0]}, I {gains[1]}, D {gains[2]}' if gains else '  gains not in the header'))
    read = False
    for s in mine:
        if not s.good:
            print(s.text())
            read = True
    good = [s for s in mine if s.good]
    if not good:
        print('  CANNOT TELL: no good sweep. Fly it again')
        return True
    loops, off = [], []
    for s in good:
        loop, app = Loop(s.f, s.L, s.trust), Loop(s.f, s.inner, s.trust)
        loops.append(loop)
        s.app = app
        print(f'  {s.label()} ({s.mode or "mode not logged"}, trusted {LOW:.0f} to {s.trust:.0f} Hz): {loop.text()}')
        for n in s.notes:
            print(f'    note: {n}')
        if gains:
            p = p_check(s)
            if abs(p - gains[0]) > 0.07 * gains[0]:
                off.append(p)
    if off:
        print(f'  ! P is {median(off):.1f} in the frames and {gains[0]} in the header: another PID profile, a change in flight, or throttle that lowers P (TPA). STOP: no result for these gains')
        return True
    print('  P in the frames fits the header' if gains else '  ! P could not be compared with the header')
    read |= not gains
    apps = [s.app.pm for s in good if s.app.pm is not None]
    if apps:
        print(f'  The App\'s Autotune would show a phase margin near {np.mean(apps):.0f} deg for the same sweeps: another cut of the loop, see below')
    pm, ms = middle(loops)
    full = [predict(s, gains, gains).pm for s in good] if gains else []
    if full and None not in full and pm is not None and pm - np.mean(full) >= 2:
        print(f'  In the sweep the I term is held back (I-term relax). With all of it, as with still sticks, the phase margin is about {pm - np.mean(full):.0f} deg smaller. The table below calculates with all of it')
    sure = False
    if len(good) < 2:
        print('  only one good sweep: NOT ENOUGH for a verdict or a change. Fly the axis twice')
    else:
        size, late = spread(good)
        sure = size <= AGREE[0] and late <= AGREE[1]
        print(f'  the sweeps differ by up to {size:.0f} % and {late:.0f} deg: ' + ('they agree' if sure else f'TOO MUCH (limit {AGREE[0]} % and {AGREE[1]} deg). Wind, sticks or throttle; fly again'))
    seen = [i for i, l in enumerate(loops) if l.sure]
    word, sentence = judge([loops[i] for i in seen])
    if sure and 1 < len(seen) < len(good):
        print('  the verdict uses only the sweeps that show the worst place')
    if len(good) > 1 and (sure or word == 'unknown'):
        print(f'  RESULT: {sentence}')
    read |= not sure or word in ('low', 'unknown')
    if not gains or word == 'unknown' or not sure:
        if any(q == k for q, _ in want):
            print('  --try is not calculated: the measurement is not good enough')
        return True if any(q == k for q, _ in want) else read
    return table(k, gains, [good[i] for i in seen], want) or read


def whole_i(s, gains):
    """The I term that the header promises, where the sweep had less of it."""
    ci = KI * gains[1] * (2.5 if s.axis == 2 else 1) / (2j * np.pi * s.f)
    return np.where(np.abs(s.CI) < np.abs(ci), ci, s.CI)


def table(k, gains, good, want):
    loops = [predict(s, gains, gains) for s in good]
    rows = [('now', gains)]
    for name, r in (('P and I -10 %', (.9, .9, 1)), ('P and I +10 %', (1.1, 1.1, 1)), ('D -10 %', (1, 1, .9)), ('D +10 %', (1, 1, 1.1))):
        new = [int(round(g * q)) for g, q in zip(gains, r)]
        if new != gains and (gains[2] >= 5 or r[2] == 1):
            rows.append((name, new))
    mine = {j: v for (q, j), v in want.items() if q == k}
    if mine:
        rows.append(('--try', [mine.get(j, gains[j]) for j in range(3)]))
    print('  What a change would do, calculated from these sweeps, not flown:')
    read = False
    for name, new in rows:
        if any(b and not a for a, b in zip(gains, new)):
            print(f'    {name:14} cannot be calculated: a gain that is 0 now was not measured')
            read = True
            continue
        then = [predict(s, gains, new) for s in good]
        pm, ms = middle(then)
        out = f'    {name:14} P {new[0]:3} I {new[1]:3} D {new[2]:3}   phase margin {"  ?" if pm is None else format(pm, "3.0f")} deg, Ms {ms:.2f}'
        if name == 'now':
            print(out)
            continue
        said = compare(loops, then)
        steps = [100 * (b / a - 1) for a, b in zip(gains, new) if a]
        if name == '--try':
            read |= said not in ('more reserve', 'no clear difference')
            if max(map(abs, steps)) > STEP + 1:
                said += f'. A step of {max(steps, key=abs):+.0f} %: too large for one flight, go in steps of {STEP} % or less'
                read = True
            if gains[1] and new[1] < 0.5 * gains[1]:
                said += '. With so little I the quad does not hold its attitude: a sweep does not show that'
                read = True
            if new[2] > gains[2]:
                said += '. More D also makes the motors hotter, which a sweep does not show'
        print(out + f'   {said}')
    return read


# ---------------------------------------------------------------- follow
def follow(a):
    x = bbl.pick(a.file, a.log)
    d = Data(x)
    print(d.title())
    read = bool(x.problems)
    need = [n for k in range(3) for n in (f'setpoint[{k}]', f'gyroADC[{k}]') if n not in d.raw]
    if need or len(d.t) < 100:
        print('CANNOT TELL: ' + (f'not logged: {", ".join(need)}' if need else 'no frames'))
        sys.exit(1)
    f = d.flags(0, len(d.t))
    modes = {'Angle' if x.mode(v, 'ANGLE') else 'Horizon' if x.mode(v, 'HORIZON') else 'Acro' for v in f} if f else set()
    level = bool(modes - {'Acro'})
    print('mode: ' + (', '.join(sorted(modes)) if modes else 'not logged'))
    if level:
        print('  ! Angle or Horizon: the setpoint comes from the attitude and contains the answer of the quad. The curve of roll and pitch below is bent by that:\n'
              '    use it only to compare flights in the same mode, never to choose gains')
    if not modes:
        print('  ! cannot tell if this was Angle mode, where the curve is bent')
    skip = np.zeros(len(d.t), dtype=bool)
    if x.debug_mode == 'CHIRP':
        for p in pieces(d):
            skip[p[0]:p[1]] = True
        if skip.any():
            print('  note: the chirp sweeps are left out. Use `analyse` for them')
        if 'debug[0]' not in d.raw:
            print('  ! a chirp log without its debug fields: sweeps cannot be found, so they are not left out')
            read = True
    thr = d.col('setpoint[3]') if 'setpoint[3]' in d.raw else None
    if thr is None and 'rcCommand[3]' in d.raw:
        v, scale = d.raw['rcCommand[3]'] / (10 if x.num1('blackbox_high_resolution', 0) else 1), x.num1('rc_command_scale')
        thr = v / scale if scale else (v - 1000) / 1000
    if thr is not None:
        skip |= thr < 0.05
    else:
        print('  note: throttle was not logged, so time on the ground is not left out')
    motors = [d.raw[f'motor[{k}]'] for k in range(8) if f'motor[{k}]' in d.raw]
    if motors:
        low, high = x.motor_range
        full = np.max(motors, axis=0) >= low + 0.995 * (high - low)
    else:
        full = np.zeros(len(d.t), dtype=bool)
    if x.length > 4:
        skip |= (d.t < 1) | (d.t > d.t[-1] - 1)
    for k in range(3):
        read |= not follow_axis(d, k, skip, full, level and k < 2)
    print('\nt50: time until half of a step is reached. Peak: 1.10 = the quad goes 10 % too far. Sticks move slowly, so a loop with little reserve can look fine here:'
          '\nthis shows how the quad follows, never how much reserve it has. Compare only flights of the same quad and mode. For gains fly a chirp.')
    sys.exit(bool(read))


def follow_axis(d, k, skip, full, level):
    """Prints one axis; False = no usable curve."""
    sp, gy = d.col(f'setpoint[{k}]'), d.col(f'gyroADC[{k}]')
    use, name = ~skip, AXES[k].upper()
    if use.sum() < 2 * d.rate:
        print(f'\n{name}: CANNOT TELL, no flying time')
        return False
    size, err = float(np.sqrt(np.mean(sp[use] ** 2))), float(np.sqrt(np.mean((sp - gy)[use] ** 2)))
    print(f'\n{name}: the sticks ask for {size:.0f} deg/s, the quad is off by {err:.1f} deg/s (both RMS)' + (f', {100 * err / size:.0f} %' if size >= 10 else ''))
    gains, F, removed, clean = d.gains(k), d.raw.get(f'axisF[{k}]'), False, sp
    if F is None:
        print('  note: feedforward was not logged. If it is on, it is in the curve')
    elif np.abs(F[use]).max() > 5:
        if gains and gains[0]:                      # the same gyro would come from a loop without F that is driven by setpoint + highpass(F / Kp)
            v = F / (KP * gains[0])
            q = math.exp(-KI * gains[1] * (2.5 if k == 2 else 1) / (KP * gains[0]) / d.rate)
            clean, removed = sp + highpass(v, q, d.x.parts), True
        else:
            print('  note: feedforward is on and cannot be taken out: no gains in the header')
    n = int(2 * d.rate)
    w, size2 = np.hanning(n + 1)[:-1], 2 ** math.ceil(math.log2(2 * n))
    keep = []
    for a, z in d.x.parts:
        for i in range(a, z - n + 1, n // 4):
            s = slice(i, i + n)
            if skip[s].any() or full[s].mean() > 0.005 or np.abs(gy[s]).max() > 1500 or np.abs(sp[s] * w).max() < 20:
                continue
            if np.convolve(np.abs(sp[s] - gy[s]) > 300, np.ones(max(1, int(0.05 * d.rate))), 'valid').max() >= max(1, int(0.05 * d.rate)):
                continue
            t = np.linspace(d.t[i], d.t[i + n - 1], n)
            keep.append((i, [np.fft.rfft(np.interp(t, d.t[s], v[s]) * w, size2) for v in (clean, gy)]))
    seconds = len(keep) * n / 4 / d.rate
    if seconds < 15:
        print(f'  CANNOT TELL how it follows: only {seconds:.0f} s of clean stick movement above 20 deg/s, 15 s are needed (30 s are good)')
        return False
    f = np.fft.rfftfreq(size2, 1 / d.rate)
    x, y = (np.array([v[1][j] for v in keep]) for j in (0, 1))
    t50, peak, end = step(x, y, f, d.rate, 1e-6)
    other = step(x, y, f, d.rate, 1e-5)[1]
    coh = np.abs((x.conj() * y).sum(0)) ** 2 / ((np.abs(x) ** 2).sum(0) * (np.abs(y) ** 2).sum(0) + 1e-9)
    ok = (f >= 1) & (f <= 100)
    under = np.flatnonzero(coh[ok] < 0.8)
    top = float(f[ok][under[0]]) if len(under) else 100.0
    order = np.array_split(np.arange(len(keep)), 4)
    quarters = [step(x[q], y[q], f, d.rate, 1e-5)[1] for q in order]
    wide = max(quarters) - min(quarters)
    say = f'{seconds:.0f} s of stick movement, connected with the gyro up to {top:.0f} Hz, steady value {end:.2f}, four parts of the flight differ by {wide:.2f}'
    if top < 8 or not 0.85 <= end <= 1.15 or wide > 0.2 or abs(peak - other) > 0.1:
        print(f'  CANNOT TELL how it follows: the curve is not reliable ({say})')
        return False
    good = seconds >= 30 and top >= 15 and 0.9 <= end <= 1.1 and wide < 0.1 and abs(peak - other) < 0.05 and not level
    print(f'  t50 {t50:.0f} ms, peak {peak / end:.2f}' + (' (feedforward taken out)' if removed else '') + f'. {"Fairly sure" if good else "WEAK, only for comparing flights"}: {say}')
    if removed:
        raw = np.array([np.fft.rfft(np.interp(np.linspace(d.t[i], d.t[i + n - 1], n), d.t[i:i + n], sp[i:i + n]) * w, size2) for i, _ in keep])
        t50, peak, end = step(raw, y, f, d.rate, 1e-6)
        print(f'  with feedforward, as the pilot feels it: t50 {t50:.0f} ms, peak {peak / end:.2f}. Overshoot only in this line comes from feedforward, not from P or D')
    return good


def highpass(v, q, parts):
    out = np.zeros(len(v))
    for a, z in parts:
        dv, o = np.diff(v[a:z], prepend=v[a]).tolist(), 0.0
        for i, x in enumerate(dv, a):
            o = q * (o + x)
            out[i] = o
    return out


def step(x, y, f, rate, lam):
    """Step response from the averaged spectra (first averaged, then divided: disturbances cancel). -> t50 in ms, peak, steady value"""
    xx = (np.abs(x) ** 2).sum(0)
    H = (x.conj() * y).sum(0) / (xx + lam * xx.max()) * np.exp(-0.5 * (f / 60) ** 2)
    s = np.cumsum(np.fft.irfft(H))[:int(0.5 * rate)]
    end = float(np.mean(s[int(0.2 * rate):]))
    i = int(np.argmax(s >= 0.5))
    t = (i - 1 + (0.5 - s[i - 1]) / (s[i] - s[i - 1])) / rate if i else 0.0 if s[0] >= 0.5 else float('nan')
    return 1000 * t, float(s[:int(0.2 * rate)].max()), end


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    sub = p.add_subparsers(dest='command', metavar='sweeps | analyse | follow')
    for name in 'sweeps', 'analyse', 'follow':
        c = sub.add_parser(name, allow_abbrev=False)
        c.add_argument('file')
        c.add_argument('--log', type=int)
        if name == 'analyse':
            c.add_argument('--axis', choices=AXES)
            c.add_argument('--try', dest='try_', nargs='+', default=[], metavar='p_pitch=45')
    a = p.parse_args()
    if not a.command:
        p.print_usage(sys.stderr)
        sys.exit(2)
    if np is None:
        stop('numpy is missing. Start this script with `uv run -q --script chirp.py ...` (uv brings numpy), or install numpy for this Python')
    np.seterr(all='ignore')             # numpy 2.0 on a Mac warns about sums that are right; a real gap ends as `cannot tell`
    {'sweeps': sweeps, 'analyse': analyse, 'follow': follow}[a.command](a)


if __name__ == '__main__':
    main()
