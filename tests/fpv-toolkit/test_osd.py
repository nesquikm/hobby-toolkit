"""Tests of osd.py. Synthetic data only. Run: python3 tests/fpv-toolkit/test_osd.py
With FPV_TEST_NETWORK=1 it also downloads Betaflight 2026.6.2 and 2026.12.2, builds the harness and draws (macOS, uv; a few minutes).
Set FPV_DATA to keep the downloads for the next run."""
import contextlib, io, json, os, shutil, stat, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path.insert(0, str(SCRIPTS))
import osd

A, B, C = '0123456789abcdef01234567', '89abcdef0123456789abcdef', 'aaaaaaaaaaaaaaaaaaaaaaaa'
COMMITS = {'2026.6.2': 'e0b7bb01b', '2026.12.2': 'f2dcc029b'}
ALL = 14336  # an element in all three OSD profiles


def pos(row, col):
    return ALL + row * 32 + (col & 31) + (1024 if col > 31 else 0)


def diff(version='2026.12.2', mcu=A, lines=(), feature='feature OSD', aux=None, board='SPEEDYBEEF405V4', maker='SPBE', end='save', commit=None):
    """A made-up `diff all` for a board that anybody can buy. ARM sits on AUX3 on purpose: no radio layout may be assumed."""
    aux = ['aux 0 0 2 1700 2100 0 0', 'aux 1 1 0 900 1300 0 0', 'aux 2 28 0 1700 2100 0 0', 'aux 3 35 3 1700 2100 0 0'] if aux is None else aux
    return '\n'.join(['# version', f'# Betaflight / STM32F405 (S405) {version} Jan 01 2026 / 00:00:00 ({commit or COMMITS.get(version, "abcdef012")}) MSP API: 1.48',
                      '# start the command batch', 'batch start', '# reset configuration to default settings', 'defaults nosave', f'board_name {board}', f'manufacturer_id {maker}',
                      f'mcu_id {mcu}', '# feature', feature, '# aux', *aux, '# master', 'set craft_name = SAMPLE', *lines,
                      *(l for p, n in (('profile', 4), ('rateprofile', 4), ('battery_profile', 3)) for l in (*(f'{p} {i}' for i in range(n)), f'# restore original {p} selection', f'{p} 0')),
                      '# save configuration', end, ''])


def stopped(test, call, *words):
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), test.assertRaises(SystemExit) as e:
        call()
    test.assertEqual(e.exception.code, 2)
    for w in words:
        test.assertIn(w, err.getvalue())


class Temp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name).resolve()

    def put(self, name, text):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')
        return p


class NewestFile(Temp):
    def setUp(self):
        super().setUp()
        self.fleet(controllers={A: 'in the quad'}, retired={B: 'burnt'})

    def fleet(self, **quad):
        self.put('fleet.json', json.dumps({'version': 1, 'quads': {'whoop': {'name': 'x', **quad}, 'five': {'name': 'y'}}}))

    def save(self, name, text=None, quad='whoop'):
        return self.put(f'backups/quads/{quad}/{name}', diff() if text is None else text)

    def pick(self, *names):
        for n in names:
            self.save(n)
        path, self.notes = osd.newest_diff(osd.fleet.load(self.dir), 'whoop')
        return path.name

    def test_date_then_number(self):
        self.assertEqual(self.pick('2026-01-02-after-z-diff-all.txt', '2026-01-03-after-a-diff-all.txt', '2025-12-31-3-x-diff-all.txt'), '2026-01-03-after-a-diff-all.txt')
        self.assertEqual(self.pick('2026-01-03-2-after-a-diff-all.txt', '2026-01-03-10-after-a-diff-all.txt', '2026-01-03-9-z-diff-all.txt'), '2026-01-03-10-after-a-diff-all.txt')

    def test_version_in_the_name_is_no_number(self):
        self.assertEqual(self.pick('2026-01-03-2026.12.2-update-diff-all.txt', '2026-01-03-2-osd-diff-all.txt'), '2026-01-03-2-osd-diff-all.txt')

    def test_named_by_hand_counts_as_in_quad_py(self):
        self.assertEqual(self.pick('2026-01-03-a-diff-all.txt', '2026-01-04-after-tuning.txt'), '2026-01-04-after-tuning.txt')
        r = subprocess.run([sys.executable, str(SCRIPTS / 'quad.py'), 'list', '--fleet', str(self.dir)], capture_output=True, text=True)
        self.assertIn('2026-01-04-after-tuning.txt', r.stdout)

    def test_other_files_do_not_count(self):
        self.save('2026-01-04-a-dump-all.txt', 'set x = 1')
        self.save('2026-01-05-other-quad.txt', quad='five')
        self.assertEqual(self.pick('2026-01-03-a-diff-all.txt', 'zz-diff-all.txt', '2026-01-04-restore-onto-2026.12.2.txt', 'README.md'), '2026-01-03-a-diff-all.txt')
        self.assertEqual(self.notes, [])

    def test_retired_controller_is_skipped(self):
        self.save('2026-02-01-burnt-diff-all.txt', diff(mcu=B))
        self.assertEqual(self.pick('2026-01-03-a-diff-all.txt'), '2026-01-03-a-diff-all.txt')

    def test_two_controllers_in_use_stop(self):
        self.fleet(controllers={A: 'in the quad', C: 'spare board'})
        self.save('2026-02-01-bench-diff-all.txt', diff(mcu=C))
        stopped(self, lambda: self.pick('2026-01-02-old-diff-all.txt', '2026-01-03-a-diff-all.txt'), '--diff', 'spare board', '2026-02-01-bench', 'in the quad', '2026-01-03-a')

    def test_same_date_and_number_stops(self):
        stopped(self, lambda: self.pick('2026-01-03-a-diff-all.txt', '2026-01-03-b-diff-all.txt'), '--diff', '2026-01-03-b')

    def test_doubts_are_told(self):
        self.save('2026-01-04-half-diff-all.txt', 'half a file')
        self.assertEqual(self.pick('2026-01-03-a-diff-all.txt'), '2026-01-03-a-diff-all.txt')
        self.assertIn('2026-01-04-half', self.notes[0])
        self.pick('2999-01-01-a-diff-all.txt')
        self.assertIn('future', self.notes[0])

    def test_nothing_there(self):
        stopped(self, self.pick, 'no saved')

    @unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'needs folder permissions')
    def test_folder_that_cannot_be_read(self):
        d = self.save('2026-01-03-a-diff-all.txt').parent
        d.chmod(0)
        self.addCleanup(d.chmod, 0o700)
        stopped(self, self.pick, 'cannot read')

    def test_utf16(self):
        p = self.dir / 'u.txt'
        p.write_bytes(diff().replace('\n', '\r\n').encode('utf-16'))
        self.assertEqual(osd.read_file(p), diff())


class Head(unittest.TestCase):
    def test_fields(self):
        fw = osd.firmware_of('# config rev: abc1234\n' + diff())
        self.assertEqual((fw['version'], fw['commit'], fw['board'], fw['maker'], fw['rev']), ('2026.12.2', 'f2dcc029b', 'SPEEDYBEEF405V4', 'SPBE', 'abc1234'))
        self.assertEqual(osd.firmware_of(diff().replace('\n', '\r\n'))['version'], '2026.12.2')

    def test_faults(self):
        stopped(self, lambda: osd.firmware_of('hello'), 'diff all')
        stopped(self, lambda: osd.firmware_of(diff() + diff('2026.6.2')), 'more than one')
        stopped(self, lambda: osd.firmware_of(diff().replace('board_name', 'x')), 'board_name')
        stopped(self, lambda: osd.firmware_of(diff(board='../../x')), 'strange')
        stopped(self, lambda: osd.firmware_of(diff('../x')), 'strange')

    def test_cli_lines(self):
        self.assertEqual(osd.read_cli('# set a = 1\n  set b = 2  # why\r\n\n\u00a0set c = 3\n'), ['set b = 2', 'set c = 3'])


class Arguments(Temp):
    def refuse(self, *argv):
        stopped(self, lambda: osd.main(list(argv)))

    def test_wrong_use(self):
        for argv in (['--nope'], ['--aux', '5'], ['--aux', '0=1500'], ['--aux', '5=9000'], ['--cells', '0'], ['--cells', 'x'], ['--grid', '5320'], ['--grid', '99x20'], ['--zones', 'other'],
                     ['--font', '../x'], ['--scen', 'flight'], ['a', 'b']):
            with self.subTest(argv):
                self.refuse(*argv)

    def test_good_values(self):
        a = osd.arguments(['whoop', '--aux', 'AUX5=1500', '--aux', '6=2000', '--grid', '50x18', '--cells', '6'])
        self.assertEqual((dict(a.aux), a.grid, a.cells), ({5: 1500, 6: 2000}, (50, 18), 6))

    def test_no_build_options(self):
        stopped(self, lambda: osd.main(['--diff', str(self.put('d.txt', diff()))]), 'options', 'fleet.json')

    def test_unknown_scene_and_quad(self):
        d = str(self.put('d.txt', diff()))
        stopped(self, lambda: osd.main(['--diff', d, '--scene', 'nope']), 'no scene nope')
        self.put('fleet.json', json.dumps({'version': 1, 'quads': {'whoop': {'name': 'x'}}}))
        stopped(self, lambda: osd.main(['other', '--fleet', str(self.dir)]), 'no quad "other"')
        stopped(self, lambda: osd.main(['--fleet', str(self.dir)]), 'no saved')
        stopped(self, lambda: osd.main(['--diff', str(self.dir / 'gone.txt')]), 'cannot read')

    def test_empty_paste(self):
        stopped(self, lambda: osd.main(['--diff', str(self.put('d.txt', diff())), '--paste', str(self.put('p.txt', '# nothing\n'))]), 'no CLI lines')

    def test_paste_that_erases_the_quad(self):
        d = str(self.put('d.txt', diff()))
        for line, word in (('defaults nosave', 'ALL settings'), ('Defaults', 'restarts at once')):
            stopped(self, lambda: osd.main(['--diff', d, '--option', 'USE_OSD_HD', '--paste', str(self.put('p.txt', f'batch start\n{line}\nset osd_vbat_pos = 1\nsave\n'))]), word)

    def test_scene_files(self):
        book = osd.read_scenes(self.put('s.json', json.dumps({'scenes': {'dive': {'title': 'Dive', 'steps': ['boot', {'run': 1}]}}})))
        self.assertIn('dive', book['scenes'])
        self.assertIn('flight', book['scenes'])
        for bad in ('{', '[]', '{"scenes": {"x": {"steps": []}}}', '{"scenes": {"x": {"title": "X", "steps": ["nope"]}}}', '{"scenes": {"../x": {"title": "X", "steps": []}}}'):
            with self.subTest(bad):
                stopped(self, lambda: osd.read_scenes(self.put('b.json', bad)), 'mistake in')

    def test_other_system_stops(self):
        with mock.patch.object(osd.sys, 'platform', 'linux'):
            stopped(self, osd.check_tools, 'macOS')


@unittest.skipUnless(shutil.which('git'), 'needs git')
class BuildOptions(Temp):
    def setUp(self):
        super().setUp()
        self.put('src/main/target/common.h', '#ifdef USE_OSD_HD\n#ifdef USE_OSD_SD\n#ifdef USE_GPS\n#ifdef USE_SERIALRX_CRSF\n#ifdef USE_WING\n#ifdef USE_VTX\n')
        subprocess.run(['git', 'init', '-q', str(self.dir)], check=True)
        subprocess.run(['git', 'add', '-A'], cwd=self.dir, check=True)
        self.put('work/options-9.9.9.json', json.dumps({'radioProtocols': [{'value': 'USE_SERIALRX_CRSF', 'key': 4097}], 'other': [{'value': 'USE_OSD_HD', 'key': 16417}, {'value': '', 'name': 'none'}]}))
        p = mock.patch.object(osd, 'WORK', self.dir / 'work')
        p.start()
        self.addCleanup(p.stop)

    def get(self, *o):
        return osd.options_for('9.9.9', self.dir, o)

    def test_numbers_and_names_give_the_same(self):
        want = ['USE_OSD_HD', 'USE_SERIALRX', 'USE_SERIALRX_CRSF', 'USE_TELEMETRY', 'USE_TELEMETRY_CRSF']
        self.assertEqual(self.get('16417', '4097'), want)
        self.assertEqual(self.get('USE_SERIALRX_CRSF', 'USE_OSD_HD', 'CLOUD_BUILD'), want)

    def test_faults(self):
        for o, word in ((('16417', '1'), 'not in the list'), (('USE_OSD_DH',), 'knows no'), (('osd',), 'no build option'), (('USE_GPS',), 'without a Betaflight OSD'),
                        (('USE_OSD_HD', 'USE_WING'), 'multirotors'), (('CLOUD_BUILD',), 'not known'), (('USE_OSD_HD -o x',), 'no build option')):
            with self.subTest(o):
                stopped(self, lambda: self.get(*o), word)


def frame(cells, rows=4, cols=30, t=0, clipped=0):
    """One picture as the harness prints it. cells: {(row, col): character}"""
    return {'frame': t, 'bytes': 100, 'clipped': clipped, 'rows': [''.join(f'{ord(cells.get((r, c), chr(0))):02x}00' for c in range(cols)) for r in range(rows)]}


def text(row, col, s):
    return {(row, col + i): ch for i, ch in enumerate(s)}


class FakeConfig:
    """Stands in for the simulated quad: each element is {cell: character}; `hidden` elements lose against the others."""

    def __init__(self, elements, own=None, clipped=()):
        self.elements, self.own, self.clipped = elements, own or {}, clipped
        self.layout = {'elements': [[n, 0, 0, 7] for n in elements]}

    def play(self, scene, macros, only=None, sweep=()):
        names = list(self.elements)
        shown = names if only is None else names[only:only + 1] if only >= 0 else []
        cells = dict(self.own)
        for n in shown:
            cells.update(self.elements[n])
        return osd.Screen([frame(cells, clipped=1 if only is not None and only >= 0 and names[only] in self.clipped else 0)], {}, set())


class Overlaps(unittest.TestCase):
    def check(self, elements, seen=None, zones=(), **kw):
        return osd.check_cells(FakeConfig(elements, **kw), {}, {}, set() if seen is None else seen, zones)

    def test_clean(self):
        seen = set()
        self.assertEqual(self.check({'vbat': text(1, 1, '4.1V'), 'current': text(1, 6, '10A')}, seen), [])
        self.assertEqual(seen, {'vbat', 'current'})

    def test_hidden_text_is_found(self):
        self.assertEqual(self.check({'vbat': text(1, 1, '4.1V'), 'current': text(1, 4, '10A')}), ['current and vbat overlap: row 1, column 4'])

    def test_wiped_by_padding(self):
        self.assertIn("part of vbat is wiped out by another element's empty padding: row 1, column 4", self.check({'vbat': text(1, 1, '4.1V'), 'current': text(1, 4, ' 10A')}))

    def test_off_the_screen(self):
        self.assertIn('fall off', self.check({'vbat': text(1, 1, 'x')}, clipped=('vbat',))[0])

    def test_zones_only_on_request(self):
        e = {'vbat': text(1, 1, '4.1V')}
        self.assertEqual(self.check(e), [])
        self.assertIn('own icons', self.check(e, zones=[(1, 2, 3)])[0])
        self.assertEqual(self.check(e, zones=[(1, 5, 9)]), [])

    def test_own_text_is_not_blamed_on_elements(self):
        found = self.check({'vbat': text(1, 1, 'x'), 'current': text(2, 1, 'y')}, own=text(3, 1, 'PAGE'))
        self.assertEqual(len(found), 1)
        self.assertIn('not checked: row 3, columns 1-4', found[0])

    def test_never_drawn(self):
        seen = set()
        self.check({'vbat': text(1, 1, 'x'), 'vtx': {}}, seen)
        self.assertEqual(seen, {'vbat'})

    def test_blinking(self):
        s = osd.Screen([frame(text(1, 1, 'LOW')), frame({}, t=500000)], {}, set())
        self.assertEqual(osd.blink_text(s), ['LOW'])
        self.assertEqual(osd.blink_text(osd.Screen([frame(text(1, 1, 'LOW'))] * 2, {}, set())), [])

    def test_no_picture_stops(self):
        stopped(self, lambda: osd.Screen([], {}, set()), 'no picture')


class Switches(unittest.TestCase):
    def config(self, *aux, hold=None, cells=1):
        c = osd.Config.__new__(osd.Config)
        c.aux, c.hold, c.state, c.cells = dict(enumerate(aux)), hold or {}, {}, cells
        return c

    def steps(self, c, *steps, macros=None):
        notes = set()
        return list(c.commands(steps, macros or {}, {}, {}, notes)), notes

    def test_finds_the_switch_of_this_quad(self):
        out, notes = self.steps(self.config((0, 2, 1700, 2100)), {'mode': {'ARM': 1}}, {'run': 1})
        self.assertEqual((out, notes), (['chan 6 2000', 'run 1', 'expect 0 1'], set()))

    def test_avoids_other_modes_and_narrow_ranges(self):
        c = self.config((1, 0, 900, 2100), (2, 0, 1300, 1700))
        aux = {}
        self.assertTrue(c.switch('ANGLE', 1, aux))
        self.assertFalse(1300 <= aux[1] < 1700)
        self.assertTrue(self.config((1, 0, 1050, 1100)).switch('ANGLE', 1, aux))
        self.assertEqual(aux[1], 1075)

    def test_missing_arm_is_a_problem_missing_airmode_a_note(self):
        _, notes = self.steps(self.config(), {'mode': {'ARM': 1, 'AIRMODE': 1}}, {'run': 1})
        self.assertEqual(notes, {'! this quad has no switch position for ARM on', 'this quad has no switch position for AIRMODE on'})

    def test_held_channel_moves_before_the_last_run_only(self):
        out, _ = self.steps(self.config(hold={5: 1500}), 'fly', {'run': 2}, macros={'fly': [{'run': 1}]})
        self.assertEqual(out, ['run 1', 'chan 8 1500', 'run 2'])
        out, _ = self.steps(self.config(hold={5: 1500}), 'boot', macros={'boot': [{'run': 1}, {'run': 2}]})
        self.assertEqual(out, ['run 1', 'chan 8 1500', 'run 2'])

    def test_cells(self):
        out, _ = self.steps(self.config(cells=6), {'set': {'volts': 3.5, 'mah': 100, 'g': 2}}, {'run': 1})
        self.assertEqual(out[:3], ['set volts 21.0', 'set mah 600', 'set g 2'])

    def test_unknown_step(self):
        stopped(self, lambda: self.steps(self.config(), {'jump': 1}), 'unknown step')


OK, BAD = {'cli': 'x set to 1', 'handled': True}, {'cli': '###ERROR IN set: INVALID VALUE Allowed range: 0 - 65535###', 'handled': True}
NAME, NONE = {'cli': '###ERROR IN set: INVALID NAME: y###', 'handled': True}, {'cli': '', 'handled': False}


class Paste(unittest.TestCase):
    def test_only_a_line_feed_ends_a_line(self):
        self.assertEqual(osd.read_cli('set a = 1\u2028set b = 2\x0b\x85\nsave\n'), ['set a = 1set b = 2', 'save'])

    def judge(self, *pairs):
        r, outcome = osd.judge_paste([l for l, _ in pairs], [a for _, a in pairs], ['set', 'batch', 'save', 'aux', 'resource', 'exit'], {'x', 'y'})
        return [s for _, s, _ in r], outcome

    def test_good(self):
        self.assertEqual(self.judge(('batch start', NONE), ('set x = 1', OK), ('save', NONE)), (['ok'] * 3, ''))

    def test_error_in_a_batch_blocks_save(self):
        states, outcome = self.judge(('batch start', NONE), ('set x = 99999', BAD), ('save', NONE))
        self.assertEqual(states, ['ok', 'bad', 'ok'])
        self.assertIn('NOT save', outcome)

    def test_error_without_a_batch_is_saved_by_half(self):
        for lines in ([('set x = 99999', BAD), ('save', NONE)], [('set x = 99999', BAD), ('batch start', NONE), ('save', NONE)]):
            states, outcome = self.judge(*lines)
            self.assertIn('bad', states)
            self.assertIn('WOULD save the other lines. Put `batch start` first', outcome)

    def test_second_save_keeps_the_good_half(self):
        self.assertIn('a later one WOULD save', self.judge(('batch start', NONE), ('set x = 99999', BAD), ('save', NONE), ('save', NONE))[1])
        self.assertIn('NOT save', self.judge(('batch start', NONE), ('set x = 99999', BAD), ('save', NONE), ('exit', NONE))[1])

    def test_values_that_are_read_as_something_else(self):
        """cli.c gives no error for these, so `batch start` does not stop the `save`."""
        took = lambda v: {'cli': f'x set to {v}', 'handled': True}
        for line, reply in (('set x', NONE), ('set', NONE), ('set *', NONE), ('set x =', took(0)), ('set x = abc', took(0)), ('set x = 12o4', took(12)), ('set x = 1,b', took('1,0'))):
            with self.subTest(line):
                reply = {**reply, 'handled': True}
                states, outcome = self.judge(('batch start', NONE), (line, reply), ('save', NONE))
                self.assertEqual(states, ['ok', 'misread', 'ok'])
                self.assertIn('WOULD save this paste, with the wrong lines', outcome)
                self.assertEqual(len(osd.judge_diff([line], [reply], ['set'], {'x'})), 1)
        for line, v in (('set x = 14883', 14883), ('set x=007', 7), ('set x = +5', 5), ('set x = -1', -1), ('set x = 1, 2,3', '1,2,3'), ('set x = on', 'ON'), ('set x = -', '-'), ('set x = My Quad', 'My Quad')):
            with self.subTest(line):
                self.assertEqual(self.judge((line, took(v)))[0], ['ok'])
        self.assertEqual(self.judge(('set zzz', {'cli': '', 'handled': True}))[0], ['bad'])      # no such name: the quad does answer with an error

    def test_no_save_and_after_save(self):
        self.assertIn('no `save`', self.judge(('set x = 1', OK))[1])
        self.assertEqual(self.judge(('save', NONE), ('set x = 1', OK))[0], ['ok', 'unreached'])

    def test_names(self):
        self.assertEqual(self.judge(('foo', NONE), ('set y = 1', NAME), ('set z = 1', NAME), ('resource x', NONE))[0], ['bad', 'unchecked', 'bad', 'unchecked'])

    def test_aux_read_differently(self):
        for line, answer in (('aux 0 0 6 1650 2150 0 0', 'aux 0 0 6 1650 2100 0 0'), ('aux 5 99 3 1700 2100 0 0', 'aux 5 0 3 1700 2100 0 0'), ('aux 5 1 3 1700 2100 0 99', 'aux 5 1 3 1700 2100 0 0'),
                             ('aux 5 1 3 1700', 'aux 5 0 0 900 900 0 0')):
            states, outcome = self.judge(('batch start', NONE), (line, {'cli': answer, 'handled': True}), ('save', NONE))
            self.assertEqual(states[1], 'misread', line)
            self.assertIn('WOULD save', outcome)            # no error, so the batch does not stop it
        self.assertEqual(self.judge(('aux 5 1 3 1700 2100', {'cli': 'aux 5 1 3 1700 2100 0 0', 'handled': True}))[0], ['ok'])

    def test_profile_and_feature_read_differently(self):
        """cli.c reads the number with atoi() and takes the first feature that starts with the text."""
        commands = ['batch', 'save', 'aux', 'adjrange', 'feature', 'profile', 'rateprofile', 'battery_profile']
        for line, answer, state in (('profile x', 'profile 0', 'misread'), ('rateprofile 2x', 'rateprofile 2', 'misread'), ('battery_profile 1 2', 'battery_profile 1', 'misread'), ('profile 2', 'profile 2', 'ok'),
                                    ('RateProfile  1', 'rateprofile 1', 'ok'), ('profile 9', '###ERROR IN profile: PROFILE OUTSIDE OF [0..3]###', 'bad'), ('profile', 'profile 1', 'misread'), ('rateprofile', 'rateprofile 0', 'misread'),
                                    ('battery_profile', 'battery_profile 0', 'misread'), ('aux', 'aux 0 0 0 900 900 0 0', 'misread'), ('adjrange', '', 'misread'), ('feature', 'Enabled: OSD Available: GPS', 'misread'),
                                    ('feature list', 'Enabled: OSD Available: GPS', 'misread'), ('feature OS', 'Enabled OSD', 'misread'), ('feature -', 'AlreadyDisabled RX_PPM', 'misread'), ('feature osd', 'AlreadyEnabled OSD', 'ok'),
                                    ('feature -GPS', 'Disabled GPS', 'ok'), ('feature GP', 'Unavailable GPS', 'misread')):
            with self.subTest(line):
                r, outcome = osd.judge_paste(['batch start', line, 'save'], [NONE, {'cli': answer, 'handled': True}, NONE], commands, set())
                self.assertEqual(r[1][1], state)
                self.assertEqual('WOULD save this paste, with the wrong lines' in outcome, state == 'misread')

    def test_saved_file_with_a_missing_option(self):
        lines = ['set osd_gps_sats_pos = 1', 'set gyro_x = 1', 'set osd_old_pos = 1', 'board_name X']
        r = osd.judge_diff(lines, [NAME, NAME, NAME, NONE], ['set'], {'osd_gps_sats_pos', 'gyro_x'})
        self.assertEqual(len(r), 2)
        self.assertIn('build options', r[0])
        self.assertIn('osd_old_pos', r[1])


    def test_feature_that_was_not_built_in(self):
        no = {'cli': 'Unavailable GPS', 'handled': True}
        for line, state in (('feature GPS', 'absent'), ('feature -GPS', 'ok')):
            r, outcome = osd.judge_paste(['batch start', line, 'save'], [NONE, no, NONE], ['feature', 'batch', 'save'], set())
            self.assertEqual((r[1][1], outcome), (state, ''))
            self.assertEqual(len(osd.judge_diff([line], [no], ['feature'], set())), state == 'absent')


class Licence(unittest.TestCase):
    def test_harness_carries_its_notice(self):
        folder = SCRIPTS / 'harness'
        self.assertIn('GNU GENERAL PUBLIC LICENSE', (folder / 'LICENSE').read_text()[:200])
        files = sorted(folder.glob('*.[ch]'))
        self.assertEqual(len(files), 4)
        for f in files:
            self.assertTrue(f.read_text().startswith('// SPDX-License-Identifier: GPL-3.0-or-later'), f.name)


class WithoutPillow(Temp):
    def test_clear_message(self):
        """A Python without Pillow: -S leaves out every installed package."""
        r = subprocess.run([sys.executable, '-S', str(SCRIPTS / 'osd.py'), '--diff', str(self.put('d.txt', diff())), '--option', 'USE_OSD_HD'], capture_output=True, text=True,
                           env={**os.environ, 'FPV_DATA': str(self.dir)})
        self.assertEqual((r.returncode, r.stdout), (2, ''))
        self.assertIn('uv run', r.stderr)

    def test_cache_folder(self):
        for data, want in ((str(self.dir), self.dir / 'osd'), ('', Path.home().resolve() / '.cache/fpv-toolkit/osd')):
            r = subprocess.run([sys.executable, '-B', '-c', 'import osd; print(osd.WORK)'], capture_output=True, text=True, cwd=SCRIPTS, env={**os.environ, 'FPV_DATA': data})
            self.assertEqual(r.stdout.strip(), str(want))

    def test_help(self):
        r = subprocess.run([sys.executable, '-S', str(SCRIPTS / 'osd.py'), '--help'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn('Exit code', r.stdout)


GOOD_HD = [f'set osd_vbat_pos = {pos(18, 1)}', f'set osd_link_quality_pos = {pos(17, 1)}', f'set osd_warnings_pos = {pos(15, 20)}', f'set osd_ah_pos = {pos(3, 24)}']
GPS = ['gps_speed', 'gps_lon', 'gps_lat', 'gps_sats', 'home_dir', 'home_dist', 'flight_dist', 'altitude']
GOOD_GPS = [f'set osd_{n}_pos = {pos(i + 1, 2)}' for i, n in enumerate(GPS)] + [f'set osd_warnings_pos = {pos(15, 20)}']
GOOD_SD = [f'set osd_vbat_pos = {pos(12, 1)}', f'set osd_link_quality_pos = {pos(11, 1)}', f'set osd_warnings_pos = {pos(10, 9)}']


@unittest.skipUnless(os.environ.get('FPV_TEST_NETWORK') and sys.platform == 'darwin' and shutil.which('uv'), 'downloads and builds Betaflight: set FPV_TEST_NETWORK=1 (macOS, uv)')
class RealBetaflight(Temp):
    """The plugin runs from a write-protected copy in a folder with spaces, as an installed one might."""

    @classmethod
    def setUpClass(cls):
        t = tempfile.TemporaryDirectory()
        cls.root = Path(t.name).resolve() / 'plug in'
        shutil.copytree(SCRIPTS, cls.root / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
        cls.data = os.environ.get('FPV_DATA') or str(Path(t.name).resolve() / 'da ta')
        everything = [cls.root, *cls.root.rglob('*')]
        cls.files = sorted(everything[1:])
        for p in everything:
            p.chmod(p.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))

        def clean():
            for p in everything:
                p.chmod(p.stat().st_mode | stat.S_IWUSR)
            t.cleanup()
        cls.addClassCleanup(clean)

    def run_osd(self, *argv, options=('USE_OSD_HD', 'USE_SERIALRX_CRSF', 'USE_DSHOT'), code=0, stdin='', python=()):
        given = [x for o in options for x in ('--option', o)]
        env = {k: v for k, v in os.environ.items() if k not in ('FPV_FLEET', 'PYTHONDONTWRITEBYTECODE')}
        r = subprocess.run(['uv', 'run', '-q', *python, '--script', str(self.root / 'scripts/osd.py'), *map(str, argv), *given, '--out', str(self.dir / 'o ut')], capture_output=True, text=True,
                           input=stdin, cwd=self.dir, env={**env, 'FPV_DATA': self.data})
        self.assertEqual(r.returncode, code, r.stdout[-3000:] + r.stderr)
        self.assertEqual(sorted(p for p in self.root.rglob('*')), self.files, 'the script wrote into the plugin folder')
        return r.stdout + r.stderr

    def test_digital_clean_both_versions(self):
        for v in COMMITS:
            with self.subTest(v):
                out = self.run_osd('--diff', self.put('d.txt', diff(v, lines=GOOD_HD)), '--cells', '6')
                for want in ('53 columns x 20 rows', '22.7v', 'LOW BATTERY', 'CRASH FLIP', 'STATS', 'nothing found'):
                    self.assertIn(want, out)
                for name in ('sheet', 'flight-now', 'low-battery-now', 'turtle-now', 'post-flight-now'):
                    self.assertGreater((self.dir / 'o ut' / f'{name}.png').stat().st_size, 1000)

    def test_background(self):
        """The meadow leans and climbs like the plain sky and floor, fills the whole picture, and is the same every time."""
        views = [(v, speed) for v in ((14, 6), (-8, 4), (40, 12), (171, 24), (0, 0), (-90, 0), (0, 90), (0, -90), (180, -60)) for speed in (0, 44)]
        code = f"""if True:
            import sys; sys.dont_write_bytecode = True; sys.path.insert(0, {str(self.root / 'scripts')!r})
            import backdrop, osd
            osd.pillow()
            for (roll, pitch), speed in eval(sys.argv[1]):
                size, state = (480, 270), dict(roll=roll, pitch=pitch, speed_kmh=speed)
                img, flat = backdrop.backdrop(size, state), osd.plain_backdrop(size, state)
                backdrop.view.cache_clear()
                assert img.tobytes() == backdrop.backdrop(size, state).tobytes(), 'not the same twice'
                assert min(max(p) for p in img.getdata()) > 15, ('a black hole', state)
                seen = [(p[2] > p[1], q == (112, 128, 142)) for p, q in zip(img.getdata(), flat.getdata())]
                if abs(pitch) < 30:
                    assert sum(a == b for a, b in seen) > 0.8 * len(seen), ('sky and ground are not where they belong', state, sum(a == b for a, b in seen) / len(seen))
            import resource
            print('fine', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 20)"""
        def look(part):       # three views in one process, six processes at a time
            return subprocess.run(['uv', 'run', '-q', '--no-project', '--with', 'pillow>=11.3,<13', 'python', '-c', code, repr(part)], capture_output=True, text=True, cwd=self.dir, timeout=240)
        with ThreadPoolExecutor(6) as pool:
            for r in pool.map(look, [views[i::6] for i in range(6)]):
                self.assertRegex(r.stdout, r'^fine \d+$', r.stderr)
                self.assertLess(int(r.stdout.split()[1]), 600, 'too much memory')

    def test_plain(self):
        d = self.put('d.txt', diff(lines=GOOD_HD))
        self.run_osd('--diff', d, '--cells', '6', '--scene', 'low-battery')
        meadow = (self.dir / 'o ut/low-battery-now.png').stat().st_size
        self.run_osd('--diff', d, '--cells', '6', '--scene', 'low-battery', '--plain')
        self.assertLess((self.dir / 'o ut/low-battery-now.png').stat().st_size, meadow / 5)

    def test_python_39(self):
        self.run_osd('--diff', self.put('d.txt', diff(lines=GOOD_HD)), '--cells', '6', '--scene', 'low-battery', python=('--python', '3.9'))

    def test_gps_both_versions(self):
        for v in COMMITS:
            with self.subTest(v):
                options = ('USE_OSD_HD', 'USE_SERIALRX_CRSF', 'USE_DSHOT', 'USE_GPS', 'USE_MAG', 'USE_ALTITUDE_HOLD', 'USE_POSITION_HOLD', 'USE_PINIO', 'USE_VTX', 'USE_LED_STRIP')
                out = self.run_osd('--diff', self.put('d.txt', diff(v, lines=GOOD_GPS, feature='feature OSD\nfeature GPS')), '--cells', '6', '--scene', 'low-battery', options=options)
                for want in ('-123.4567890', '12.3456789', '180', '1.48', '31.0', 'nothing found'):
                    self.assertIn(want, out)

    def test_gps_lines_without_the_option_are_reported(self):
        out = self.run_osd('--diff', self.put('d.txt', diff(lines=GOOD_GPS, feature='feature OSD\nfeature GPS')), '--cells', '6', '--scene', 'low-battery', code=1)
        self.assertIn('GPS elements need USE_GPS', out)
        self.assertIn('a line of the saved file was not taken: feature GPS', out)

    def test_analog_both_versions(self):
        for v in COMMITS:
            with self.subTest(v):
                d = self.put('d.txt', diff(v, lines=GOOD_SD))
                out = self.run_osd('--diff', d, '--cells', '4', '--camera', 'ntsc', options=('USE_OSD_SD', 'USE_SERIALRX_CRSF'))
                self.assertIn('30 columns x 13 rows', out)
                self.assertNotIn('baud', out)
                self.assertIn('30 columns x 16 rows', self.run_osd('--diff', d, '--cells', '4', '--camera', 'pal', '--scene', 'low-battery', options=('USE_OSD_SD', 'USE_SERIALRX_CRSF')))
                self.assertIn('AUTO', self.run_osd('--diff', d, '--cells', '4', '--scene', 'low-battery', options=('USE_OSD_SD', 'USE_SERIALRX_CRSF'), code=1))

    def test_other_grid(self):
        d = self.put('d.txt', diff(lines=GOOD_HD))
        out = self.run_osd('--diff', d, '--cells', '6', '--grid', '50x18', '--scene', 'low-battery', code=1)
        self.assertIn('50 columns x 18 rows', out)
        self.assertIn('outside the 50x18 grid', out)  # row 18 of 0 to 17
        self.assertIn('link_quality and vbat overlap', out)
        self.assertIn('53x20 grid only', self.run_osd('--diff', d, '--cells', '6', '--grid', '50x18', '--zones', 'dji', code=2))

    def test_paste_with_faults(self):
        d = self.put('d.txt', diff(lines=GOOD_HD))
        good = f'batch start\nset osd_current_pos = {pos(16, 1)}\nsave\n'
        out = self.run_osd('--diff', d, '--cells', '6', '--paste', '-', '--scene', 'low-battery', stdin=good)
        self.assertIn('3 of 3 lines accepted', out)
        self.assertIn('switched on by the paste: current', out)
        self.assertTrue((self.dir / 'o ut/low-battery-with-the-paste.png').exists())
        out = self.run_osd('--diff', d, '--cells', '6', '--paste', '-', '--scene', 'low-battery', stdin=good.replace(str(pos(16, 1)), str(pos(18, 4))), code=1)
        self.assertIn('current and vbat overlap', out)
        out = self.run_osd('--diff', d, '--cells', '6', '--paste', '-', '--scene', 'low-battery', stdin='batch start\nset osd_vbat_pos = 99999\nset osd_vbatt_pos = 1\nset dyn_notch_count = 4\nsave\n', code=1)
        self.assertEqual(out.count('REFUSED'), 2)
        self.assertIn('not checked here: set dyn_notch_count', out)
        self.assertIn('would NOT save', out)
        for paste, wants in (('batch start\nset osd_current_pos\nset dyn_notch_count\nset osd_rssi_pos =\nset osd_tim1 = x\naux 5 99 3 1700 2100 0 0\nsave\n',
                              ('2 of 7 lines', 'changes nothing', 'osd_rssi_pos = 0', 'osd_tim1 = 0', 'aux 5 0 3', 'WOULD save this paste')),
                             ('batch start\nprofile x\nrateprofile\nrateprofile 2x\nfeature OS\nfeature\nprofile 1\nsave\n', ('3 of 8 lines', 'read this as: profile 0', 'read this as: rateprofile 2', 'read this as: feature OSD')),
                             ('set osd_nope = 1\nset osd_current_pos = 1\nsave\n', ('REFUSED', 'WOULD save the other lines'))):
            self.run_osd('--diff', d, '--cells', '6', '--paste', '-', '--scene', 'low-battery', stdin=paste, code=1)
            report = (self.dir / 'o ut/report.txt').read_text()
            for w in wants:
                self.assertIn(w, report)
        self.assertNotIn(str(self.dir), report)          # no folder of the user in a file that may be shared

    def test_zones(self):
        d = self.put('d.txt', diff(lines=GOOD_HD + [f'set osd_current_pos = {pos(5, 44)}']))
        self.assertIn('--zones dji', self.run_osd('--diff', d, '--cells', '6', '--scene', 'low-battery'))
        self.assertIn('current sits where the goggles', self.run_osd('--diff', d, '--cells', '6', '--scene', 'low-battery', '--zones', 'dji', code=1))

    def test_held_switch(self):
        lines = [*GOOD_HD, f'set osd_flymode_pos = {pos(12, 1)}']
        aux = ['aux 0 0 2 1700 2100 0 0', 'aux 1 1 4 900 1300 0 0', 'aux 2 2 4 1300 1700 0 0']
        d = self.put('d.txt', diff(lines=lines, aux=aux))
        self.assertIn('ANGL', self.run_osd('--diff', d, '--cells', '6', '--scene', 'low-battery'))
        out = self.run_osd('--diff', d, '--cells', '6', '--scene', 'low-battery', '--aux', '5=1500')
        self.assertIn('HOR', out.split('== checks')[0])
        self.assertIn('AUX5   1300-1700  HORIZON', out)

    def test_turtle_is_left_out_without_a_switch(self):
        out = self.run_osd('--diff', self.put('d.txt', diff(lines=GOOD_HD, aux=['aux 0 0 2 1700 2100 0 0'])), '--cells', '6')
        self.assertIn('left out: turtle', out)
        self.assertIn('no switch position for ARM', self.run_osd('--diff', self.put('d.txt', diff(lines=GOOD_HD, aux=[])), '--cells', '6', '--scene', 'low-battery', code=1))

    def test_warnings_about_the_file(self):
        whole = diff(lines=GOOD_HD)
        hole = whole[:whole.index('set osd_ah_pos')] + whole[whole.index('profile 2\n'):]
        for text_, cells, want in ((diff(lines=GOOD_HD, end=''), ['--cells', '6'], 'cut off'), (hole, ['--cells', '6'], 'missing in the middle: profile 0, profile 1'),
                                   (whole.replace('defaults nosave', 'defaults'), ['--cells', '6'], 'DANGEROUS LINE'), (whole.replace(f'mcu_id {A}\n', ''), ['--cells', '6'], 'no mcu_id'), (diff(lines=GOOD_HD, commit='abcdef012'), ['--cells', '6'], 'commit abcdef012'), (diff(lines=GOOD_HD), [], 'Give --cells')):
            with self.subTest(want):
                self.assertIn(want, self.run_osd('--diff', self.put('d.txt', text_), *cells, '--scene', 'low-battery', code=1))
        out = self.run_osd('--diff', self.put('d.txt', diff(lines=GOOD_HD)), '--cells', '6', '--scene', 'post-flight')
        self.assertIn('NOT checked', out)
        self.assertNotIn('nothing found', out)

    def test_fleet(self):
        self.put('fleet.json', json.dumps({'version': 1, 'quads': {
            'whoop': {'name': '75 mm whoop', 'controllers': {A: 'in the quad'}, 'retired': {B: 'burnt'}, 'build_options': ['16417', 'USE_SERIALRX_CRSF'], 'rf_mode': 27}, 'other': {'name': 'other'}}}))
        folder = 'backups/quads/whoop/'
        self.put(folder + '2026-01-02-first-diff-all.txt', diff(lines=GOOD_HD))
        new = self.put(folder + '2026-01-02-2-second-diff-all.txt', diff(lines=GOOD_HD))
        old = self.put(folder + '2026-02-02-burnt-diff-all.txt', diff(mcu=B, lines=GOOD_HD))
        out = self.run_osd('whoop', '--cells', '1', '--scene', 'low-battery', options=())
        for want in ('75 mm whoop', f'config: {new.name} (controller: in the quad)', 'q27:100'):
            self.assertIn(want, out)
        self.assertNotIn(A, out)
        self.put(folder + '2026-01-02-3-third-diff-all.txt', diff(lines=GOOD_HD).replace('profile 1\n', '', 1))
        out = self.run_osd('whoop', '--cells', '1', '--scene', 'low-battery', options=(), code=1)
        self.assertIn('the saved file: a part is missing in the middle: profile 1', out)
        self.assertNotIn('nothing found', out)
        self.assertIn('RETIRED', self.run_osd('whoop', '--diff', old, '--cells', '1', '--scene', 'low-battery', options=(), code=1))
        self.assertIn('not in the fleet file', self.run_osd('whoop', '--diff', self.put('c.txt', diff(mcu=C, lines=GOOD_HD)), '--cells', '1', '--scene', 'low-battery', options=(), code=1))

    def test_refusals(self):
        for text_, options, want in ((diff(lines=GOOD_HD, feature='feature -OSD'), ('USE_OSD_HD',), 'OSD feature is off'), (diff(board='NOSUCHBOARD'), ('USE_OSD_HD',), 'NOSUCHBOARD'),
                                     (diff('2099.1.0'), ('USE_OSD_HD',), 'cannot get Betaflight 2099.1.0'), (diff(), ('USE_OSD_HD', 'USE_FLIGHT_PLAN', 'USE_GPS'), 'Missing: flightPlan'),
                                     (diff(), ('USE_OSD_HD', 'USE_PITOT'), 'Missing: pitot')):
            with self.subTest(want):
                self.assertIn(want, self.run_osd('--diff', self.put('d.txt', text_), '--cells', '6', options=options, code=2))
        self.assertFalse([p for p in Path(self.data, 'osd').glob('part-*')], 'half-finished work was left in the cache')


if __name__ == '__main__':
    unittest.main()
