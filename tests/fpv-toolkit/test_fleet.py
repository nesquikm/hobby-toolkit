"""Tests of fleet.py. Synthetic data only, no network. Run: python3 tests/fpv-toolkit/test_fleet.py"""
import contextlib, io, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path.insert(0, str(SCRIPTS))
import fleet

A, B = '0123456789abcdef01234567', '89abcdef0123456789abcdef'
KEY = '0123456789abcdef0123456789abcdef'
GOOD = {
    'version': 1, 'backups': 'backups',
    'quads': {'whoop': {'name': 'small', 'controllers': {A: 'in the quad'}, 'retired': {B: 'burnt'}, 'build_options': ['USE_OSD_HD'], 'rf_mode': 27}},
    'radios': {'main': {'name': 'radio', 'volume': None, 'flight_counters': ['GV9'], 'models': {'model1.yml': 'Whoop'}}},
    'firmware': [{'id': 'whoop-bf', 'device': 'whoop', 'name': 'Betaflight', 'track': 'github:example/firmware', 'installed': '4.5.2', 'read': '2026-01-02 CLI', 'hold': None}],
}
CLI = f"""# version
# Betaflight / STM32F7X2 (S7X2) 4.5.2 Jan  5 2026 / 01:02:03 (abcdef123) MSP API: 1.46
# config rev: 1234567
# board: manufacturer_id: XXXX, board_name: EXAMPLEF7

# status
BUILD KEY: {KEY} (4.5.2)

# diff all
# Betaflight / STM32F7X2 (S7X2) 4.5.2 Jan  5 2026 / 01:02:03 (abcdef123) MSP API: 1.46
board_name EXAMPLEF7
mcu_id {A}
"""


def copy():
    return json.loads(json.dumps(GOOD))


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix='fleet test ')
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name).resolve()
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.dir)
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop('FPV_FLEET', None)

    def save(self, data, name='fleet.json'):
        f = self.dir / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(data if isinstance(data, str) else json.dumps(data), encoding='utf-8')
        return f

    def run_(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = fleet.main(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()


class File(Base):
    def test_good_file(self):
        self.save(GOOD)
        self.assertEqual(self.run_('check')[0], 0)
        code, out = self.run_('show')
        self.assertEqual(code, 0)
        for word in ('whoop', f'RETIRED controller {B}', 'USE_OSD_HD', '4.5.2'):
            self.assertIn(word, out)
        f = fleet.load()
        self.assertEqual(f.quad()[0], 'whoop')
        self.assertEqual(f.radio()[0], 'main')
        self.assertEqual(f.quad_dir('whoop'), self.dir / 'backups/quads/whoop')
        self.assertEqual(f.controller(A), ('whoop', 'in the quad', False))
        self.assertEqual(f.controller(B), ('whoop', 'burnt', True))
        self.assertIsNone(f.controller('f' * 24))

    def test_planted_faults(self):
        def put(*path):
            def change(d, value):
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = value
            return change
        quad, radio, row = ('quads', 'whoop'), ('radios', 'main'), ('firmware', 0)
        faults = [
            (put('version'), 2), (put('extra'), 1), (put('backups'), ''), (put('quads'), []), (put('firmware'), {}), (put('quads', 'Big Quad'), {'name': 'x'}),
            (put('quads', 'main'), {'name': 'x'}), (put('quads', 'other'), {'name': 'x', 'controllers': {A: 'twice'}}), (put('quads', 'other'), 'x'),
            (put(*quad, 'name'), ''), (put(*quad, 'controllers'), {A[:-1]: 'short'}), (put(*quad, 'controllers'), {A.upper(): 'capitals'}), (put(*quad, 'controllers'), [A]),
            (put(*quad, 'retired'), {A: 'also in use'}), (put(*quad, 'build_options'), 'USE_X'), (put(*quad, 'rf_mode'), '27'), (put(*quad, 'rf_mode'), True), (put(*quad, 'controler'), {}),
            (put(*radio, 'flight_counters'), ['GV16']), (put(*radio, 'volume'), 5), (put(*radio, 'models'), ['x']),
            (put(*row, 'id'), 'Has Space'), (put(*row, 'device'), 'nobody'), (put(*row, 'device'), ['whoop']), (put(*row, 'track'), 'example/firmware'), (put(*row, 'track'), 'url:http://x'),
            (put(*row, 'installed'), 4.5), (put(*row, 'read'), None), (put(*row, 'hold'), True), (put(*row, 'name'), None), (put('firmware'), [GOOD['firmware'][0]] * 2),
        ]
        for change, value in faults:
            d = copy()
            change(d, value)
            with self.subTest(value=value):
                self.assertTrue(fleet.problems(d))
                self.save(d)
                self.assertEqual(self.run_('check')[0], 1)
                self.assertEqual(self.run_('show')[0], 2)

    def test_broken_files(self):
        for text in ('{', '[]', '{"version": 1, "version": 1}', '{"version":1,"quads":{"a":{"name":"x"},"a":{"name":"y"}}}'):
            with self.subTest(text=text):
                self.save(text)
                self.assertNotEqual(self.run_('check')[0], 0)
                self.assertEqual(self.run_('show')[0], 2)

    def test_where_it_is_found(self):
        self.assertEqual(self.run_('show')[0], 2)
        self.save(GOOD)
        (self.dir / 'a/b').mkdir(parents=True)
        os.chdir(self.dir / 'a/b')
        self.assertEqual(fleet.load().file, self.dir / 'fleet.json')
        other = copy()
        other['quads']['whoop']['name'] = 'the other'
        self.save(other, 'other/fleet.json')
        os.environ['FPV_FLEET'] = str(self.dir / 'other')
        self.assertIn('the other', self.run_('show')[1])
        self.assertNotIn('the other', self.run_('show', '--fleet', str(self.dir))[1])
        self.assertNotIn('the other', self.run_('--fleet', str(self.dir / 'fleet.json'), 'show')[1])
        os.environ['FPV_FLEET'] = str(self.dir / 'missing')  # a wrong path must not fall back to another file
        self.assertEqual(self.run_('show')[0], 2)

    def test_which_one(self):
        d = copy()
        d['quads']['big'] = {'name': 'big'}
        self.save(d)
        f = fleet.load()
        for i in (None, 'nobody'):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                f.quad(i)

    def test_init(self):
        self.assertEqual(self.run_('init', 'new')[0], 0)
        self.assertEqual(self.run_('check', '--fleet', 'new')[0], 0)
        self.assertIn('empty', self.run_('show', '--fleet', 'new')[1])
        self.save(GOOD, 'new/fleet.json')
        self.assertEqual(self.run_('init', 'new')[0], 2)
        self.assertEqual(json.loads((self.dir / 'new/fleet.json').read_text()), GOOD)
        self.save('x', 'a-file')
        self.assertEqual(self.run_('init', 'a-file')[0], 2)

    def test_wrong_use(self):
        self.save(GOOD)
        for args in ((), ('show', '--nonsense'), ('show', '--fle', '.'), ('destroy',)):
            self.assertEqual(self.run_(*args)[0], 2)
        r = subprocess.run([sys.executable, str(SCRIPTS / 'fleet.py'), '--help'], stdout=subprocess.PIPE)
        self.assertEqual(r.returncode, 0)
        self.assertIn(b'fleet.py init', r.stdout)


class Cli(Base):
    def cli(self, text):
        self.save(text, 'paste.txt')
        return self.run_('cli', 'paste.txt')

    def test_complete(self):
        code, out = self.cli(CLI)
        self.assertEqual(code, 0, out)
        for word in (A, '4.5.2', 'EXAMPLEF7', KEY + '/json', 'abcdef123'):
            self.assertIn(word, out)
        self.assertNotIn('DIFFERENT', out)

    def test_windows_line_ends(self):
        self.assertEqual(self.cli('\ufeff' + CLI.replace('\n', '\r\n'))[0], 0)

    def test_utf16(self):
        (self.dir / 'wide.txt').write_bytes(CLI.encode('utf-16'))
        self.assertEqual(self.run_('cli', 'wide.txt')[0], 0)

    def test_known_and_retired(self):
        self.save(GOOD)
        self.assertIn('is quad whoop', self.cli(CLI)[1])
        self.assertIn('RETIRED in quad whoop', self.cli(CLI.replace(A, B))[1])
        self.assertIn('is not in', self.cli(CLI.replace(A, 'f' * 24))[1])

    def test_faults(self):
        for text, word in (('', 'NOT FOUND'), (CLI.replace('mcu_id ', 'mcu '), 'NOT FOUND'), (CLI.replace(A, A[:20]), 'cut off'), (CLI + f'mcu_id {B}\n', 'DIFFERENT'),
                           (CLI.replace('4.5.2', '4.5.1', 1), 'DIFFERENT'), (CLI.replace('Betaflight', 'Otherflight'), 'NOT FOUND'), (CLI.replace(KEY, KEY[:9]), 'not 32')):
            with self.subTest(word=word):
                code, out = self.cli(text)
                self.assertEqual(code, 1)
                self.assertIn(word, out)
        self.assertEqual(self.run_('cli', 'no-such-file')[0], 2)

    def test_nothing_is_written(self):
        f = self.save(GOOD)
        before = f.read_bytes()
        self.cli(CLI)
        self.assertEqual(f.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
