"""Writes invented blackbox logs for the tests: the opposite of scripts/bbl.py, in code of its own. No real log may go into this repository.
  data = write({'gyroADC[0]': [...], ...}, header={'motor_poles': 12}, events=[(frame, 'disarm', 4)], slow=[(frame, flags, state, failsafe, rx, rxok)])
A column holds one whole number for each frame, in the units of the log. Columns that are not given are not logged, only time and loopIteration are always there.
frames(seconds, ...) says how many frames that is and when each of them is taken."""
import struct

START = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\nH Data version:2\n'
#        name       count  I: predictor, encoding   P: predictor, encoding   signed
FIELDS = [('axisP', 3, 0, 0, 1, 0, 1), ('axisI', 3, 0, 0, 1, 7, 1), ('axisD', 3, 0, 0, 1, 0, 1), ('axisF', 3, 0, 0, 1, 0, 1), ('rcCommand', 4, 0, 0, 1, 8, 1), ('setpoint', 4, 0, 0, 1, 8, 1),
          ('vbatLatest', 0, 9, 3, 1, 6, 0), ('amperageLatest', 0, 0, 0, 1, 6, 1), ('rssi', 0, 0, 1, 1, 6, 0), ('gyroADC', 3, 0, 0, 3, 0, 1), ('gyroUnfilt', 3, 0, 0, 3, 0, 1),
          ('accSmooth', 3, 0, 0, 3, 0, 1), ('imuQuaternion', 3, 0, 0, 3, 0, 1), ('debug', 8, 0, 0, 3, 0, 1), ('motor', 4, 5, 0, 3, 0, 0), ('servo', 8, 8, 6, 1, 6, 0), ('eRPM', 4, 0, 1, 1, 0, 0)]
HEADER = {'Firmware type': 'Betaflight', 'Firmware revision': 'Betaflight 2026.12.2 (abcdef012) STM32F405', 'Craft name': 'SAMPLE', 'DeviceUID': '0123456789abcdef01234567',
          'motorOutput': '48,2047', 'acc_1G': 2048, 'vbatref': 1600, 'looptime': 125, 'pid_process_denom': 1, 'motor_poles': 14, 'dshot_bidir': 1, 'debug_mode': 0, 'debug_mode_name': 'NONE',
          'blackbox_high_resolution': 0, 'rc_command_scale': 1000, 'rollPID': '45,80,30', 'pitchPID': '47,84,34', 'yawPID': '45,80,0', 'd_max': '40,46,0', 'pidsum_limit': 500, 'pidsum_limit_yaw': 400}


def frames(seconds, loop_us=125, every=None, den=4):
    """[(loop number, time in us)] of all frames, as the firmware chooses them. every = 32 ms of loops, den = 2 ** blackbox_sample_rate, 0 = only I frames."""
    every = every or max(1, 32000 // loop_us)
    return [(i, round(i * loop_us)) for i in range(int(seconds * 1e6 / loop_us)) if i % every == 0 or den and i % every % den == 0]


def uvb(v):
    v &= 0xffffffff
    out = bytearray()
    while v > 127:
        out.append(v & 127 | 128)
        v >>= 7
    out.append(v)
    return bytes(out)


def svb(v):
    v = (v + 2 ** 31) % 2 ** 32 - 2 ** 31
    return uvb((v << 1) ^ (v >> 31))


def three(v):
    fits = lambda n: all(-(1 << n - 1) <= x < 1 << n - 1 for x in v)
    if fits(2):
        return bytes([(v[0] & 3) << 4 | (v[1] & 3) << 2 | v[2] & 3])
    if fits(4):
        return bytes([0x40 | v[0] & 15, (v[1] & 15) << 4 | v[2] & 15])
    if fits(6):
        return bytes([0x80 | v[0] & 63, v[1] & 255, v[2] & 255])       # the upper bits of byte 2 and 3 are left over from the sign
    head, out = 0xc0, b''
    for i, x in enumerate(v):
        n = next(n for n in (1, 2, 3, 4) if -(1 << 8 * n - 1) <= x < 1 << 8 * n - 1)
        head |= n - 1 << 2 * i
        out += x.to_bytes(n, 'little', signed=True)
    return bytes([head]) + out


def four(v):
    head, bits = 0, ''
    for i, x in enumerate(v):
        x = (x + 32768) % 65536 - 32768
        k = 0 if x == 0 else 1 if -8 <= x < 8 else 2 if -128 <= x < 128 else 3
        head |= k << 2 * i
        if k:
            bits += format(x & (1 << 2 ** (k + 1)) - 1, f'0{2 ** (k + 1)}b')
    bits += '0' * (-len(bits) % 8)
    return bytes([head]) + bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


def group(v):
    return svb(v[0]) if len(v) == 1 else bytes([sum(1 << i for i, x in enumerate(v) if x)]) + b''.join(svb(x) for x in v if x)


def write(columns, header=None, events=(), slow=(), at=None, every=None, den=4, loop_us=125, t0=5000000, end=True):
    n = len(next(iter(columns.values())))
    every = every or max(1, 32000 // loop_us)
    at = at or frames((n + 1) * loop_us * (den or every) * 1.1 / 1e6 + 0.1, loop_us, every, den)[:n]
    if len(at) != n or any(len(c) != n for c in columns.values()):
        raise ValueError('columns of different length')
    head = {**HEADER, 'I interval': every, 'P interval': den, **(header or {})}
    F, known = [('loopIteration', 0, 1, 6, 9, 0), ('time', 0, 1, 2, 0, 0)], {'loopIteration', 'time'}
    for name, count, *rest in FIELDS:
        for i in range(count or 1):
            full = f'{name}[{i}]' if count else name
            known.add(full)
            if full in columns:
                F.append((full, *((11, 1, *rest[2:]) if full == 'motor[0]' else (0, 1, *rest[2:]) if full == 'rcCommand[3]' else rest)))
    if set(columns) - known:
        raise ValueError(f'no such field: {set(columns) - known}')
    names = [f[0] for f in F]
    text = ''.join(f'H Field {a}:{",".join(str(f[k]) for f in F)}\n' for a, k in (('I name', 0), ('I signed', 5), ('I predictor', 1), ('I encoding', 2), ('P predictor', 3), ('P encoding', 4)))
    text += ('H Field S name:flightModeFlags,stateFlags,failsafePhase,rxSignalReceived,rxFlightChannelsValid\nH Field S signed:0,0,0,0,0\nH Field S predictor:0,0,0,0,0\nH Field S encoding:1,1,7,7,7\n')
    out = bytearray(START + text.encode() + ''.join(f'H {k}:{v}\n' for k, v in head.items() if v is not None).encode())
    motor, ref, low = names.index('motor[0]') if 'motor[0]' in names else 0, int(head.get('vbatref') or 0), int(str(head['motorOutput']).split(',')[0])
    data = [[a[0] for a in at], [a[1] + t0 for a in at], *([int(x) for x in columns[k]] for k in names[2:])]
    code = {0: lambda v: svb(v[0]), 1: lambda v: uvb(v[0]), 3: lambda v: uvb(-v[0] & 0x3fff), 6: group, 7: three, 8: four, 9: lambda v: b''}
    p1 = p2 = None
    events, slow = sorted(events, key=lambda e: e[0]), sorted(slow, key=lambda e: e[0])

    def extras(k):
        while slow and slow[0][0] <= k:
            _, flags, state, *rest = slow.pop(0)
            out.extend(b'S' + uvb(flags) + uvb(state) + three(rest))
        while events and events[0][0] <= k:
            _, kind, *v = events.pop(0)
            out.extend(b'E' + {'beep': lambda: b'\0' + uvb(v[0]), 'disarm': lambda: b'\x0f' + uvb(v[0]), 'mode': lambda: b'\x1e' + uvb(v[0]) + uvb(v[1]), 'resume': lambda: b'\x0e' + uvb(v[0]) + uvb(v[1] + t0),
                               'adjustment': lambda: b'\x0d' + (bytes([v[0] | 128]) + struct.pack('<f', v[1]) if isinstance(v[1], float) else bytes([v[0]]) + svb(v[1]))}[kind]())
    for k, c in enumerate(zip(*data)):
        extras(k)
        full = c[0] % every == 0
        if not full and p1 is None:
            raise ValueError('a log, and a piece after a pause, starts with an I frame')
        out += b'I' if full else b'P'
        i = 0
        while i < len(F):
            e = F[i][2 if full else 4]
            size = 3 if e == 7 else 4 if e == 8 else 1
            if e == 6:
                while size < 8 and i + size < len(F) and F[i + size][2 if full else 4] == 6:
                    size += 1
            v = []
            for j in range(i, min(i + size, len(F))):
                q = F[j][1 if full else 3]
                s = p1[j] + p2[j] if q == 3 else 0
                v.append(c[j] - (0 if q in (0, 6) else p1[j] if q == 1 else 2 * p1[j] - p2[j] if q == 2 else (s // 2 if s >= 0 else -(-s // 2)) if q == 3
                                 else c[motor] if q == 5 else 1500 if q == 8 else ref if q == 9 else low))
            out += code[e](v + [0] * (size - len(v)))
            i += size
        p1, p2 = c, c if full else p1
        if k + 1 < n and at[k + 1][0] // every != at[k][0] // every:
            p1 = p2 = None
    extras(n)
    return bytes(out) + (b'E\xffEnd of log\0' if end else b'')


def flash(*parts, size=2048):
    """Several logs one behind the other as in flash memory: each starts at a multiple of `size`, the rest is 0xFF."""
    return b''.join(p + b'\xff' * (-len(p) % size) for p in parts)
