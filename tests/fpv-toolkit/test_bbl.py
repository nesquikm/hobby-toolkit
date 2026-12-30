"""Tests of bbl.py with invented logs. Run: python3 tests/fpv-toolkit/test_bbl.py"""
import contextlib, io, random, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path[:0] = [str(SCRIPTS), str(Path(__file__).resolve().parent)]
import bbl, bblwrite as W

ALL = [f'{n}[{i}]' if c else n for n, c, *_ in W.FIELDS for i in range(c or 1)]


def noise(n, names=ALL, seed=1):
    """Numbers of all sizes, so that every form of every encoding is used."""
    r = random.Random(seed)
    big = {'axisP': 30000, 'axisI': 9000000, 'setpoint': 1998, 'rcCommand': 1000, 'gyroADC': 2000, 'gyroUnfilt': 2000}
    out = {}
    for name in names:
        k = name.split('[')[0]
        lo, hi = {'motor': (48, 2047), 'vbatLatest': (900, 1700), 'eRPM': (0, 5000), 'servo': (1000, 2000), 'rssi': (0, 1023), 'amperageLatest': (-5, 9000)}.get(k, (-big.get(k, 500), big.get(k, 500)))
        v, col = (lo + hi) // 2, []
        for _ in range(n):
            v = r.choice((v, v + r.randint(-1, 1), v + r.randint(-7, 7), v + r.randint(-31, 31), v + r.randint(-120, 120), r.randint(lo, hi)))
            v = max(lo, min(hi, v))
            col.append(v)
        out[name] = col
    return out


class Files(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def put(self, data, name='a.bbl'):
        (self.dir / name).write_bytes(data)
        return self.dir / name

    def read(self, data, **kw):
        return bbl.pick(self.put(data), **kw)

    def stops(self, call, *words):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            call()
        self.assertEqual(e.exception.code, 2)
        for w in words:
            self.assertIn(w, err.getvalue())

    def run_(self, *argv, code=0):
        r = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'bbl.py'), *map(str, argv)], capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr


class Exact(Files):
    def same(self, columns, x):
        for k, v in columns.items():
            self.assertEqual(list(x.raw[k]), v, k)

    def test_every_field_and_rate(self):
        for loop, den in ((125, 4), (125, 1), (250, 2), (312, 4), (312, 8), (312, 2), (625, 2), (500, 0)):
            with self.subTest(loop=loop, den=den):
                c = noise(700, seed=loop + den)
                x = self.read(W.write(c, loop_us=loop, den=den))
                self.same(c, x)
                self.assertEqual((x.problems, x.end, len(x.parts)), ([], 'complete', 1))

    def test_few_fields(self):
        for names in (['gyroADC[0]'], ['vbatLatest', 'gyroADC[1]'], ['motor[0]', 'motor[1]', 'motor[2]', 'motor[3]', 'eRPM[0]']):
            c = noise(300, names)
            x = self.read(W.write(c, header={} if 'vbatLatest' in names else {'vbatref': None}))
            self.same(c, x)
            self.assertIsNone(x.get('debug[0]'))
            self.assertEqual(set(x.names), {'loopIteration', 'time', *names})

    def test_old_form_of_the_interval(self):
        c = noise(300)
        self.same(c, self.read(W.write(c, header={'P interval': '1/4'}, at=[(i, i * 125) for i in range(2000) if i % 256 == 0 or i % 256 % 4 == 0][:300])))

    def test_time_wraps(self):
        c = noise(900, ['gyroADC[0]'])
        x = self.read(W.write(c, t0=2 ** 32 - 100000))
        self.same(c, x)
        self.assertTrue(all(b > a for a, b in zip(x.t, x.t[1:])))
        self.assertEqual(x.problems, [])

    def test_motor_below_its_low_end(self):
        c = noise(300)
        c['motor[0]'][0] = c['motor[0]'][64] = 0
        self.same(c, self.read(W.write(c)))

    def test_high_resolution_wraps_16_bits(self):
        c = noise(300)
        c['setpoint[0]'] = [20000 if i // 7 % 2 else -20000 for i in range(300)]
        x = self.read(W.write(c, header={'blackbox_high_resolution': 1}))
        self.same(c, x)
        self.assertEqual(max(x.get('setpoint[0]')), 2000)


class Clock(Files):
    def test_uneven_steps(self):
        """3.2 kHz at 1/4: the median step says 800 Hz, the truth is 817 at 312 us."""
        x = self.read(W.write(noise(2600, ['gyroADC[0]']), loop_us=312, den=4))
        self.assertFalse(x.even)
        self.assertAlmostEqual(x.rate, 26 / (102 * 312e-6), delta=0.5)
        self.assertAlmostEqual(x.loop, 312e-6, delta=1e-8)
        self.assertTrue(self.read(W.write(noise(500, ['gyroADC[0]']), loop_us=125, den=4)).even)

    def test_pause(self):
        at = W.frames(1.0)
        keep = [a for a in at if a[0] < 2000 or a[0] >= 5120]
        n = len(keep)
        k = next(i for i, a in enumerate(keep) if a[0] >= 5120)
        c = noise(n)
        x = self.read(W.write(c, at=keep, events=[(k, 'resume', *keep[k])]))
        for name, v in c.items():
            self.assertEqual(list(x.raw[name]), v)
        self.assertEqual(x.parts, [(0, k), (k, n)])
        self.assertAlmostEqual(x.rate, 2000, delta=5)
        self.assertIn('paused 1 time', x.problems[0])


class Meaning(Files):
    def test_units(self):
        c = {'gyroADC[0]': [100] * 300, 'motor[0]': [1000] * 300, 'eRPM[0]': [2100] * 300, 'accSmooth[2]': [2048] * 300, 'vbatLatest': [1500] * 300, 'setpoint[3]': [350] * 300}
        x = self.read(W.write(c, header={'motor_poles': 12}))
        self.assertEqual((x.get('gyroADC[0]')[5], x.get('accSmooth[2]')[5], x.get('vbatLatest')[5], round(x.throttle()[5], 6)), (100, 1, 15, 0.35))
        self.assertAlmostEqual(x.get('eRPM[0]')[5], 583.33, places=1)       # 210000 eRPM / 6 pole pairs / 60

    def test_throttle_of_old_and_new_logs(self):
        c = {'rcCommand[3]': [1500] * 300}
        self.assertEqual(self.read(W.write(c, header={'rc_command_scale': None})).throttle()[0], 0.5)
        self.assertEqual(self.read(W.write({'rcCommand[3]': [500] * 300})).throttle()[0], 0.5)

    def test_chirp_has_another_number_in_each_version(self):
        for v, n, want in (('2025.12.5', 97, 'CHIRP'), ('2026.6.2', 96, 'CHIRP'), ('2026.6.2', 97, '97'), ('2025.12.5', 96, '96'), ('4.5.2', 96, '96')):
            x = self.read(W.write(noise(100, ['gyroADC[0]']), header={'Firmware revision': f'Betaflight {v} (abcdef012) STM32F405', 'debug_mode': n, 'debug_mode_name': None}))
            self.assertEqual(x.debug_mode, want, (v, n))

    def test_switches_have_other_numbers_in_each_version(self):
        """As in rc_modes.h of each version."""
        for v, air, flip in ('4.5.2', 20, 27), ('2025.12.5', 23, 30), ('2026.6.2', 24, 31), ('2026.12.2', 24, 31):
            x = self.read(W.write(noise(100, ['gyroADC[0]']), header={'Firmware revision': f'Betaflight {v} (abcdef012) STM32F405'}))
            self.assertEqual([[b for b in range(32) if x.mode(1 << b, n)] for n in ('AIRMODE', 'CRASHFLIP')], [[air], [flip]], v)
        x = self.read(W.write(noise(100, ['gyroADC[0]']), header={'Firmware revision': 'Betaflight 4.4.3 (abcdef012) STM32F405'}))
        self.assertIsNone(x.mode(1, 'AIRMODE'))

    def test_events_and_slow_frames(self):
        x = self.read(W.write(noise(400), slow=[(0, 1, 0, 0, 1, 1), (200, 3, 0, 1, 0, 1)], events=[(100, 'mode', 3, 1), (150, 'adjustment', 5, 77), (160, 'adjustment', 6, 0.5), (400, 'disarm', 1)]))
        self.assertEqual([e[1:] for e in x.events], [('mode', (3, 1)), ('adjustment', (5, 77)), ('adjustment', (6, 0.5)), ('disarm', 1), ('end', None)])
        self.assertEqual((x.slow[1][1]['failsafePhase'], x.slow[1][1]['rxSignalReceived']), (1, 0))
        self.assertTrue(x.mode(3, 'ANGLE') and x.mode(3, 'ARM') and not x.mode(3, 'HORIZON'))
        self.assertAlmostEqual(x.slow[1][0], x.t[200], places=3)


class Damaged(Files):
    def test_lost_bytes(self):
        """Bytes that were lost while writing: the rest is read, the place is told, and no wrong row is left in this case."""
        c = noise(3000, seed=4)
        d = W.write(c)
        k = len(d) // 2
        x = self.read(d[:k] + d[k + 90:])
        self.assertIn('damaged in 1 place', x.problems[0])
        self.assertGreater(len(x.t), 2800)
        self.assertEqual(len(x.parts), 2)
        good = set(zip(*c.values()))
        self.assertLessEqual(sum(r not in good for r in zip(*(x.raw[n] for n in c))), 1)

    def test_filler_in_the_middle_is_not_the_end(self):
        d = W.write(noise(3000))
        k = len(d) // 2
        x = self.read(d[:k] + b'\xff' * 400 + d[k + 400:])
        self.assertGreater(len(x.t), 2700)
        self.assertTrue(x.problems)

    def test_cut(self):
        d = W.write(noise(2000))
        x = self.read(d[:len(d) * 2 // 3])
        self.assertEqual(x.end, 'no end')
        self.assertEqual(len(x.problems), 1, x.problems)
        self.assertIn('stopped suddenly', x.problems[0])

    def test_false_end(self):
        c = noise(2000)
        d = W.write(c)
        k = d.index(b'I', len(d) // 2)
        x = self.read(d[:k] + b'E\xffxx' + d[k:])
        self.assertGreater(len(x.t), 1900)

    def test_several_logs(self):
        a, b, c = noise(300, seed=1), noise(900, seed=2), noise(200, seed=3)
        whole = W.write(a, loop_us=312)
        p = self.put(W.flash(whole[:-40], W.write(b), W.write(c)) + b'\xff' * 9000)
        x = [i.decode() for i in bbl.logs(p)]
        self.assertEqual([len(i.t) for i in x[1:]], [900, 200])
        self.assertEqual([i.end for i in x], ['no end', 'complete', 'complete'])
        self.assertEqual(bbl.pick(p).number, 2)
        self.assertEqual(list(bbl.pick(p, 3).raw['gyroADC[0]']), c['gyroADC[0]'])
        self.stops(lambda: bbl.pick(p, 4), 'no number 4')

    def test_empty_flash_does_not_make_a_log_long(self):
        p = self.put(W.flash(W.write(noise(900)), W.write(noise(200))) + b'\xff' * 900000)
        self.assertEqual(bbl.pick(p).number, 1)

    def test_senseless_header(self):
        for k, v in (('I interval', 'abc'), ('I interval', ''), ('I interval', '0'), ('I interval', '99999999999'), ('P interval', 'x'), ('P interval', '1/'), ('P interval', '-3'), ('P interval', '0/4')):
            with self.subTest(k=k, v=v):
                self.stops(lambda: self.read(W.write(noise(100), header={k: v})), 'frame interval')
        x = self.read(W.write({'eRPM[0]': [2100] * 300, 'accSmooth[2]': [2048] * 300}, header={'motor_poles': 0, 'acc_1G': 0}))
        self.assertAlmostEqual(x.get('eRPM[0]')[5], 500)
        self.assertEqual((x.get('accSmooth[2]')[5], len(x.problems)), (1, 2))

    def test_logs_share_the_file_in_memory(self):
        x = bbl.logs(self.put(W.flash(*[W.write(noise(100, seed=i)) for i in range(5)])))
        self.assertEqual(len({id(i.data) for i in x}), 1)
        self.assertEqual([(i.number, i.count) for i in x], [(i, 5) for i in range(1, 6)])

    def test_header_without_frames(self):
        """A header runs into the next log: it must not take over its settings."""
        d = W.write(noise(100))
        x = bbl.logs(self.put(d[:d.index(b'H Log start') if b'H Log start' in d else d.index(b'H motor')] + W.write(noise(100), header={'debug_mode': 77})))
        self.assertEqual(len(x), 2)
        self.assertNotEqual(getattr(x[0], 'h', {}).get('debug_mode'), '77')

    def test_what_is_no_log(self):
        self.stops(lambda: bbl.logs(self.put(b'hello')), 'no blackbox log')
        self.stops(lambda: bbl.logs(self.put(b'\xff' * 5000)), 'nothing was recorded')
        self.stops(lambda: bbl.logs(self.dir / 'missing.bbl'), 'cannot read')
        ok = W.write(noise(100))
        for a, b, words in ((b'Data version:2', b'Data version:1', 'data version 1'), (b'Betaflight 2026', b'INAV 2026', 'not a Betaflight log'), (b'encoding:1,1', b'encoding:1,10', 'does not know')):
            self.stops(lambda: self.read(ok.replace(a, b, 1)), words)


class Program(Files):
    def test_list(self):
        p = self.put(W.flash(W.write(noise(300), events=[(300, 'disarm', 4)]), W.write(noise(300))[:-60]))
        out = self.run_('list', p, code=1)
        self.assertIn('disarmed by switch', out)
        self.assertIn('no end mark', out)
        self.assertNotIn('!', self.run_('list', self.put(W.write(noise(300)), 'b.bbl')))

    def test_no_private_data(self):
        p = self.put(W.write(noise(200), header={'Craft name': 'SECRETNAME', 'Pilot name': 'SECRETNAME', 'GPS_home': 'SECRETNAME', 'Log start datetime': '2031-02-03T04:05:06.789+04:00', 'Build key': 'SECRETNAME'}))
        for a in (('list', p), ('header', p)):
            out = self.run_(*a)
            self.assertNotIn('SECRETNAME', out)
            self.assertNotIn('0123456789abcdef', out)
            self.assertNotIn('2031', out)

    def test_list_goes_on_after_a_file_that_is_no_log(self):
        out = self.run_('list', self.put(b'hello', 'x.bbl'), self.put(W.write(noise(300))), code=2)
        self.assertIn('no blackbox log', out)
        self.assertIn('2026.12.2', out)

    def test_csv(self):
        c = noise(300)
        p, out = self.put(W.write(c)), self.dir / 'x.csv'
        self.run_('csv', p, out)
        rows = out.read_text().split()
        self.assertEqual(len(rows), 301)
        self.assertIn('exists already', self.run_('csv', p, out, code=2))

    def test_wrong_use(self):
        for a in ((), ('list',), ('--nonsense',), ('list', 'x', '--nonsense')):
            self.run_(*a, code=2)
        self.assertIn('bbl.py list', self.run_('--help'))


if __name__ == '__main__':
    unittest.main()
