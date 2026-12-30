#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["numpy>=1.26,<3"]
# ///
"""Finds vibration in a Betaflight blackbox log and says where it comes from. It only reads.
  uv run -q --script noise.py sources FILE [--log N]     every line in the gyro: which motor, the frame or loop, folded down, or undecided; with times
  uv run -q --script noise.py filters FILE [--log N] [--set name=value ...]
                                                         the filters in the log: what each frequency loses and how late it comes, now and with the values
                                                         of --set (CLI names), which lines the notches can reach, and dangerous settings
  uv run -q --script noise.py compare OLD NEW [--log-old N] [--log-new N]
                                                         noise in each band before and after a change, and lines that came or went
Options: --log N (as numbered by `bbl.py list`; without it the longest log). Needs numpy (uv brings it).
The limits in here come from logs of one 75 mm whoop design. They are start values, not laws: references/filters.md.
Exit code: 0 nothing found, 1 something to read (lines with !, or not enough data), 2 wrong use, or a file that cannot be read."""
import argparse, cmath, contextlib, io, math, sys
sys.dont_write_bytecode = True      # the plugin folder is read only
import bbl
from bbl import stop
try:
    import numpy as np
except ImportError:
    if not {'-h', '--help'} & set(sys.argv):
        stop('numpy is missing. Start this script with: uv run -q --script noise.py ... (uv brings numpy)')
    np = None

AXES = ('roll', 'pitch', 'yaw')
PLACE = ('rear right', 'front right', 'rear left', 'front left')        # Betaflight's default motor order
LINE_DB, LINE_RMS = 15, 3          # a line below one of these is only mentioned
OSC_DB, OSC_E, OSC_A = 25, 0.90, 0.95      # sustained oscillation: height of the line, coherence with the motor speeds and with the accelerometer
MOTOR_RATIO, MOTOR_SIZE = 2.5, 10    # one motor against the second worst
STEADY = 0.25                      # part of the windows in which a line must stand out
BANDS = ((20, 45), (45, 100), (100, 200), (200, 400), (400, 800), (800, 2000))
SLOW, LEAST = 200, 100             # Hz that must be visible: below the first a warning, below the second no answer
READ = {(4, 5), (2025, 12), (2026, 6), (2026, 12)}


class Flight:
    """The columns of one log as numpy arrays, and the windows in which the quad really flies."""

    def __init__(self, x):
        self.x, self.notes = x, []
        if not x.t or len(x.t) < 50 or not x.rate:
            stop(f'log {x.number}: too few frames')
        if x.poles < 2:
            stop(f'log {x.number}: motor_poles {x.poles} in the header makes no sense, so no motor speed can be calculated')
        c = lambda n: np.array(x.raw[n], float) * x.factor(n) if x.has(n) else None
        self.t, self.it = np.array(x.t), np.array(x.it)
        self.raw, self.fil = [c(f'gyroUnfilt[{i}]') for i in range(3)], [c(f'gyroADC[{i}]') for i in range(3)]
        self.has_raw = all(g is not None for g in self.raw)
        if not self.has_raw:
            if any(g is None for g in self.fil):
                stop(f'log {x.number}: no gyro was logged (gyroUnfilt and gyroADC are missing), so nothing can be said about vibration')
            self.raw = self.fil
        self.acc = [c(f'accSmooth[{i}]') for i in range(3)]
        self.acc = self.acc if all(a is not None for a in self.acc) else None
        e = [c(n) for n in x.names if n.startswith('eRPM[')]
        self.f1 = np.array(e) if e and max(v.max() for v in e) > 0 else None        # rotation of each motor in Hz
        self.dead = [i for i, v in enumerate(e) if v.max() == 0] if self.f1 is not None else []
        self.poles = x.poles
        m = [c(n) for n in x.names if n.startswith('motor[')]
        lo, hi = x.motor_range
        thr = x.throttle()
        self.thr = np.array(thr) if thr is not None else None
        if self.f1 is not None:
            mean = self.f1.mean(0)
            fly = mean > max(15, 0.25 * np.percentile(mean, 90))
        elif m:
            fly = np.mean(m, 0) > lo + 0.12 * (hi - lo)
        elif self.thr is not None:
            fly = self.thr > 0.1
        else:
            fly = np.ones(len(self.t), bool)
        self.fly, self.nyq, self.chirp = fly, x.rate / 2, 0.0
        self.sweep = self.sweeps()
        # the rate at which a too fast vibration folds down. Uneven steps give it two images
        self.folds = [x.rate] + ([] if x.even else [x.rate - 1 / x.loop / x.every])
        i = np.flatnonzero(fly)
        self.start, self.stop = (self.t[i[0]], self.t[i[-1]]) if len(i) else (0.0, 0.0)
        # A bench spin: the motors turn, the quad does not
        self.move = max(np.percentile(np.abs(g if g is not None else r)[fly], 99.9) for g, r in zip(self.fil, self.raw)) if fly.any() else 0.0
        self.shake = float(self.acc[2][fly].std()) if self.acc and fly.any() else None
        self.bench = bool(fly.any()) and self.move < 20 and (self.shake is None or self.shake < 0.04)

    def sweeps(self):
        """Frames in which the firmware shakes the quad itself (chirp)."""
        x, s = self.x, np.zeros(len(self.t), bool)
        on = np.flatnonzero(np.array(x.raw['debug[3]'])) if x.debug_mode == 'CHIRP' and x.has('debug[3]') else []
        if len(on):         # the excitation itself was logged
            for a in np.split(on, np.flatnonzero(np.diff(on) > x.rate) + 1):
                s[a[0]:a[-1] + 1] = True
        else:
            for k, (at, f) in enumerate(x.slow):
                if x.mode(f['flightModeFlags'], 'CHIRP'):
                    s |= (self.t >= at) & (self.t < (x.slow[k + 1][0] if k + 1 < len(x.slow) else 1e9))
        self.chirp = float(s.mean() * self.t[-1])
        return s

    def windows(self, T):
        """Whole windows of T seconds, half overlapping, inside one unbroken part, flying, without a sweep. In a longer flight also without take-off and landing."""
        steps = np.concatenate([np.diff(self.it[a:z]) for a, z in self.x.parts])
        self.g = int(np.gcd.reduce(steps))
        self.grid = 1 / (self.x.loop * self.g)
        n = int(round(T * self.grid))
        long = self.stop - self.start > 12
        good = self.fly & ~self.sweep
        if long:
            good &= (self.t > self.start + 3) & (self.t < self.stop - 1)
        out = []
        for p, (a, z) in enumerate(self.x.parts):
            i = (self.it[a:z] - self.it[a]) // self.g
            bad = np.r_[0, np.cumsum(~good[a:z])]
            for s in range(0, int(i[-1]) + 1 - n + 1, n // 2):
                j, k = a + np.searchsorted(i, s), a + np.searchsorted(i, s + n)
                if bad[k - a] == bad[j - a]:
                    out.append((p, s, j, k))
        return n, out

    def spectra(self, columns, n, win):
        """The exact time grid: each sample stands at the loop in which it was taken, empty loops are zero, each sample weighs as much as the time around it.
        An uneven logging pattern then shifts no line and lowers none. |X|^2 is the density in units^2/Hz."""
        hann = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)
        f = np.fft.rfftfreq(n, 1 / self.grid)
        keep = f <= self.nyq * 0.97
        scale = math.sqrt(2 / (self.grid * (hann ** 2).sum()))
        out = {k: [] for k in columns}
        for p, (a, z) in enumerate(self.x.parts):
            here = [w for w in win if w[0] == p]
            if not here:
                continue
            i = (self.it[a:z] - self.it[a]) // self.g
            d = np.diff(i)
            size = np.zeros(int(i[-1]) + 1)
            size[i] = (np.r_[d[0], d] + np.r_[d, d[-1]]) / 2
            for name, v in columns.items():
                y = np.zeros(len(size))
                y[i] = v[a:z]
                for _, s, _, _ in here:
                    w = size[s:s + n] * hann
                    seg = y[s:s + n]
                    out[name].append(np.fft.rfft((seg - (seg * w).sum() / w.sum()) * w)[keep] * scale)
        return f[keep], {k: np.array(v) for k, v in out.items()}


def band(f, P, lo, hi):
    """rms in deg/s of the density P between two frequencies."""
    m = (f >= lo) & (f < hi)
    return np.sqrt(np.nansum(P[..., m], -1) * f[1])


def height(f, P, i):
    m = (f > f[i] * 0.6) & (f < f[i] * 1.5)
    return 10 * math.log10(max(P[i], 1e-12) / max(float(np.nanmedian(P[m])), 1e-12))


def fold(v, rate):
    return np.abs(v - rate * np.round(v / rate))


class Noise:
    """Everything `sources` knows about one log."""

    def __init__(self, x):
        self.fl = F = Flight(x)
        self.lines, self.motors, self.bursts, self.wrong, self.ok, self.why = [], [], [], None, False, ''
        if F.bench:
            self.why = f'this looks like a bench spin or a quad that was held, not like a flight (the gyro stays under {F.move:.0f} deg/s): a quiet spectrum here proves nothing'
            return
        if F.nyq < LEAST:
            self.why = f'logged too slowly: only vibration up to {F.nyq:.0f} Hz is visible. Log 1600 times a second or more'
            return
        for T, least in ((1.0, 9), (0.5, 4)):
            self.n, self.win = F.windows(T)
            self.T = T
            if len(self.win) >= least:
                break
        else:
            self.why = f'not enough data: only {len(self.win)} windows of {self.T} s in which the quad flies' + (' and no chirp runs' if F.chirp else '')
            return
        self.ok = True
        col = {f'r{i}': F.raw[i] for i in range(3)}
        col.update({f'f{i}': F.fil[i] for i in range(3) if F.fil[i] is not None})
        if F.acc:
            col.update({f'a{i}': F.acc[i] for i in range(3)})
        self.E = []
        if F.f1 is not None:
            e = F.f1
            if len(e) == 4:         # the three ways in which two motors work against the other two: roll, pitch and yaw, whatever the motor order
                col.update({'e0': e[0] + e[1] - e[2] - e[3], 'e1': e[0] + e[2] - e[1] - e[3], 'e2': e[0] + e[3] - e[1] - e[2]})
            else:
                col.update({f'e{m}': v - e.mean(0) for m, v in enumerate(e)})
            self.E = [k for k in col if k[0] == 'e']
        self.f, self.X = F.spectra(col, self.n, self.win)
        self.P = {k: np.abs(v) ** 2 for k, v in self.X.items() if k[0] in 'rf'}
        self.at = np.array([F.t[j] for _, _, j, _ in self.win])
        self.speeds()
        self.poles_right()
        self.mask()
        for a in range(3):
            self.find(a)
        self.which_motor()
        self.find_bursts()

    # ---- motors
    def speeds(self):
        e = self.fl.f1
        if e is None:
            self.m = None
            return
        self.m = np.array([[v[j:k].mean() for v in e] for _, _, j, k in self.win])      # windows x motors
        self.lo = np.array([[np.percentile(v[j:k], 2) for v in e] for _, _, j, k in self.win])
        self.hi = np.array([[np.percentile(v[j:k], 98) for v in e] for _, _, j, k in self.win])
        self.spread = float(np.percentile(self.m.mean(1), 90) - np.percentile(self.m.mean(1), 10))

    def follow(self, ratio, axis, rate=None, P=None):
        """How far (dB) the spectrum stands above its surroundings at ratio x the speed of the motors, on average over windows and motors."""
        P, d = self.P[f'r{axis}'] if P is None else P, self.f[1]
        got = []
        for w in range(len(P)):
            for m in range(self.m.shape[1]):
                if (self.hi[w, m] - self.lo[w, m]) * ratio > 0.12 * self.m[w, m] * ratio:
                    continue
                q = self.m[w, m] * ratio
                q = fold(q, rate) if rate else q
                i = int(round(q / d))
                if not 30 <= q < self.f[-1] - 3 * d:
                    continue
                r = P[w, int(i * 0.8):int(i * 1.2) + 2]
                top, mid = np.nanmean(P[w, i - 1:i + 2]) if not np.all(np.isnan(P[w, i - 1:i + 2])) else np.nan, np.nanmedian(r) if not np.all(np.isnan(r)) else np.nan
                if top > 0 and mid > 0:
                    got.append(10 * math.log10(top / mid))
        return (float(np.mean(got)), len(got)) if len(got) >= 12 else (None, len(got))

    def poles_right(self):
        """The motor line must stand at 1.00 x the speed in the log. Another ratio means another number of magnets."""
        self.score1 = None
        if self.m is None or self.spread < 8:
            return
        a = int(np.argmax([band(self.f, self.P[f'r{i}'].mean(0), 0.6 * np.median(self.m), 1.7 * np.median(self.m)) for i in (0, 1)]))
        # a strong line that stays at one frequency must not vote
        P = self.P[f'r{a}'].copy()
        M = P.mean(0)
        i = int(np.argmax(np.where(self.f > 30, M, 0)))
        if height(self.f, M, i) > 15:
            P[:, np.abs(self.f - self.f[i]) < 8] = np.nan
        one = self.follow(1.0, a, P=P)[0]
        self.score1 = one
        best = None
        for true in range(4, 41, 2):
            r = self.fl.poles / true
            if true != self.fl.poles and 0.6 <= r <= 1.7:
                s = self.follow(r, a, P=P)[0]
                if s is not None and (best is None or s > best[0]):
                    best = (s, true, r)
        if one is not None and best and best[0] >= 6 and one < 2.5 and best[0] - one >= 5:
            self.wrong = (best[1], best[0], one)
            for v in (self.m, self.lo, self.hi, self.fl.f1):
                v *= best[2]
            self.spread *= best[2]
            self.score1 = best[0]

    def mask(self):
        """The spectra without the place where each motor turns in each window: what is left does not come from an unbalanced motor or propeller."""
        self.Q = {k: v.copy() for k, v in self.P.items()}
        if self.m is None:
            return
        for w in range(len(self.win)):
            for m in range(self.m.shape[1]):
                a, b = self.lo[w, m] * 0.95 - 3, self.hi[w, m] * 1.05 + 3
                hide = (self.f > a) & (self.f < b)
                if b > self.fl.nyq:
                    for r in self.fl.folds:
                        hide |= np.abs(self.f - fold(self.m[w, m], r)) < 6 + 0.05 * self.m[w, m]
                for v in self.Q.values():
                    v[w, hide] = np.nan

    def which_motor(self):
        """Size of k x rotation for each motor: a least squares fit of the angle of all motors at once, so that motors close to each other are told apart.
        The samples are taken at their real times, so it also works for a line above the highest visible frequency."""
        F = self.fl
        if F.f1 is None:
            return
        n = len(F.f1)
        dt = np.diff(F.t)
        turn = 2 * np.pi * np.c_[np.zeros(n), np.cumsum((F.f1[:, 1:] + F.f1[:, :-1]) / 2 * dt, 1)]
        for k in (1, 2, 3):
            for a in (0, 1):
                res = []
                for T, apart in ((0.25, 2), (0.5, 3)):
                    size, amp = int(T * F.x.rate), []
                    starts = [s for w in self.win[::2] for s in range(w[2], w[3] - size + 1, size)]
                    for s in starts[::max(1, len(starts) // 500)]:
                        z = s + size
                        v = np.sort(F.f1[:, s:z].mean(1)) * k
                        if np.diff(v).min() < apart:
                            continue
                        p = k * turn[:, s:z]
                        A = np.c_[np.cos(p).T, np.sin(p).T, np.ones(size), F.t[s:z] - F.t[s]]
                        c = np.linalg.lstsq(A, F.raw[a][s:z], rcond=None)[0]
                        amp.append(np.hypot(c[:n], c[n:2 * n]))
                    res.append((np.median(amp, 0), len(amp)) if len(amp) >= 8 else None)
                self.motors.append((k, a, res))

    # ---- lines that do not turn with a motor
    def find(self, a):
        f, Q = self.f, self.Q[f'r{a}']
        seen = (~np.isnan(Q)).sum(0)
        enough = seen >= max(4, 0.15 * len(Q))
        M = np.full(len(f), np.nan)
        M[enough] = np.nanmean(Q[:, enough], 0)
        self.__dict__.setdefault('free', {})[a] = M
        got = []
        for i in np.flatnonzero((f >= 30) & (f < f[-1] - 5) & enough):
            near = M[max(0, i - 4):i + 5]
            if np.isnan(near).any() or M[i] < near.max():          # beside a hidden place the edge of a motor line looks like a peak
                continue
            h = height(f, M, i)
            if h >= 10:
                got.append((h, i))
        for h, i in sorted(got, reverse=True)[:4]:
            self.lines.append(self.judge(a, i, h))

    def judge(self, a, i, h):
        f, f0, X, Q = self.f, self.f[i], self.X, self.Q[f'r{a}']
        near = (f > f0 - 5) & (f < f0 + 5)
        level = np.sqrt(np.nansum(Q[:, near], 1) * f[1])
        L = {'axis': a, 'hz': float(f0), 'db': h, 'rms': float(np.sqrt((level ** 2).mean())), 'median': float(np.median(level)), 'max': float(level.max()), 'when': float(self.at[int(level.argmax())])}
        r = X[f'r{a}'][:, i]

        def coherence(keys):
            return max((float(abs((X[k][:, i] * r.conj()).mean()) ** 2 / ((abs(X[k][:, i]) ** 2).mean() * (abs(r) ** 2).mean() + 1e-12)) for k in keys), default=None)
        L['cE'], L['cA'] = coherence(self.E), coherence([k for k in X if k[0] == 'a'])
        # where is the line in each window in which it stands out?
        wide = np.flatnonzero((f > f0 * 0.86) & (f < f0 * 1.14))
        P, at, which = self.P[f'r{a}'], [], []
        for w in range(len(P)):
            q = np.where(np.isnan(Q[w, wide]), 0, P[w, wide])
            if np.count_nonzero(q) > 5 and q.max() > 10 * np.median(q[q > 0]):
                at.append(f[wide[int(q.argmax())]])
                which.append(w)
        L['share'] = float(np.mean(np.abs(np.array(at) - f0) < max(3, 0.03 * f0)) * len(at) / len(P)) if at else 0.0
        L['kind'] = 'fixed'
        if len(at) >= 5 and self.m is not None:
            at, best = np.array(at), None
            for k in (2, 3, 4):
                for m in range(self.m.shape[1]):
                    v = k * self.m[which, m]
                    for r_ in ([None] if v.max() < self.fl.nyq else self.fl.folds):
                        q = fold(v, r_) if r_ else v
                        off = float(np.median(np.abs(at - q)))
                        if best is None or off < best[0]:
                            best = (off, k, m, r_, float(np.percentile(q, 90) - np.percentile(q, 10)))
            stay = float(np.median(np.abs(at - np.median(at))))
            if best[0] <= 2.5 and best[4] >= 6 and best[0] < 0.6 * stay + 0.3:
                L['kind'] = 'fold' if best[3] else 'order'
            elif best[0] <= 2.5 and best[4] < 6:
                L['kind'] = 'unclear'
            L['order'] = best
        elif self.m is None:
            L['kind'] = 'no rpm'
        # one knock alone would look coherent, so the line must be there in a good part of the flight
        if L['kind'] not in ('fold', 'order') and L['share'] >= STEADY and h >= OSC_DB and L['rms'] >= LINE_RMS and (L['cE'] or 0) >= OSC_E and (L['cA'] or 0) >= OSC_A:
            L['kind'] = 'oscillation'
        # uneven logging steps leave weak copies of a strong line, whole steps of the logging pattern away from it or from its mirror image at the log rate
        s, x = f[int(np.argmax(np.where(f > 30, self.P[f'r{a}'].mean(0), 0)))], self.fl.x
        G = 1 / x.loop / x.every
        copy = any(n > 0.5 and abs(n - round(n)) < 1.5 * f[1] / G for n in (abs(f0 - s) / G, (f0 + s) / G))
        L['ghost'] = not x.even and copy and abs(f0 - s) > 5 and min(abs(f0 - s), abs(x.rate - f0 - s)) < 4.5 * G and L['rms'] < 0.25 * band(f, self.P[f'r{a}'].mean(0), s - 8, s + 8)
        L['beside'] = self.m is not None and bool((np.abs(self.m / f0 - 1) < 0.16).any(1).mean() > 0.3)
        L['big'] = h >= LINE_DB and L['rms'] >= LINE_RMS
        return L

    def found(self):
        """[(line, is it a finding, text)], the important ones first. The same frequency on several axes counts once."""
        out = []
        for L in sorted(self.lines, key=lambda q: (q['kind'] != 'oscillation', not q['big'], -q['rms'])):
            find, text = tell(L, self.spread if self.m is not None else None)
            if (find or L['db'] >= 12) and not any(abs(L['hz'] - o['hz']) < 4 for o, *_ in out):
                other = [f'{AXES[o["axis"]]} {o["rms"]:.1f}' for o in self.lines if o is not L and abs(o['hz'] - L['hz']) < 4 and o['axis'] != L['axis']]
                out.append((L, find, text + (f' Also on {", ".join(other)}.' if other else '')))
        return out

    # ---- short events
    def find_bursts(self):
        F, f = self.fl, self.f
        # take-off too, which the average leaves out
        keep = F.start, F.stop
        F.start, F.stop = 0.0, 1.0        # `windows` then leaves nothing out
        n, win = F.windows(0.5)
        F.start, F.stop = keep
        f, X = F.spectra({f'r{i}': F.raw[i] for i in range(3)}, n, win)
        self.wash = []
        rows = []
        for w, (_, _, j, k) in enumerate(win):
            free = (f >= 30) & (f <= min(250, 0.9 * F.nyq))
            low = (f >= 20) & (f <= 100)
            if F.f1 is not None:
                for v in F.f1:
                    a, b = np.percentile(v[j:k], (2, 98))
                    hide = (f > a * 0.93 - 4) & (f < b * 1.07 + 4)
                    if b * 1.07 + 4 > F.nyq:          # a motor faster than the log can show stands at its folded place
                        for r in F.folds:
                            q = fold(v[j:k], r)
                            hide |= (f > q.min() - 8) & (f < q.max() + 8)
                    free &= ~hide
                    low &= ~hide
            for a in (0, 1):
                P = np.abs(X[f'r{a}'][w]) ** 2
                if free.sum() < 12:
                    continue
                i = int(np.argmax(np.where(free, P, 0)))
                near = (np.abs(f - f[i]) <= 8) & free
                rms, share = math.sqrt(P[near].sum() * f[1]), P[near].sum() / max(P[free].sum(), 1e-12)
                if rms >= 8 and share >= 0.55 and rms > 0.25 * math.sqrt(P.sum() * f[1]) and P[i] > 30 * np.median(P[free]) and f[i] > 35:
                    rows.append((F.t[j], F.t[k - 1], a, float(f[i]), rms))
                elif low.sum() > 12:
                    top = f[int(np.argmax(np.where(low, P, 0)))]
                    v, top = math.sqrt(P[low].sum() * f[1]), P[(np.abs(f - top) <= 8) & low].sum() / max(P[low].sum(), 1e-12)
                    self.wash.append((v, F.t[j], a, top))
        for a in (0, 1):
            for r in [r for r in rows if r[2] == a]:
                b = next((b for b in self.bursts if b['axis'] == a and r[0] <= b['to'] + 0.3 and abs(r[3] / b['hz'] - 1) < 0.12), None)
                if b:
                    b['to'] = r[1]
                    if r[4] > b['rms']:
                        b['rms'], b['hz'] = r[4], r[3]
                else:
                    self.bursts.append({'axis': a, 'from': r[0], 'to': r[1], 'hz': r[3], 'rms': r[4]})
        for b in self.bursts:
            b['why'] = '' if F.stop - F.start < 6 else 'take-off' if b['from'] < F.start + 3 and b['to'] < F.start + 5 else 'landing' if b['from'] > F.stop - 1.5 else ''


def head(F):
    x = F.x
    print(f'log {x.number}' + (f' of the {x.count} in this file (see all with bbl.py list, choose with --log)' if x.count > 1 else '') + f': {x.fw}, {x.length:.1f} s, motors turn for {F.fly.sum() / x.rate:.1f} s')
    print(f'logged {x.rate:.1f} times a second (measured): vibration is visible up to {F.nyq:.0f} Hz. Anything faster is folded down and appears at a wrong, lower frequency')
    if F.f1 is not None and F.fly.any():
        a, b = np.percentile(F.f1.mean(0)[F.fly], (5, 95))
        print(f'the motors turn at {a:.0f} to {b:.0f} Hz (motor_poles {F.poles})' + (f'; twice that is above the visible range: for 2x and 3x log faster' if 2 * a > F.nyq else ''))
    bad = 0
    say = [*x.problems]
    if not F.has_raw:
        say.append('gyroUnfilt was not logged: only the gyro AFTER the filters can be seen, so lines that the filters remove are invisible here')
    if F.f1 is None:
        say.append('no motor speeds in the log (bidirectional DShot off, or no answer from the ESCs): a line cannot be tied to a motor, and the RPM filter cannot work')
    if F.dead:
        say.append(f'no speed at all from motor {", ".join(str(i + 1) for i in F.dead)}')
    if x.version[:2] not in READ:
        print(f'  note: the source of this firmware version was not read for this script. Read were 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2')
    if LEAST <= F.nyq < SLOW:
        say.append(f'logged too slowly to call this quad clean: most lines of motors and frame are above {F.nyq:.0f} Hz or folded. Log 1600 times a second or more')
    for p in say:
        print('! ' + p)
        bad += 1
    if F.chirp:
        print(f'  {F.chirp:.0f} s of chirp sweep are left out')
    return bad


def motor_name(i, n=4):
    return f'motor {i + 1}' + (f' ({PLACE[i]} in the default motor order)' if n == 4 else '')


def tell(L, spread=None):
    """One found line in words. Returns (is it a finding, text)."""
    where = f'{L["hz"]:.0f} Hz on {AXES[L["axis"]]}: {L["rms"]:.1f} deg/s rms (at most {L["max"]:.0f}, at {L["when"]:.0f} s), {L["db"]:.0f} dB above its surroundings'
    c = ', '.join(f'{v:.2f} with {n}' for v, n in ((L['cE'], 'the motor speeds'), (L['cA'], 'the accelerometer')) if v is not None)
    if L['ghost']:
        return False, f'PROBABLY NOT REAL, {where}. A copy that the uneven logging steps leave beside a much stronger line.'
    if L['kind'] == 'oscillation':
        return True, f'SUSTAINED OSCILLATION, {where}; coherence {c}.\n    The quad really shakes there and the motors follow. Loose part, soft mount and control loop look the same in one log, and it is often both. Look at the hardware first.'
    if L['kind'] in ('fold', 'order'):
        _, k, m, r, spread = L['order']
        return L['big'], f'MOTOR HARMONIC, {where}. It moves like {k} x the speed of motor {m + 1}' + (f', folded down from {k} x: it is not a frame resonance.' if r else '.')
    if L['kind'] == 'unclear':
        return L['big'], f'UNDECIDED, {where}. It could be {L["order"][1]} x a motor speed' + (' folded down' if L['order'][3] else '') + ': the motor speed changed too little to tell. Fly with slow throttle ramps, log faster.'
    if L['kind'] == 'no rpm':
        return L['big'], f'UNDECIDED, {where}. Without motor speeds it can be a motor or the frame.'
    if L['share'] < STEADY:
        return False, f'UNDECIDED, {where}. It is there only at moments ({L["share"] * 100:.0f} % of the windows): see the bursts below.'
    if L['beside']:
        return L['big'], f'UNDECIDED, {where}. It stands right beside the line of the motors and can be its edge.'
    if spread is not None and spread < 6:
        return L['big'], f'UNDECIDED, {where}. The motor speed hardly changed ({spread:.0f} Hz), so it is not shown that the line stays when they do.'
    miss = 'the motor speeds or the accelerometer were not logged, so the test for an oscillation is not complete' if L['cE'] is None or L['cA'] is None else f'coherence {c}'
    return L['big'], f'FIXED LINE, {where}. It stays while the motors change speed: a part that rings, not a motor. {miss}.'


def report(N):
    """Prints what was found. Returns the number of findings."""
    F, bad = N.fl, 0
    if not N.ok:
        print('! ' + N.why)
        return 1
    print(f'{len(N.win)} windows of {N.T} s' + (' without take-off and landing' if F.stop - F.start > 12 else '') + (', a very short log: repeat the flight' if len(N.win) < 9 else ', a short log: less sure' if N.T < 1 or len(N.win) < 20 else ''))
    if N.wrong:
        true, got, one = N.wrong
        print(f'! WRONG motor_poles: the vibration of the motors stands at {F.poles / true:.3f} x the logged speed ({got:.0f} dB there, {one:.0f} dB at 1.000 x). That fits {true} magnets, not {F.poles}.'
              f' The RPM filter works at the wrong frequencies. Count the magnets in the bell. Below, {true} is used.')
        bad += 1
    elif N.score1 is None and F.f1 is not None:
        print('  motor_poles: cannot tell, the motor speed changes too little')
    print('\nnoise in deg/s rms, before -> after the filters')
    use = [b for b in BANDS if b[0] < F.nyq * 0.95]
    print('  Hz     ' + ''.join(f'{f"{a}-{min(b, F.nyq):.0f}":>16}' for a, b in use))
    for a in range(3):
        r, g = N.P[f'r{a}'].mean(0), N.P.get(f'f{a}')
        cell = [(f'{band(N.f, r, *b):.1f}' if F.has_raw else '?') + ' -> ' + (f'{band(N.f, g.mean(0), *b):.1f}' if g is not None else '?') for b in use]
        print(f'  {AXES[a]:7}' + ''.join(f'{c:>16}' for c in cell))
    print('\nmotors')
    if F.f1 is None:
        print('  cannot tell: no motor speeds')
    n, told = 0 if F.f1 is None else len(F.f1), set()
    for k in (1, 2, 3):
        rows = [r for r in N.motors if r[0] == k]
        fits = [(r[2][0][0].max(), r) for r in rows if r[2][0] and r[2][1]]
        if not fits:
            if k == 1 and n:
                print('  1x of each motor: cannot tell, the motors turned at nearly the same speed all the time, or the log is too short')
            continue
        for top, (_, a, (s, l)) in sorted(fits, key=lambda q: -q[0])[:2 if k == 1 else 1]:
            i, second = int(s[0].argmax()), np.sort(s[0])[-2]
            swing = any(L['kind'] == 'oscillation' for L in N.lines)
            alone = s[0][i] >= MOTOR_RATIO * second and l[0][i] >= MOTOR_RATIO * np.sort(l[0])[-2] and int(l[0].argmax()) == i and s[0][i] >= MOTOR_SIZE
            if k > 1 and not alone:
                continue
            print(('! ' if alone and not swing and (k, i) not in told else '  ') + f'{k}x on {AXES[a]}, size for motor 1 to {n}: {" / ".join(f"{v:.0f}" for v in s[0])} deg/s ({s[1]} windows of 0.25 s)')
            if alone and swing:
                print(f'    {motor_name(i, n)} is the biggest, but the oscillation below makes all motor speeds swing: cure that first, then look again')
            elif alone and (k, i) not in told:
                told.add((k, i))
                bad += 1
                print(f'    {motor_name(i, n)} STANDS OUT, {s[0][i] / max(second, 0.1):.1f} times the next one: propeller nicked, bent or unbalanced, hair on the shaft, bent shaft or bell. The log cannot tell which.'
                      '\n    Swap that propeller with one of a motor that turns THE SAME WAY (on most quads the diagonal one): if the line moves with it, it is the propeller.')
    print('\nlines that do not turn with a motor')
    count = 0
    for L, find, text in N.found():
        if find or count < 3:
            print(('! ' if find else '  weak, only to compare with later logs: ') + text)
            count, bad = count + 1, bad + find
    if not count:
        print('  none found')
    hidden = N.f[np.isnan(N.free[0]) & (N.f >= 30)] if F.f1 is not None else []
    print(f'  searched from 30 to {N.f[-1] - 5:.0f} Hz. Slower shaking is movement, wind or the PID loop' + (
        f'. Between {hidden[0]:.0f} and {hidden[-1]:.0f} Hz the motors hide other lines for most of the time: nothing can be said about these there' if len(hidden) else ''))
    known = [L['hz'] for L in N.lines if L['big'] and L['share'] >= STEADY]          # these have been told already
    loose = [b for b in N.bursts if not any(abs(b['hz'] / k - 1) < 0.12 for k in known)]
    total = sum(b['to'] - b['from'] for b in loose if not b['why'])
    short = F.stop - F.start < 6
    big = total >= (0.8 if short else max(3, 0.05 * (F.stop - F.start)))
    if N.bursts:
        print('\nbursts of one frequency')
        for b in sorted(N.bursts, key=lambda b: -b['rms'])[:8]:
            print(f'  {b["from"]:6.1f} to {b["to"]:6.1f} s: {b["hz"]:.0f} Hz on {AXES[b["axis"]]}, {b["rms"]:.0f} deg/s rms' + (f' ({b["why"]}: contact with the ground rings like this, no fault by itself)' if b['why'] and not any(abs(b['hz'] / k - 1) < 0.12 for k in known) else ''))
        if len(N.bursts) > 8:
            print(f'  and {len(N.bursts) - 8} smaller ones')
        if big:
            print(f'! {total:.1f} s of bursts outside take-off and landing: UNDECIDED. ' + ('The log is too short to tell a real oscillation from the ring of a take-off or a knock. Fly 20 s or more.' if short else 'A knock rings once; a loose part or a loop at its limit comes back. Look at these times.'))
            bad += 1
        elif total:
            print('  short and rare: a knock rings like this. Not a fault by itself')
    w = sorted((q for q in N.wash if q[3] < 0.35), reverse=True)
    if w:
        print(f'\nbroad shaking between 20 and 100 Hz without a single line: typically {np.median([q[0] for q in w]):.1f} deg/s, at worst {w[0][0]:.0f} at {w[0][1]:.1f} s on {AXES[w[0][2]]}.'
              '\n  That is prop wash, wind, a knock or hard stick moves. A filter does not cure it')
    return bad


# ---- the filter chain. Formulas from the documented filter types, checked against the firmware sources 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2
TYPES = ('PT1', 'BIQUAD', 'PT2', 'PT3')
WIDER = {0: 1.0, 1: 1.0, 2: 1 / math.sqrt(math.sqrt(2) - 1), 3: 1 / math.sqrt(2 ** (1 / 3) - 1)}
T_ = 'type'
# CLI name: (key in the log, place in its list, lowest, highest)
NAMES = {'gyro_lpf1_type': ('gyro_lpf1_type', 0, T_, 0), 'gyro_lpf1_static_hz': ('gyro_lpf1_static_hz', 0, 0, 1000), 'gyro_lpf1_dyn_min_hz': ('gyro_lpf1_dyn_hz', 0, 0, 1000),
         'gyro_lpf1_dyn_max_hz': ('gyro_lpf1_dyn_hz', 1, 0, 1000), 'gyro_lpf1_dyn_expo': ('gyro_lpf1_dyn_expo', 0, 0, 10), 'gyro_lpf2_type': ('gyro_lpf2_type', 0, T_, 0),
         'gyro_lpf2_static_hz': ('gyro_lpf2_static_hz', 0, 0, 1000), 'gyro_notch1_hz': ('gyro_notch_hz', 0, 0, 1000), 'gyro_notch2_hz': ('gyro_notch_hz', 1, 0, 1000),
         'gyro_notch1_cutoff': ('gyro_notch_cutoff', 0, 0, 1000), 'gyro_notch2_cutoff': ('gyro_notch_cutoff', 1, 0, 1000), 'dyn_notch_count': ('dyn_notch_count', 0, 0, 7),
         'dyn_notch_q': ('dyn_notch_q', 0, 1, 1000), 'dyn_notch_min_hz': ('dyn_notch_min_hz', 0, 20, 250), 'dyn_notch_max_hz': ('dyn_notch_max_hz', 0, 200, 1000),
         'rpm_filter_harmonics': ('rpm_filter_harmonics', 0, 0, 3), 'rpm_filter_weights': ('rpm_filter_weights', None, 0, 100), 'rpm_filter_q': ('rpm_filter_q', 0, 250, 3000),
         'rpm_filter_min_hz': ('rpm_filter_min_hz', 0, 30, 200), 'rpm_filter_fade_range_hz': ('rpm_filter_fade_range_hz', 0, 0, 1000), 'dshot_bidir': ('dshot_bidir', 0, 'onoff', 0),
         'motor_poles': ('motor_poles', 0, 4, 255), 'dterm_lpf1_type': ('dterm_lpf1_type', 0, T_, 0), 'dterm_lpf1_static_hz': ('dterm_lpf1_static_hz', 0, 0, 1000),
         'dterm_lpf1_dyn_min_hz': ('dterm_lpf1_dyn_hz', 0, 0, 1000), 'dterm_lpf1_dyn_max_hz': ('dterm_lpf1_dyn_hz', 1, 0, 1000), 'dterm_lpf1_dyn_expo': ('dterm_lpf1_dyn_expo', 0, 0, 10),
         'dterm_lpf2_type': ('dterm_lpf2_type', 0, T_, 0), 'dterm_lpf2_static_hz': ('dterm_lpf2_static_hz', 0, 0, 1000), 'dterm_notch_hz': ('dterm_notch_hz', 0, 0, 1000),
         'dterm_notch_cutoff': ('dterm_notch_cutoff', 0, 0, 1000), 'simplified_gyro_filter': ('simplified_gyro_filter', 0, 'onoff', 0),
         'simplified_dterm_filter': ('simplified_dterm_filter', 0, 'onoff', 0), 'simplified_gyro_filter_multiplier': ('simplified_gyro_filter_multiplier', 0, 10, 200),
         'simplified_dterm_filter_multiplier': ('simplified_dterm_filter_multiplier', 0, 10, 200)}
NEED = {'gyro_lpf1_type': 1, 'gyro_lpf1_static_hz': 1, 'gyro_lpf1_dyn_hz': 2, 'gyro_lpf1_dyn_expo': 1, 'gyro_lpf2_type': 1, 'gyro_lpf2_static_hz': 1, 'gyro_notch_hz': 2, 'gyro_notch_cutoff': 2,
        'dyn_notch_count': 1, 'dyn_notch_q': 1, 'dyn_notch_min_hz': 1, 'dyn_notch_max_hz': 1, 'dterm_lpf1_type': 1, 'dterm_lpf1_static_hz': 1, 'dterm_lpf1_dyn_hz': 2, 'dterm_lpf1_dyn_expo': 1,
        'dterm_lpf2_type': 1, 'dterm_lpf2_static_hz': 1, 'dterm_notch_hz': 1, 'dterm_notch_cutoff': 1, 'looptime': 1, 'pid_process_denom': 1}


def pt(f, fc, fs, n=1, corrected=True):
    w = 2 * math.pi * fc * (WIDER[n] if corrected else 1) / fs
    k = w / (w + 1)
    return [k / (1 - (1 - k) * cmath.exp(-2j * math.pi * f / fs))] * n


def biquad(f, fc, fs):
    s = 1j * math.tan(math.pi * f / fs) / math.tan(math.pi * fc / fs)
    return [1 / (s * s + math.sqrt(2) * s + 1)]


def notch(f, f0, q, fs, weight=1.0):
    s = 1j * math.tan(math.pi * f / fs) / math.tan(math.pi * f0 / fs)
    return [1 - weight * (s / q) / (s * s + s / q + 1)]


def rpm_weight(f0, low, fade, percent):
    """Depth of one RPM notch, f0 already held above `low`. With a fade range of 0 the notch stays at full depth, also when it is parked at `low`."""
    return (min(1.0, (f0 - low) / fade) if fade else 1.0) * percent / 100


def cut_at(throttle, low, high, expo):
    t = min(1, max(0, throttle))
    return low + (high - low) * (t * (1 - t) * expo / 10 + t) if expo > 0 else max(1.5 * t * (1 - t * t / 3) * high, low)


class Chain:
    """The filters of the firmware with the settings `c` (keys of the log)."""

    def __init__(self, c, x, motors, throttle, rpm_ok):
        self.c, self.x, self.motors, self.throttle = c, x, motors, throttle
        self.v = x.version[:2]
        self.one = lambda k, d=0: (c.get(k) or [d])[0]
        self.denom = max(1, self.one('pid_process_denom', 1))
        self.fp = 1 / x.loop
        self.fg = self.fp * self.denom
        nominal = 1e6 / (self.one('looptime') * self.denom) if self.one('looptime') else self.fp
        self.slow_loop = nominal < 1990
        self.bug_2k = self.v == (2026, 6) and abs(nominal - 2000) < 10          # the comparison in 2026.6 misses exactly 2 kHz
        self.dyn_on = self.one('dyn_notch_count') > 0 and not self.slow_loop and not self.bug_2k
        self.weights = any((c.get('rpm_filter_weights') or [100] * 3)[:self.one('rpm_filter_harmonics')])
        self.rpm_on = bool(self.one('dshot_bidir')) and self.one('rpm_filter_harmonics') > 0 and self.weights and rpm_ok
        # the search of the dynamic notch: 72 samples at a reduced rate
        half = nominal / 2
        n = max(1, int((half - (2e-4 if self.v == (2026, 6) else 0)) / max(1, self.one('dyn_notch_max_hz', 600)) + (0 if self.v == (2026, 6) else 1e-6)))
        self.bin = nominal / n / 72
        self.first, self.last = max(1, round(self.one('dyn_notch_min_hz', 100) / self.bin)), min(35, round(self.one('dyn_notch_max_hz', 600) / self.bin))

    def limit(self, fs):
        return fs / 2 * (0.95 if self.v >= (2026, 6) else 1)

    def low(self, f, kind, fc, fs, corrected=True):
        if fc <= 0:
            return []
        if kind == 1:
            return biquad(f, fc, fs) if fc < self.limit(fs) else []
        return pt(f, fc, fs, {0: 1, 2: 2, 3: 3}[kind], corrected)

    def lpf1(self, which):
        """(cutoff now, dynamic?) of a first low-pass. Off only if both the static and the lowest dynamic value are 0."""
        lo, hi = (self.c.get(f'{which}_lpf1_dyn_hz') or [0, 0])[:2]
        if lo > 0 and lo <= hi:
            return cut_at(self.throttle, lo, hi, self.one(f'{which}_lpf1_dyn_expo', 5)), True
        return self.one(f'{which}_lpf1_static_hz'), False

    def static(self, f, f0, edge):
        lim = self.limit(self.fp)
        if not f0 or not edge or edge >= f0 or f0 > lim <= edge:
            return []
        f0 = min(f0, lim)
        return notch(f, f0, f0 * edge / (f0 * f0 - edge * edge), self.fp)

    def rpm(self, f):
        out = []
        if self.rpm_on:
            low, w = self.one('rpm_filter_min_hz', 100), self.c.get('rpm_filter_weights') or [100] * 3
            for m in self.motors:
                for k in range(self.one('rpm_filter_harmonics')):
                    f0 = min(max((k + 1) * m, low), 0.48 * self.fp)
                    if k < len(w) and w[k]:
                        out += notch(f, f0, self.one('rpm_filter_q', 500) / 100, self.fp, rpm_weight(f0, low, self.one('rpm_filter_fade_range_hz', 50), w[k]))
        return out

    def gyro(self, f, dyn=()):
        out = self.gyro_low(f) + self.rpm(f)
        for f0, edge in zip(self.c.get('gyro_notch_hz') or [], self.c.get('gyro_notch_cutoff') or []):
            out += self.static(f, f0, edge)
        for f0 in dyn:
            out += notch(f, f0, self.one('dyn_notch_q', 300) / 100, self.fp)
        return out

    def gyro_low(self, f):
        old = self.v >= (2025, 12)          # up to 4.5 the static PT2 and PT3 of the gyro really cut lower than their number says
        two = self.low(f, self.one('gyro_lpf2_type'), self.one('gyro_lpf2_static_hz'), self.fg, old)
        if not two and self.denom > 1:      # without a second low-pass the samples of one PID loop are averaged
            z = cmath.exp(-2j * math.pi * f / self.fg)
            two = [sum(z ** i for i in range(self.denom)) / self.denom]
        fc, moving = self.lpf1('gyro')
        return two + self.low(f, self.one('gyro_lpf1_type'), fc, self.fp, old or moving)

    def dterm(self, f):
        return self.static(f, self.one('dterm_notch_hz'), self.one('dterm_notch_cutoff')) + self.d_low(f) + [cmath.exp(-1j * math.pi * f / self.fp)]     # the difference of two samples is half a loop late

    def d_low(self, f):
        first = [] if self.d_bug() or self.d_static_bug() else self.low(f, self.one('dterm_lpf1_type'), self.lpf1('dterm')[0], self.fp)
        return first + self.low(f, self.one('dterm_lpf2_type'), self.one('dterm_lpf2_static_hz'), self.fp)

    def d_bug(self):
        return self.v < (2026, 6) and self.one('dterm_lpf2_type') == 1 and self.one('dterm_lpf2_static_hz') >= 0.999 * self.fp / 2

    def d_static_bug(self):
        """Before 2026.6 a BIQUAD asks the static value whether it may work, also when the dynamic one is used."""
        return self.v < (2026, 6) and self.one('dterm_lpf1_type') == 1 and self.one('dterm_lpf1_static_hz') >= 0.999 * self.fp / 2 and self.lpf1('dterm')[1]

    def full(self):
        """The same filters at full throttle, where the moving low-passes are widest open."""
        return Chain(self.c, self.x, self.motors, 1.0, self.rpm_on)

    def late(self, f=50):
        """Delay in ms at f: gyro filters, the same with every dynamic notch at its lowest place, gyro and D filters."""
        worst = [self.lowest()] * self.one('dyn_notch_count') if self.dyn_on else []
        return total(f, self.gyro(f))[1], total(f, self.gyro(f, worst))[1], total(f, self.gyro(f) + self.dterm(f))[1]

    def d_parts(self):
        n = lambda kind: {0: 1, 1: 2, 2: 2, 3: 3}[kind]
        return (n(self.one('dterm_lpf1_type')) if self.lpf1('dterm')[0] > 0 and not self.d_bug() and not self.d_static_bug() else 0) + (n(self.one('dterm_lpf2_type')) if self.low(50, self.one('dterm_lpf2_type'), self.one('dterm_lpf2_static_hz'), self.fp) else 0)

    def reach(self, f):
        """Can a dynamic notch settle on a line at f?"""
        return self.dyn_on and self.first + 1 <= round(f / self.bin) <= self.last - 1

    def lowest(self):
        return max(self.one('dyn_notch_min_hz', 100), (self.first + 0.5) * self.bin)


def total(f, hs):
    """dB, and delay in ms. The angles are added filter by filter, so nothing wraps."""
    return min(-0.0001, sum(20 * math.log10(max(abs(h), 1e-6)) for h in hs)) + 0.0001, -sum(cmath.phase(h) for h in hs) / (2 * math.pi * f) * 1000


# ms at 50 Hz that are no tune any more: gyro filters, gyro and D filters, what the dynamic notches can add. Strong but sensible settings stay below (gyro low-passes at 100 and 125 Hz: 3.8 and 6.2)
LATE_G, LATE_D, LATE_N = 4.5, 6.5, 3.5


def settings(x):
    """The filter settings in the log, or a stop with the names that are missing."""
    keys = {k for k, *_ in NAMES.values()} | set(NEED)
    c = {k: x.ints(k) for k in keys if x.ints(k) is not None}
    miss = sorted(k for k, n in NEED.items() if len(c.get(k, [])) < n)
    if miss:
        stop(f'the log does not name these filter settings, so the filters cannot be calculated: {", ".join(miss)}')
    return c


def change(c, sets, x):
    """The settings with the values of --set. Returns (settings, CLI names that change, remarks)."""
    c, done, say = {k: list(v) for k, v in c.items()}, [], []
    for s in sets:
        k, eq, v = (q.strip() for q in s.partition('='))
        if not eq or k not in NAMES:
            stop(f'--set {s}: ' + (f'{k} is not a filter setting that this script knows. Known: {", ".join(NAMES)}' if eq else 'write name=value'))
        key, i, lo, hi = NAMES[k]
        hi = 5 if k == 'dyn_notch_count' and x.version < (2025, 12) else hi
        try:
            if lo == T_:
                new = [TYPES.index(v.upper())]
            elif lo == 'onoff':
                new = [('OFF', 'ON').index(v.upper())]
            else:
                new = [int(q) for q in v.split(',')]
        except ValueError:
            stop(f'--set {s}: {v} is no value for {k}' + (f'. Possible: {", ".join(TYPES)}' if lo == T_ else ''))
        if isinstance(lo, int) and any(not lo <= q <= hi for q in new) or len(new) != (3 if i is None else 1):
            stop(f'--set {s}: allowed is ' + (f'three numbers from {lo} to {hi}, such as 100,0,80' if i is None else f'one number from {lo} to {hi}' if isinstance(lo, int) else 'one value'))
        if key not in c:
            stop(f'--set {s}: {key} is not in this log')
        before = list(c[key])
        c[key] = new if i is None else [new[0] if j == i else q for j, q in enumerate(c[key])]
        if c[key] != before:
            done.append(k)
    for part, first, second, m in (('gyro', (250, 500, 250), 500, 'simplified_gyro_filter'), ('dterm', (75, 150, 75), 150, 'simplified_dterm_filter')):
        if m + '_multiplier' in done:
            q = c[m + '_multiplier'][0]
            if not (c.get(m) or [0])[0]:
                say.append(f'{m} is OFF: its multiplier does nothing')
                continue
            a, b = c[f'{part}_lpf1_dyn_hz']
            c[f'{part}_lpf1_dyn_hz'] = [first[0] * q // 100, first[1] * q // 100] if a else [a, b]
            for key, base in ((f'{part}_lpf1_static_hz', first[2]), (f'{part}_lpf2_static_hz', second)):
                c[key] = [base * q // 100] if c[key][0] else [0]
            say.append(f'{m}_multiplier alone changes nothing. It counts after `simplified_tuning apply`, which also rewrites the PID values of every profile whose PID sliders are on. Raw values with the slider OFF are safer. Calculated here: {part} low-passes at {q} %')
    return c, done, say


def through(ch, low):
    """How much even noise from 100 to 800 Hz comes through these filters into D. D is a difference, so noise counts in proportion to its frequency."""
    return math.sqrt(sum((f * abs(np.prod(low(f)))) ** 2 for f in range(100, int(min(800, 0.45 * ch.fp)) + 1, 25)))


def dangers(ch, N):
    """Sentences about settings that are dangerous or do not do what they seem to."""
    c, one, out = ch.c, ch.one, []
    add = out.append
    if ch.d_parts() == 0:
        add('NO LOW-PASS ON D: never. Motors can burn, and the quad can fly away when it is armed')
    elif ch.d_parts() == 1:
        add('only one PT1 low-pass on D. The least is two PT1 or one of second order (BIQUAD, PT2): motors get hot')
    more, where = max((through(c, c.d_low) / through(c, lambda f: pt(f, cut_at(c.throttle, 82, 165, 5), c.fp) + pt(f, 165, c.fp)), t) for c, t in ((ch, ''), (ch.full(), ' at full throttle')))
    wide = ch.d_parts() > 1 and more > 1.15
    if wide:
        add(f'the D low-passes are wider open than in any official preset{where}: {more:.1f} times as much noise between 100 and 800 Hz passes as with the most open one. The motors get hot and can burn')
    if ch.d_bug():
        add('dterm_lpf2 is a BIQUAD at or above half the PID rate: before 2026.6 the firmware then switches dterm_lpf1 off instead')
    if ch.d_static_bug():
        add(f'dterm_lpf1 is OFF: before 2026.6 a BIQUAD there works only if dterm_lpf1_static_hz ({one("dterm_lpf1_static_hz")}) is below half the PID rate, also when the dynamic values are used')
    g, worst, gd = ch.late()
    if g > LATE_G or gd > LATE_D:
        add(f'far too much delay at 50 Hz: gyro {g:.1f} ms, gyro and D {gd:.1f} ms. Usual is about 1 and 3 to 4. The quad can swing or be impossible to control right at take-off: do not fly this')
    if worst - g > LATE_N:
        add(f'the dynamic notches can cost {worst - g:.1f} ms more at 50 Hz when they stand at their lowest place, usual is about 1: fewer of them, or a higher Q')
    g1, g2 = ch.lpf1('gyro')[0] > 0, bool(ch.low(50, one('gyro_lpf2_type'), one('gyro_lpf2_static_hz'), ch.fg))
    if not ch.rpm_on:
        gone = [k for k in ('dshot_bidir', 'rpm_filter_harmonics') if k not in c]
        why = f'cannot tell why: the log does not name {" and ".join(gone)}, so this firmware may be built without it' if gone else 'dshot_bidir is OFF' if not one('dshot_bidir') else 'rpm_filter_harmonics is 0' if not one('rpm_filter_harmonics') else 'every number of rpm_filter_weights that counts is 0' if not ch.weights else 'no motor speeds in this log, although dshot_bidir is ON'
        add(f'the RPM filter does NOT work ({why})' + ('' if g1 else '. gyro_lpf1 is off too: that is only for a quad with a working RPM filter') + (f'. {one("dyn_notch_count")} dynamic notch(es) are few without it' if one('dyn_notch_count') < 3 else ''))
    if not g2 and ch.denom > 1:
        add(f'gyro_lpf2 is off and the PID loop is {ch.denom} times slower than the gyro: noise folds down inside the quad')
    if not g1 and not g2:
        add('both gyro low-passes are off: only for a build that several logs have shown to be clean')
    for w in ('gyro', 'dterm'):
        lo, hi = c[f'{w}_lpf1_dyn_hz'][:2]
        if lo > hi:
            add(f'{w}_lpf1_dyn_min_hz is above its max: the firmware sets it to 0, and the static value {one(f"{w}_lpf1_static_hz")} Hz counts')
    for n, (f0, edge) in enumerate([*zip(c['gyro_notch_hz'], c['gyro_notch_cutoff']), (one('dterm_notch_hz'), one('dterm_notch_cutoff'))]):
        name = 'dterm_notch' if n == 2 else f'gyro_notch{n + 1}'
        if f0 and (not edge or edge >= f0):
            add(f'{name} is off: its cutoff must be above 0 and below its centre. The cutoff is the lower edge, not a width')
        elif f0 and f0 < 100:
            add(f'{name} at {f0} Hz: a fixed notch below 100 Hz costs much delay in the range in which the quad is controlled')
    if one('dyn_notch_count'):
        if ch.slow_loop:
            add('the dynamic notch is silently OFF: it needs a PID loop of 2 kHz or more')
        elif ch.bug_2k:
            add('the dynamic notch is silently OFF: Betaflight 2026.6 switches it off at a PID loop of exactly 2 kHz (corrected in 2026.12)')
        elif ch.first <= 1 and ch.v < (2026, 12):
            add(f'dyn_notch_min_hz {one("dyn_notch_min_hz")} is so low that the notches can freeze in this firmware (corrected in 2026.12)')
        elif one('dyn_notch_min_hz') < 80:
            add(f'dyn_notch_min_hz {one("dyn_notch_min_hz")}: below 80 Hz the notches also follow real movement and prop wash, and cost more delay')
        if one('dyn_notch_q') > 750:
            add(f'dyn_notch_q {one("dyn_notch_q")}: above 750 a notch is so narrow that it misses a line that moves')
    else:
        add('there is no dynamic notch: a propeller that gets bent makes a new line, and nothing would catch it')
    if ch.rpm_on:
        if one('rpm_filter_q') > 750:
            add(f'rpm_filter_q {one("rpm_filter_q")}: above 750 a notch is so narrow that it misses a motor that changes speed')
        if c.get('rpm_filter_fade_range_hz') == [0]:
            add(f'rpm_filter_fade_range_hz is 0: slow motors leave their notches parked at {one("rpm_filter_min_hz")} Hz at full depth, which costs delay')
        low = one('rpm_filter_min_hz') + one('rpm_filter_fade_range_hz') / 2
        if N.ok and N.m is not None and np.mean(N.m < low) > 0.1:
            add(f'in {np.mean(N.m < low) * 100:.0f} % of the flight a motor turns slower than {low:.0f} Hz, where its RPM notch is less than half open (rpm_filter_min_hz {one("rpm_filter_min_hz")}, fade {one("rpm_filter_fade_range_hz")})')
        if (c.get('rpm_filter_weights') or [100])[0] < 100:
            add('the first number of rpm_filter_weights is under 100: that is the rotation itself, the strongest line')
    if one('gyro_lpf2_static_hz') and not 125 <= one('gyro_lpf2_static_hz') <= 1000:
        add(f'gyro_lpf2_static_hz {one("gyro_lpf2_static_hz")} is outside the range of the official presets (125 to 1000)')
    lo = c['dterm_lpf1_dyn_hz'][0]
    if lo and one('dterm_lpf1_type') == 0 and not 45 <= lo <= 82 and not wide:
        add(f'dterm_lpf1_dyn_min_hz {lo} is outside the range of the official presets (45 to 82)' + (': more noise reaches the motors' if lo > 82 else ''))
    return out


def shown(c):
    v = lambda k: ','.join(map(str, c.get(k, ['?'])))
    t = lambda k: TYPES[c[k][0]] if c[k][0] < 4 else '?'
    lp = lambda w: f'{t(w + "_lpf1_type")} ' + (f'{c[w + "_lpf1_dyn_hz"][0]} to {c[w + "_lpf1_dyn_hz"][1]} Hz with the throttle' if c[w + '_lpf1_dyn_hz'][0] else f'{v(w + "_lpf1_static_hz")} Hz' if c[w + '_lpf1_static_hz'][0] else 'off')
    second = lambda w: f'{t(w + "_lpf2_type")} {v(w + "_lpf2_static_hz")} Hz' if c[w + '_lpf2_static_hz'][0] else 'off'
    return [('gyro low-pass 1', lp('gyro')), ('gyro low-pass 2', second('gyro')), ('RPM filter', f'{v("rpm_filter_harmonics")} harmonics, weights {v("rpm_filter_weights")}, Q {v("rpm_filter_q")}, from {v("rpm_filter_min_hz")} Hz, fade {v("rpm_filter_fade_range_hz")}'
             if c.get('dshot_bidir', [0])[0] else 'off (dshot_bidir OFF)'),
            ('dynamic notch', f'{v("dyn_notch_count")} per axis, {v("dyn_notch_min_hz")} to {v("dyn_notch_max_hz")} Hz, Q {v("dyn_notch_q")}'),
            ('static notches', f'gyro {v("gyro_notch_hz")} (cutoff {v("gyro_notch_cutoff")}), D {v("dterm_notch_hz")} (cutoff {v("dterm_notch_cutoff")})'),
            ('D low-pass 1', lp('dterm')), ('D low-pass 2', second('dterm')),
            ('sliders', ', '.join(f'{n} ' + ({0: 'OFF', 1: 'ON'}.get(c.get(k, [None])[0], '?')) + f' ({v(k + "_multiplier")} %)' for n, k in (('gyro', 'simplified_gyro_filter'), ('D', 'simplified_dterm_filter'))))]


GROUPS = {'RPM filter': ('rpm_', 'dshot_', 'motor_poles'), 'dynamic notch': ('dyn_notch',), 'gyro low-pass or static notch': ('gyro_', 'simplified_gyro'), 'D low-pass or notch': ('dterm_', 'simplified_dterm')}


def filters(N, sets):
    F, x = N.fl, N.fl.x
    now = settings(x)
    new, done, say = change(now, sets, x)
    if sets and not done:
        print('  --set: these values are already in the log, nothing changes')
    rpm_ok = F.f1 is not None
    flying = F.fly & ~F.sweep if F.fly.any() else np.ones(len(F.t), bool)
    flying = flying if flying.any() else F.fly
    motors = [float(np.median(v[flying])) for v in F.f1] if rpm_ok else []
    magnets = N.wrong[0] if N.wrong else now['motor_poles'][0] if 'motor_poles' in now else 14       # the firmware puts its notches where it believes the motors to be
    believed = lambda c: [m * magnets / c.get('motor_poles', [14])[0] for m in motors]
    thr = float(np.median(F.thr[flying])) if F.thr is not None else 0.3
    A, B = Chain(now, x, believed(now), thr, rpm_ok), Chain(new, x, believed(new), thr, rpm_ok)
    old, prop = shown(now), shown(new)
    print(f'\nfilters in the log (gyro {A.fg / 1000:.1f} kHz, PID loop {A.fp / 1000:.1f} kHz)')
    for (n, a), (_, b) in zip(old, prop):
        print(f'  {n:16} {a}' + (f'\n  {"":13}-> {b}' if a != b else ''))
    for s in say:
        print('  ' + s)
    lines = [{**L, 'big': find} for L, find, _ in (N.found() if N.ok else []) if L['db'] >= 12 and L['kind'] not in ('fold', 'order') and not L['ghost']]
    spots = sorted({20, 50, 100, 200, *(round(L['hz']) for L in lines if L['big']), *([round(np.mean(motors))] if motors else [])})
    spots = [f for f in spots if f < 0.45 * A.fp]

    def table(ch):
        out = []
        for f in spots:
            worst = [ch.lowest()] * ch.one('dyn_notch_count') if ch.dyn_on else []
            out.append((total(f, ch.gyro(f)), total(f, ch.gyro(f, worst)), total(f, ch.gyro(f) + ch.dterm(f))))
        return out
    print(f'\ncalculated at {thr * 100:.0f} % throttle' + ('' if F.thr is not None else ' (assumed, throttle was not logged)') + (f' and {np.mean(motors):.0f} Hz motor speed' if motors else '') + '. dB: how much is left (-6 = half, -20 = a tenth). ms: how late it comes')
    print('  Hz        gyro               with all dynamic notches at their lowest place      gyro and D filters')
    a, b = table(A), table(B)
    for i, f in enumerate(spots):
        for tag, r in (('', a[i]), *((('->', b[i]),) if done else ())):
            print(f'  {f if not tag else "":>4} {tag:2} {r[0][0]:6.1f} dB {r[0][1]:6.2f} ms    {r[1][0]:6.1f} dB {r[1][1]:6.2f} ms                      {r[2][0]:6.1f} dB {r[2][1]:6.2f} ms')
    print('  The place of the dynamic notches is not in the log, so the first column is without them and the second is the worst case for delay')
    print('\nlines found in this log, and what can reach them')
    if not N.ok:
        print('! cannot tell: ' + N.why)
    elif not lines:
        print('  no line of 12 dB or more outside the motors')
    tags = [('now', A)] + ([('then', B)] if done else [])
    for L in lines:
        txt = []
        for tag, ch in tags:
            txt.append(f'{tag}: ' + ('a dynamic notch can settle there' if ch.reach(L['hz']) else 'NO dynamic notch reaches it') + f', the other filters leave {total(L["hz"], ch.gyro(L["hz"]))[0]:.1f} dB')
        print(('! ' if L['big'] else '  ') + f'{L["hz"]:.0f} Hz on {AXES[L["axis"]]}, {L["rms"]:.1f} deg/s ({"sustained oscillation" if L["kind"] == "oscillation" else L["kind"] if L["kind"] != "no rpm" else "source unknown"}{"" if L["big"] else ", weak"}). ' + '. '.join(txt))
    if A.dyn_on or B.dyn_on:
        for tag, ch in tags:
            if ch.dyn_on:
                print(f'  {tag}: the dynamic notch finds lines from about {(ch.first + 0.5) * ch.bin:.0f} to {(ch.last - 0.5) * ch.bin:.0f} Hz (steps of {ch.bin:.1f} Hz)')
    before, after = dangers(A, N), dangers(B, N)
    for L in lines:
        if L['big'] and L['hz'] < 100:
            before.append(t := f'the line at {L["hz"]:.0f} Hz is below 100 Hz: a notch there costs delay in the range in which the quad is controlled. Repair it, do not filter it')
            after.append(t)
        elif L['big'] and A.dyn_on and not A.reach(L['hz']):
            before.append(f'no dynamic notch reaches the line at {L["hz"]:.0f} Hz')
        if L['big'] and L['hz'] >= 100 and B.dyn_on and not B.reach(L['hz']):
            after.append(f'no dynamic notch reaches the line at {L["hz"]:.0f} Hz')
    if N.wrong:
        for v in (before, after):
            if v is before or new['motor_poles'][0] != N.wrong[0]:
                v.append(f'motor_poles is probably wrong ({N.wrong[0]} fits the vibration): the RPM filter works at wrong frequencies. Correct that before anything else')
    print('\nsettings to look at, as logged')
    for t in before or ['none of the dangerous settings that this script knows']:
        print(('! ' if before else '  ') + t)
    extra = []
    if done:
        groups = [g for g, p in GROUPS.items() if any(k.startswith(p) for k in done)]
        if len(groups) > 1:
            extra.append(f'{len(groups)} groups change at once ({", ".join(groups)}): one at a time, or the next log cannot say which one helped')
        for part, key in (('gyro', 'simplified_gyro_filter'), ('dterm', 'simplified_dterm_filter')):
            if any(k.startswith(part + '_lpf') for k in done) and (new.get(key) or [0])[0]:
                extra.append(f'{key} is ON: the next use of the sliders overwrites these values. Also set {key} = OFF' + (' (it belongs to the PID profile)' if part == 'dterm' else ''))
        if B.dyn_on and A.dyn_on and (B.first > A.first or B.last < A.last):
            extra.append('the dynamic notch searches a smaller range: a line from a bent propeller outside it is not filtered, and motors can burn')
        if 'dshot_bidir' in done and not new['dshot_bidir'][0]:
            extra.append('dshot_bidir OFF also ends the RPM filter, and the firmware does not widen the dynamic notch to make up for it')
        if 'dshot_bidir' in done and new['dshot_bidir'][0]:
            extra.append('dshot_bidir ON: a quad with one ESC that sends no speed does not arm. After the save read the value back, the firmware can switch it off again')
        if 'motor_poles' in done and not N.wrong:
            fit = N.ok and N.score1 is not None and N.score1 >= 6
            extra.append(f'motor_poles {new["motor_poles"][0]}: ' + (f'WRONG for this quad, the vibration in this log fits {now["motor_poles"][0]}. The RPM filter would work beside the motors' if fit else 'this log cannot say which number is right. Count the magnets in the bell'))
        d, where = max((20 * math.log10(through(b, lambda f: b.gyro_low(f) + b.d_low(f)) / through(a, lambda f: a.gyro_low(f) + a.d_low(f))), t) for a, b, t in ((A, B, ''), (A.full(), B.full(), ' at full throttle')))
        if d >= 1:
            extra.append(f'more noise reaches D: {d:+.1f} dB between 100 and 800 Hz through the low-passes{where}. Short hover, land, feel all four motors, listen for grinding' + ('. That is a big step, take a smaller one' if d >= 3 else ''))
        p, q = A.late(), B.late()
        if max(v - u for u, v in zip(p, q)) >= 1:
            extra.append(f'{max(v - u for u, v in zip(p, q)):.1f} ms more delay at 50 Hz: a big step that eats reserve. Take a smaller one, or look at the reserve first (tune-pids)')
        print('\nsettings to look at, with --set')
        fresh = extra + [('' if t not in before else '(as before) ') + t for t in after]
        for t in fresh or ['none of the dangerous settings that this script knows. That is no proof: short hover, land, feel the motors']:
            print(('! ' if fresh else '  ') + t)
        print(f'\ndelay at 50 Hz: gyro {p[0]:.2f} -> {q[0]:.2f} ms, with the dynamic notches at their lowest place {p[1]:.2f} -> {q[1]:.2f} ms, gyro and D {p[2]:.2f} -> {q[2]:.2f} ms')
    return (not N.ok) + sum(L['big'] for L in lines) + len(before) + len(extra) + (len(after) if done else 0)


def compare(A, B):
    """Two logs, band by band."""
    a, b, bad = A.fl.x, B.fl.x, 0
    for tag, N in (('OLD', A), ('NEW', B)):
        print(f'{tag}: ', end='')
        bad += head(N.fl)
        if not N.ok:
            print('! ' + N.why)
            return bad + 1
    print('\ncan they be compared?')
    say = []
    if a.uid and b.uid:
        print('  same controller' if a.uid == b.uid else '! two different controllers')
        bad += a.uid != b.uid
    else:
        print('  the logs do not say whether it is the same controller (Betaflight 2025.12 or newer does)')
    if a.version != b.version:
        say.append(f'other firmware: {a.fw} and {b.fw}')
    if A.fl.f1 is not None and B.fl.f1 is not None:
        p, q = float(np.median(A.m)), float(np.median(B.m))
        if abs(q / p - 1) > 0.08:
            say.append(f'the motors turned at {p:.0f} and {q:.0f} Hz: noise grows with speed, so the difference below is partly that')
    if abs(a.rate / b.rate - 1) > 0.1:
        say.append(f'logged at {a.rate:.0f} and {b.rate:.0f} Hz: what folds down is different')
    if A.fl.has_raw != B.fl.has_raw:
        say.append('only one log has the gyro before the filters')
    skip = ('Field', 'Craft', 'Pilot', 'Device', 'Log start', 'Board', 'Build', 'GPS')
    keys = [k for k in dict.fromkeys([*a.h, *b.h]) if a.h.get(k) != b.h.get(k) and not k.startswith(skip) and not bbl.PRIVATE.search(k)
            and any(w in k for w in ('lpf', 'lowpass', 'notch', 'rpm_filter', 'dshot', 'poles', 'PID', 'd_m', 'looptime', 'denom', 'simplified', 'tpa', 'idle', 'ff_', 'feedforward', 'iterm', 'anti_gravity', 'thrust_linear', 'motor_output', 'motor_pwm', 'throttle_boost'))]
    for s in say:
        print('! ' + s)
    bad += len(say)
    for k in keys:
        print(f'  {k}: {a.h.get(k, "(not in the log)")} -> {b.h.get(k, "(not in the log)")}')
    if not keys:
        print('  filter and PID settings are the same')
    top = min(A.f[-1], B.f[-1])
    use = [q for q in BANDS if q[0] < top * 0.95]
    for tag, key in (('before the filters', 'r'), ('after the filters', 'f')):
        if key == 'r' and not (A.fl.has_raw and B.fl.has_raw) or f'{key}0' not in A.P or f'{key}0' not in B.P:
            print(f'\n{tag}: not logged in both')
            continue
        print(f'\nnoise {tag}, deg/s rms, median of all windows (so a knock does not count), old -> new\n  Hz     ' + ''.join(f'{f"{p}-{min(q, top):.0f}":>16}' for p, q in use))
        for i in range(3):
            v = [tuple(float(np.median(band(N.f, N.P[f'{key}{i}'], p, min(q, top)))) for N in (A, B)) for p, q in use]
            print(f'  {AXES[i]:7}' + ''.join(f'{f"{p:.1f} -> {q:.1f}":>16}' for p, q in v))
            for (lo, hi), (p, q) in zip(use, v):
                if lo >= 45 and q > 1.5 * p and q - p > 1.5:
                    print(f'!   {AXES[i]} {lo}-{min(hi, top):.0f} Hz is {q / max(p, 0.01):.1f} times as strong')
                    bad += 1
    print('\nlines outside the motors')
    big = lambda N: [(L, text) for L, find, text in N.found() if find and L['kind'] not in ('fold', 'order')]
    some = False
    for L, text in big(B):
        old = next((o for o in A.lines if o['axis'] == L['axis'] and abs(o['hz'] / L['hz'] - 1) < 0.08), None)
        print(f'! {"NEW" if not old else "STILL THERE" if old["rms"] > 0.67 * L["rms"] else "STRONGER"}: {text}' + (f' It was {old["rms"]:.1f} deg/s at {old["hz"]:.0f} Hz.' if old else ''))
        if not old and not keys:
            print('    The settings are the same, so take it as a hardware fault until something else is shown')
        bad, some = bad + 1, True
    for o, _ in big(A):
        if not any(abs(o['hz'] / L['hz'] - 1) < 0.08 for L, _ in big(B)):
            print(f'  gone or weak now: {o["hz"]:.0f} Hz on {AXES[o["axis"]]}, it was {o["rms"]:.1f} deg/s. One good flight proves nothing: a loose part comes and goes. Fly several, or go back once and see it return')
            some = True
    if not some:
        print('  none in either log')
    # a bad motor, a wrong motor_poles or bursts are not in the tables above
    for tag, N in (('OLD', A), ('NEW', B)):
        with contextlib.redirect_stdout(io.StringIO()):
            n = report(N)
        if n:
            print(('! ' if N is B else '  ') + f'`sources` has {n} finding(s) in the {tag} log: read them too')
            bad += N is B
    return bad


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    sub = p.add_subparsers(dest='command', metavar='sources | filters | compare')
    for name in ('sources', 'filters'):
        s = sub.add_parser(name, allow_abbrev=False)
        s.add_argument('file')
        s.add_argument('--log', type=int)
        if name == 'filters':
            s.add_argument('--set', action='append', default=[], metavar='name=value')
    s = sub.add_parser('compare', allow_abbrev=False)
    s.add_argument('old')
    s.add_argument('new')
    s.add_argument('--log-old', type=int)
    s.add_argument('--log-new', type=int)
    a = p.parse_args()
    if not a.command:
        p.print_usage(sys.stderr)
        sys.exit(2)
    if a.command == 'compare':
        sys.exit(bool(compare(Noise(bbl.pick(a.old, a.log_old)), Noise(bbl.pick(a.new, a.log_new)))))
    N = Noise(bbl.pick(a.file, a.log))
    bad = head(N.fl)
    bad += report(N) if a.command == 'sources' else filters(N, a.set)
    sys.exit(bool(bad))


if __name__ == '__main__':
    main()
