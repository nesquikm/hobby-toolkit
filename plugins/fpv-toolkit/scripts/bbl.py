#!/usr/bin/env python3
"""Reads Betaflight blackbox logs (.bbl, .bfl, .txt from an SD card). The other log scripts import it. It only reads: a log is never changed or deleted.
  bbl.py list FILE ...              every log inside each file: length, firmware, how it ended, what is damaged. One file often holds many logs
  bbl.py csv FILE OUT.csv [--log N] one log as a table of raw numbers, for other programs. Never overwrites
  bbl.py header FILE [--log N]      the settings stored in the log. The name of the craft and pilot and the number of the controller are left out
Options: --log N (as numbered by `list`; without it the longest log). Data version 2, Betaflight 4.3 and newer.
Exit code: 0 ok, 1 something to read (damaged or cut), 2 wrong use, or a file that cannot be read."""
import argparse, array, csv, re, struct, sys
from pathlib import Path
sys.dont_write_bytecode = True      # the plugin folder is read only

# Written from the documented format: numbers of encodings, predictors and events, and the layout of the bits. Always decoded from the field lists in the log itself.
START = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
MARKERS = b'IPSGHE'
PRIVATE = re.compile(r'(?i)craft|pilot|deviceuid|home|log start|build key')
DISARM = {0: 'arming was disabled', 1: 'failsafe', 2: 'throttle timeout', 3: 'sticks', 4: 'switch', 5: 'crash protection', 6: 'runaway takeoff', 7: 'GPS rescue', 8: 'serial command',
          9: 'landing', 10: 'crash flip', 11: 'launch abort', 255: 'system'}
FAILSAFE = {0: 'idle', 1: 'signal loss detected', 2: 'landing', 3: 'landed', 4: 'monitoring', 5: 'signal recovered', 6: 'GPS rescue', 7: 'autopilot'}
M32 = 0xffffffff


class Damage(Exception):
    pass


def stop(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def signed(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


class Log:
    """One log of a file. The header is read at once, the frames by decode(). Afterwards:
      h             header, a dict of strings; ints(key) gives a list of numbers, or None
      version       (2026, 12, 2); fw is the text of the firmware line without its commit
      names, raw    fields of the main frames; raw[name] = array of whole numbers as logged, one for each frame
      t, it         time in seconds from the first frame (unwrapped), and the loop number of each frame
      parts         [(first, end)] frame numbers of the unbroken pieces. Never calculate across two of them
      rate          frames in a second, measured; loop = seconds of one PID loop, measured; even = all steps equal
      events        [(seconds, kind, value)]: beep, adjustment, resume, disarm (reason number), mode ((new, old) flags), end
      slow          [(seconds, {flightModeFlags, stateFlags, failsafePhase, rxSignalReceived, rxFlightChannelsValid})]
      end           'complete', 'no end' (cut off: flash full, power lost, or the controller stopped)
      number, count which log of the file this is, and how many there are
      problems      sentences for the user. Empty means: no damage found, not that every number is right (the format has no checksum)
    A field that is not in `names` was not logged. That is no zero."""

    def __init__(self, data, start, end, number):
        self.number, self.size, self.data, self.problems = number, len(data[start:end].rstrip(b'\xff')), data, []
        self.stop, self.count = end, 1          # `data` is the whole file, shared by all its logs, until decode() cuts it at the end of this one
        self.h, p = {}, start
        while p < end and self.data[p:p + 2] == b'H ':
            e = self.data.find(b'\n', p, end)
            if e < 0:
                raise Damage('the header is cut off')
            k, colon, v = self.data[p + 2:e].decode('latin1').partition(':')
            if colon:
                self.h[k] = v.rstrip('\r')
            p = e + 1
        self.body = p
        if self.h.get('Data version') != '2':
            raise Damage(f"data version {self.h.get('Data version', 'missing')}: only version 2 can be read")
        fw = self.h.get('Firmware revision', '')
        m = re.match(r'Betaflight (\d+)\.(\d+)\.(\d+)', fw)
        if not m:
            raise Damage(f'not a Betaflight log ({fw.split(" (")[0] or "no firmware named"})')
        self.version, self.fw = tuple(map(int, m.groups())), re.sub(r' \(\w+\)', '', fw)
        self.defs = {}
        for t in 'IPSGH':
            own = 'I' if t == 'P' else t        # P frames use the names of the I frames
            names, enc, pred = (self.h.get(f'Field {own} name'), self.ints(f'Field {t} encoding'), self.ints(f'Field {t} predictor'))
            if names and enc and pred:
                names = names.split(',')
                if not len(names) == len(enc) == len(pred):
                    raise Damage('the field lists of the header do not fit together')
                self.defs[t] = (names, enc, [70 if q == 7 and i and pred[i - 1] == 7 else q for i, q in enumerate(pred)])      # 70: the second home coordinate
        if 'I' not in self.defs or 'P' not in self.defs or self.defs['I'][0][:2] != ['loopIteration', 'time']:
            raise Damage('the header names no fields')
        for t, (_, enc, pred) in self.defs.items():
            if set(enc) - {0, 1, 3, 6, 7, 8, 9} or set(pred) - {*range(12), 70}:
                raise Damage(f'frame type {t} uses an encoding or predictor that this script does not know')
        self.names = self.defs['I'][0]
        p = self.h.get('P interval', '1')
        try:
            self.every = int(self.h.get('I interval', 32))
            self.num, self.den = map(int, p.split('/')) if '/' in p else (1, int(p))       # 0 = only I frames
        except ValueError:
            raise Damage('the header has no readable frame interval') from None
        if not (0 < self.every < 65536 and self.num > 0 and self.den >= 0):
            raise Damage('the frame interval in the header makes no sense')
        for k, usual in (('motor_poles', 14), ('acc_1G', 2048)):
            if self.num1(k, usual) <= 0:
                self.problems.append(f'{k} is {self.h[k]} in the header, which cannot be: calculated with {usual}, so ' + ('motor speeds' if k == 'motor_poles' else 'g values') + ' can be wrong')
        self.t = self.it = self.raw = None

    # ---- header
    def ints(self, key):
        try:
            return [int(x, 0) if x.startswith('0x') else int(x) for x in self.h[key].split(',')]
        except (KeyError, ValueError):
            return None

    def num1(self, key, default=None):
        v = self.ints(key)
        return v[0] if v else default

    @property
    def uid(self):
        """The mcu_id of the controller, as in fleet.json; None before Betaflight 2025.12."""
        v = self.h.get('DeviceUID', '').lower().replace('0x', '')
        return v if re.fullmatch(r'[0-9a-f]{24}', v) else None

    @property
    def poles(self):
        return self.num1('motor_poles', 14)

    @property
    def motor_range(self):
        v = self.ints('motorOutput')
        return (v[0], v[1]) if v and len(v) > 1 else (48, 2047)

    @property
    def debug_mode(self):
        """The name where the log has it (2026.12 and newer) or where the number is known, else the number as text. The numbers move between versions."""
        n = self.num1('debug_mode', 0)
        v = self.version[:2]
        known = {0: 'NONE', 3: 'GYRO_FILTERED', 46: 'RPM_FILTER', **({97: 'CHIRP'} if v == (2025, 12) else {96: 'CHIRP'} if v == (2026, 6) else {})}
        return self.h.get('debug_mode_name') or known.get(n, str(n))

    # ---- values in real units
    def has(self, *names):
        return all(n in self.names for n in names)

    def factor(self, name):
        """What a raw number is multiplied with: deg/s, V, A, Hz (rotation of the motor), g. PID terms, motor and debug stay as they are."""
        n, hr = name.split('[')[0], 10 if self.num1('blackbox_high_resolution', 0) else 1
        if n in ('gyroADC', 'gyroUnfilt', 'setpoint'):
            return 0.001 if name == 'setpoint[3]' else 1 / hr          # setpoint[3] = throttle of the mixer, 0 to 1
        if n == 'eRPM':
            return 100 / 60 / ((self.poles if self.poles > 0 else 14) / 2)
        if n == 'accSmooth':
            return 1 / (g if (g := self.num1('acc_1G', 2048)) > 0 else 2048)
        return {'vbatLatest': 0.01, 'amperageLatest': 0.01}.get(n, 1)

    def get(self, name):
        """The whole column in real units, or None if it was not logged."""
        if name not in self.names:
            return None
        f = self.factor(name)
        return [v * f for v in self.raw[name]]

    def throttle(self):
        """0 to 1: the mixer's throttle, or the stick's in a log without setpoint."""
        if self.has('setpoint[3]'):
            return self.get('setpoint[3]')
        if not self.has('rcCommand[3]'):
            return None
        hr, scale = 10 if self.num1('blackbox_high_resolution', 0) else 1, self.num1('rc_command_scale')
        return [v / hr / scale if scale else (v / hr - 1000) / 1000 for v in self.raw['rcCommand[3]']]

    def mode(self, flags, name):
        """Is a switch mode on? These are the switch positions, not proof that the mode works. None = not known for this version."""
        if name == 'CHIRP':
            return bool(flags >> 6 & 1) if self.version >= (2025, 12) else False
        bit = {'ARM': 0, 'ANGLE': 1, 'HORIZON': 2}.get(name)
        if bit is None:
            bit = {(4, 5): {'AIRMODE': 20, 'CRASHFLIP': 27}, (2025, 12): {'AIRMODE': 23, 'CRASHFLIP': 30}, (2026, 6): {'AIRMODE': 24, 'CRASHFLIP': 31},
                   (2026, 12): {'AIRMODE': 24, 'CRASHFLIP': 31}}.get(self.version[:2], {}).get(name)
        return None if bit is None else bool(flags >> bit & 1)

    # ---- decoding
    def byte(self):
        v = self.data[self.p]
        self.p += 1
        return v

    def uvb(self):
        b, p, v, shift = self.data, self.p, 0, 0
        while True:
            c = b[p]
            p += 1
            v |= (c & 127) << shift
            if c < 128:
                break
            shift += 7
            if shift > 28:
                raise Damage
        if v > M32:
            raise Damage
        self.p = p
        return v

    def svb(self):
        u = self.uvb()
        return (u >> 1) ^ -(u & 1)

    def three(self):
        a = self.byte()
        k = a >> 6
        if k == 0:
            return signed(a >> 4, 2), signed(a >> 2, 2), signed(a, 2)
        if k == 1:
            b = self.byte()
            return signed(a, 4), signed(b >> 4, 4), signed(b, 4)
        if k == 2:
            return signed(a, 6), signed(self.byte(), 6), signed(self.byte(), 6)
        out = []
        for i in 0, 2, 4:
            n = (a >> i & 3) + 1
            if self.p + n > len(self.data):
                raise IndexError
            out.append(int.from_bytes(self.data[self.p:self.p + n], 'little', signed=True))
            self.p += n
        return out

    def four(self):
        a = self.byte()
        w = [(0, 4, 8, 16)[a >> i & 3] for i in (0, 2, 4, 6)]
        left = sum(w)
        n = (left + 7) // 8
        if self.p + n > len(self.data):
            raise IndexError
        v = int.from_bytes(self.data[self.p:self.p + n], 'big') >> (n * 8 - left)      # a stream of half bytes, the last one padded
        self.p += n
        out = []
        for k in w:
            left -= k
            out.append(signed(v >> left, k) if k else 0)
        return out

    def due(self, i):
        j = i % self.every
        return j == 0 or self.den > 0 and (j + self.num - 1) % self.den < self.num

    def frame(self, t, p1, p2):
        names, enc, pred = self.defs[t]
        n, out, i = len(names), [], 0
        while i < n:
            e = enc[i]
            if e == 0:
                got = (self.svb(),)
            elif e == 1:
                got = (self.uvb(),)
            elif e == 8:
                got = self.four()
            elif e == 7:
                got = self.three()
            elif e == 9:
                got = (0,)
            elif e == 3:
                got = (-signed(self.uvb(), 14),)
            else:
                k = 1
                while k < 8 and i + k < n and enc[i + k] == 6:
                    k += 1
                if k == 1:
                    got = (self.svb(),)
                else:
                    tag = self.byte()
                    if tag >> k:
                        raise Damage
                    got = [self.svb() if tag >> j & 1 else 0 for j in range(k)]
            for x in got:
                if i >= n:
                    break
                q = pred[i]
                if q == 1:
                    x += p1[i] if p1 else 0
                    if e == 8:
                        x = signed(x, 16)       # the difference was cut to 16 bits when it was written
                elif q == 3:
                    s = p1[i] + p2[i]
                    x += s // 2 if s >= 0 else -(-s // 2)
                elif q == 2:
                    x += 2 * p1[i] - p2[i]
                elif q == 6:
                    x = p1[i] + 1
                    while not self.due(x):
                        x += 1
                elif q == 5:
                    x += out[self.first_motor]
                elif q:
                    x += self.base[q] if q != 10 else p1[1] if p1 else 0
                x &= M32
                out.append(x if i == 1 or x < 0x80000000 else x - 0x100000000)      # the time stays unsigned
                i += 1
        return out

    def event(self):
        k = self.byte()
        if k == 0:
            return 'beep', self.uvb()
        if k == 13:
            f = self.byte()
            if f & 128:
                self.p += 4
                return 'adjustment', (f & 127, struct.unpack('<f', self.data[self.p - 4:self.p])[0])
            return 'adjustment', (f, self.svb())
        if k == 14:
            return 'resume', (self.uvb(), self.uvb())
        if k == 15:
            return 'disarm', self.uvb()
        if k == 30:
            return 'mode', (self.uvb(), self.uvb())
        if k == 255 and self.data[self.p:self.p + 11] == b'End of log\0':
            self.p += 11
            return 'end', None
        raise Damage

    def decode(self):
        if self.raw is not None:
            return self
        self.data = self.data[:self.stop]
        b, n = self.data, len(self.data)
        self.p = self.body
        self.first_motor = self.names.index('motor[0]') if 'motor[0]' in self.names else 0
        home = {7: 0, 70: 0}
        self.base = {4: self.num1('minthrottle', 1150), 7: 0, 70: 0, 8: 1500, 9: self.num1('vbatref', 0), 11: self.motor_range[0]}
        rows, breaks, events, slow, bad = [], [], [], [], []
        p1 = p2 = last = None
        self.end = 'no end'
        blank = len(b[self.body:].rstrip(b'\xff')) + self.body          # flash that was never written is 0xFF up to the end
        while self.p < n:
            at = self.p
            if at >= blank:
                break
            t = chr(b[at])
            self.p += 1
            try:
                if t == 'I':
                    f = self.frame('I', None, None)
                    if f[0] % self.every or last and not (0 < f[0] - last[0] < 100000 and 0 < (f[1] - last[1] & M32) < 10000000):
                        raise Damage
                elif t == 'P' and p1:
                    f = self.frame('P', p1, p2)
                    if f[0] // self.every != p1[0] // self.every or not 0 < (f[1] - p1[1] & M32) < 10000000:
                        raise Damage
                elif t in 'SGH' and t in self.defs:
                    f = self.frame(t, p1 if t == 'G' else None, None)
                elif t == 'E':
                    f = self.event()
                else:
                    raise Damage
                if self.p < n and not (t == 'E' and f[0] == 'end') and b[self.p] not in MARKERS and self.p < blank:
                    raise Damage
            except (Damage, IndexError, struct.error):
                if not bad or p1 or bad[-1][1] != len(rows):
                    bad.append((at, len(rows)))
                p1 = p2 = None
                self.p = at + 1
                while self.p < n and b[self.p] not in MARKERS:
                    self.p += 1
                continue
            if t in 'IP':
                if last and (p1 is None or t == 'I' and not self.follows(p1[0], f[0])):
                    breaks.append(len(rows))
                p1, p2 = f, f if t == 'I' else p1
                last = f
                rows.append(f)
            elif t == 'S':
                slow.append((len(rows), dict(zip(self.defs['S'][0], f))))
            elif t == 'H':
                home[7], home[70] = f[0], f[1]
                self.base.update(home)
            elif t == 'E':
                events.append((len(rows), *f))
                if f[0] == 'resume':
                    last, p1, p2 = [f[1][0] - 1, f[1][1] - 1], None, None
                elif f[0] == 'end':
                    self.end = 'complete'
                    break
        self.finish(rows, breaks, events, slow, bad)
        return self

    def follows(self, a, b):
        a += 1
        while not self.due(a):
            a += 1
        return a == b

    def finish(self, rows, breaks, events, slow, bad):
        self.raw = {name: array.array('q', c) for name, c in zip(self.names, zip(*rows))} if rows else {name: array.array('q') for name in self.names}
        t, wraps, times = self.raw['time'], 0, []
        for i, v in enumerate(t):
            wraps += i > 0 and v < t[i - 1]
            times.append((v + (wraps << 32) - t[0]) / 1e6)
        self.t, self.it, k = times, self.raw['loopIteration'], len(rows)
        cuts = [0, *sorted({x for x in breaks if 0 < x < k}), k]
        self.parts = [(a, z) for a, z in zip(cuts, cuts[1:]) if z > a]
        steps = sum(z - a - 1 for a, z in self.parts)
        span = sum(times[z - 1] - times[a] for a, z in self.parts)
        loops = sum(self.it[z - 1] - self.it[a] for a, z in self.parts)
        self.rate, self.loop = (steps / span, span / loops) if span > 0 and loops > 0 else (0.0, 0.0)
        self.even = self.den == 0 or self.num == 1 and self.every % self.den == 0
        self.gap = sum(times[z] - times[z - 1] for _, z in self.parts[:-1])
        self.length = times[-1] if times else 0.0
        at = (lambda i: times[min(i, k - 1)]) if rows else (lambda i: 0.0)
        self.events = [(at(i - 1 if i else 0), kind, v) for i, kind, v in events]
        self.slow = [(at(i), f) for i, f in slow]
        tail = bool(bad) and self.end == 'no end' and bad[-1][1] == k      # the last frame of a cut log is half a frame
        real = bad[:-1] if tail else bad
        self.damaged = len(real)
        if real:
            self.problems.append(f'damaged in {len(real)} place(s); {self.gap:.2f} s are missing. There is no checksum, so a few wrong numbers can remain')
        elif len(self.parts) > 1:
            pauses = sum(e[1] == 'resume' for e in self.events)
            self.problems.append(f'{len(self.parts) - 1} gap(s), {self.gap:.2f} s in all' + (f'; logging was paused {pauses} time(s)' if pauses else ''))
        if self.end == 'no end':
            self.problems.append('no end mark: logging stopped suddenly. The flash or card was full, the power was lost, or the controller stopped')
        if not rows:
            self.problems.append('no frames')


def logs(path):
    """All logs of a file, headers read, frames not yet. A log that cannot be read is a (number, reason) pair instead."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        stop(f'cannot read {path}: {e.strerror}')
    starts = [m.start() for m in re.finditer(re.escape(START), data)]
    if not starts:
        stop(f'{path}: this is no blackbox log. ' + ('The file is empty flash: nothing was recorded' if data and not data.strip(b'\xff') else 'It has no "H Product:Blackbox" line'))
    out = []
    for i, (a, z) in enumerate(zip(starts, starts[1:] + [len(data)]), 1):
        try:
            out.append(Log(data, a, z, i))
        except Damage as e:
            out.append((i, str(e)))
    for x in out:
        if isinstance(x, Log):
            x.count = len(out)
    return out


def pick(path, number=None):
    """One decoded log: the numbered one, or the longest (by size, without the empty flash behind it)."""
    every = logs(path)
    good = [x for x in every if isinstance(x, Log)]
    if number is not None:
        if not 1 <= number <= len(every):
            stop(f'{path} has {len(every)} log(s), there is no number {number}')
        x = every[number - 1]
        if not isinstance(x, Log):
            stop(f'log {number} of {path} cannot be read: {x[1]}')
        return x.decode()
    if not good:
        stop(f'{path}: ' + '; '.join(f'log {n}: {why}' for n, why in every))
    return max(good, key=lambda x: x.size).decode()


def line(x):
    if not isinstance(x, Log):
        return f'  log {x[0]:2}: CANNOT READ, {x[1]}'
    d = [f'{DISARM.get(v, v)}' for _, kind, v in x.events if kind == 'disarm']
    return f'  log {x.number:2}: {x.length:6.1f} s, {x.rate:6.1f} Hz, {x.fw}' + (f', debug {x.debug_mode}' if x.debug_mode != 'NONE' else '') + (f', disarmed by {d[-1]}' if d else '') \
        + ''.join(f'\n    ! {p}' for p in x.problems)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    sub = p.add_subparsers(dest='command', metavar='list | csv | header')
    sub.add_parser('list', allow_abbrev=False).add_argument('files', nargs='+')
    c = sub.add_parser('csv', allow_abbrev=False)
    c.add_argument('file')
    c.add_argument('out')
    c.add_argument('--log', type=int)
    h = sub.add_parser('header', allow_abbrev=False)
    h.add_argument('file')
    h.add_argument('--log', type=int)
    a = p.parse_args()
    if not a.command:
        p.print_usage(sys.stderr)
        sys.exit(2)
    if a.command == 'list':
        bad = lost = 0
        for f in a.files:
            print(Path(f).name)
            try:
                every = logs(f)
            except SystemExit:          # logs() has said why; the other files are still read
                every, lost = [], 1
            for x in every:
                if isinstance(x, Log):
                    x.decode()
                    x.data = b''
                print(line(x))
                bad += not isinstance(x, Log) or bool(x.problems)
        sys.exit(2 if lost else bool(bad))
    x = pick(a.file, a.log)
    if a.command == 'header':
        print('\n'.join(f'{k}: {v}' for k, v in x.h.items() if not k.startswith('Field ') and not PRIVATE.search(k)))
        sys.exit(0)
    try:
        with open(a.out, 'x', newline='') as f:
            w = csv.writer(f)
            w.writerow(x.names)
            w.writerows(zip(*(x.raw[n] for n in x.names)))
    except FileExistsError:
        stop(f'{a.out} exists already: nothing written')
    except OSError as e:
        stop(f'cannot write {a.out}: {e.strerror}')
    print(line(x) + f'\n  {len(x.t)} rows in {a.out}')
    sys.exit(bool(x.problems))


if __name__ == '__main__':
    main()
