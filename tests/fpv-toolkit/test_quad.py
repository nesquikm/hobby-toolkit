#!/usr/bin/env python3
"""Tests for quad.py: planted faults and clean cases, all data invented, no network.
  python3 test_quad.py
The 4.x output follows the printing order of cli.c at 4.3.2 and 4.5.2. It was never seen on a real quad."""
import datetime, json, os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts/quad.py'
A, B, C, OLD, NEW = '0123456789abcdef01234567', 'aaaabbbbccccdddd00001111', '1111222233334444ddddeeee', '89abcdef0123456701234567', 'ffff0000ffff0000ffff0000'
STAMP = {'2026.12.2': 'STM32G47X (SG47) 2026.12.2 Dec  1 2026', '2026.6.2': 'STM32G47X (SG47) 2026.6.2 Sep  1 2026', '4.5.2': 'STM32F7X2 (S7X2) 4.5.2 Jun 10 2024',
         '4.4.3': 'STM32F7X2 (S7X2) 4.4.3 Nov 14 2023', '4.3.2': 'STM32F7X2 (S7X2) 4.3.2 Mar 26 2023'}
TODAY = datetime.date.today().isoformat()


def diff(mcu=A, version='2026.12.2', master=(), pid=(), rate=(), stored=(0, 0), name='Testbird', counts=None):
    """A complete `diff all`, CRLF, as the CLI prints it."""
    recent = version.startswith('2026')
    pids, rates = counts or ((3, 6) if version.startswith('4.3') else (4, 4))
    L = ['# version', f'# Betaflight / {STAMP[version]} / 12:00:00 (abcdef123) MSP API: 1.46']
    L += ['# config: YES'] if version < '4.5' else ['# config rev: 1234567']
    L += ['', '# start the command batch', 'batch start', '', '# reset configuration to default settings', 'defaults nosave', '', 'board_name TESTBOARD', 'manufacturer_id TEST',
          f'mcu_id {mcu}', 'signature ', '', f'# name: {name}', '', '# feature', 'feature -RX_PARALLEL_PWM', 'feature OSD', '']
    L += ['# serial', 'serial UART7 2048 230400 38400 0 19200' if recent else 'serial 6 2048 230400 38400 0 19200', '', '# aux', 'aux 0 0 6 1650 2050 0 0', 'aux 1 1 7 1025 1275 0 0', '']
    L += ['# master', 'set acc_calibration = 1,2,3,1', 'set motor_poles = 22', *master, '']
    for n in range(pids):
        L += [f'profile {n}', ''] + ([f'# profile {n}', 'set p_pitch = 50', *pid, ''] if n == 0 else [])
    L += ['# restore original profile selection', f'profile {stored[0]}', '']
    for n in range(rates):
        L += [f'rateprofile {n}', ''] + ([f'# rateprofile {n}', 'set roll_srate = 60', *rate, ''] if n == 1 else [])
    L += ['# restore original rateprofile selection', f'rateprofile {stored[1]}', '']
    if recent:
        for n in range(3):
            L += [f'battery_profile {n}', ''] + (['# battery_profile 0', 'set vbat_max_cell_voltage = 433', ''] if n == 0 else [])
        L += ['# restore original battery_profile selection', 'battery_profile 0', '']
    return ('\r\n'.join(L + ['# save configuration', 'save']) + '\r\n# ').encode()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='fleet with space '))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.fleet({'whoop': {'name': '75 mm whoop', 'controllers': {A: 'in the quad', C: 'spare'}, 'retired': {OLD: 'burnt'}}, 'five': {'name': '5 inch', 'controllers': {B: 'in the quad'}}})

    def fleet(self, quads):
        (self.tmp / 'fleet.json').write_text(json.dumps({'version': 1, 'quads': quads}))

    def run_(self, *a, stdin=None):
        env = {k: v for k, v in os.environ.items() if k != 'FPV_FLEET' and not k.startswith('GIT_')}
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, a)], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(self.tmp), env=env)
        self.assertNotIn(b'Traceback', r.stderr, r.stderr.decode())
        return r.returncode, (r.stdout + r.stderr).decode()

    def put(self, name, data, quad='whoop'):
        p = self.tmp / 'backups/quads' / quad / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def paste(self, data, name='paste.txt'):
        p = self.tmp / name
        p.write_bytes(data)
        return p

    def files(self):
        return sorted(p.relative_to(self.tmp / 'backups/quads').as_posix() for p in (self.tmp / 'backups').rglob('*') if p.is_file()) if (self.tmp / 'backups').exists() else []


class Check(Base):
    def bad(self, data, text):
        code, out = self.run_('check', self.paste(data))
        self.assertEqual(code, 1, out)
        self.assertIn(text, out)
        if 'controller' not in out.split('!', 1)[1].lower():         # an unknown or retired board can still have a complete file
            self.assertNotIn('no cut found', out)
        code, out = self.run_('save', self.paste(data), '--why', 'x')
        self.assertEqual((code, self.files()), (1, []), out)
        self.assertIn('NOT SAVED', out)

    def test_clean(self):
        code, out = self.run_('check', self.paste(diff()))
        self.assertEqual(code, 0, out)
        self.assertIn('no cut found', out)
        self.assertIn('quad "whoop"', out)
        self.assertNotIn('not tested', out)
        code, out = self.run_('check', '-', stdin=diff())
        self.assertEqual(code, 0, out)

    def test_older_versions(self):
        for v, counts in (('4.5.2', None), ('4.4.3', None), ('4.3.2', (3, 6)), ('4.3.2', (2, 3))):
            d = diff(version=v, counts=counts)
            code, out = self.run_('check', self.paste(d))
            self.assertEqual(code, 0, out)
            self.assertIn('not tested on hardware', out)
            self.assertNotIn('battery_profile', out)
            self.assertEqual(self.run_('check', self.paste(d.replace(b'\r\nrateprofile 2\r\n', b'\r\n')))[0], 1)
            self.assertEqual(self.run_('check', self.paste(d[:-20]))[0], 1)

    def test_battery_profiles_needed_from_2026_6(self):
        for v in ('2026.6.2', '2026.12.2'):
            self.bad(re.sub(rb'battery_profile 0\r\n.*?(?=# save conf)', b'', diff(version=v), flags=re.S), 'battery_profile')

    def test_every_cut(self):
        """Cut the paste after any line, or take any one heading line out: never a clean answer."""
        L = diff().split(b'\r\n')
        sys.path.insert(0, str(SCRIPT.parent))
        sys.dont_write_bytecode = True
        import quad
        for n in range(1, len(L) - 2):
            self.assertTrue(quad.problems(quad.parse('x', b'\r\n'.join(L[:n]))), f'cut after line {n}')
        for n, l in enumerate(L):
            if re.match(rb'(profile|rateprofile|battery_profile) |save$|mcu_id|defaults|batch|# Betaflight|# master|# restore', l):
                self.assertTrue(quad.problems(quad.parse('x', b'\r\n'.join(L[:n] + L[n + 1:]))), f'without {l}')
        for a in range(2, len(L) - 3):          # a hole of ten lines that takes a heading with it
            hole = L[a:a + 10]
            if any(re.match(rb'(rateprofile|profile|battery_profile) ', l) for l in hole):
                self.assertTrue(quad.problems(quad.parse('x', b'\r\n'.join(L[:a] + L[a + 10:]))), f'hole at {a}')

    def test_faults(self):
        d = diff()
        self.bad(d.replace(b'save\r\n# ', b''), 'the last line is not `save`')
        self.bad(d[400:], 'the start is missing')
        self.bad(d.replace(A.encode(), A[:20].encode()), 'mcu_id is damaged')
        self.bad(d.replace(b'batch start\r\n', b''), 'no `batch start`')
        self.bad(d.replace(b'set motor_poles = 22', b'set motor_po'), 'no complete, known settings')
        self.bad(d.replace(b'set motor_poles = 22', b'zzz 12'), 'no complete, known settings')
        self.bad(d.replace(b'set motor_poles = 22', b'set motor_poles = 22\r\nset motor_poles = 26'), 'twice in one section')
        self.bad(d.replace(b'feature OSD', b'###ERROR IN diff: CORRUPTED CONFIG: x = 1###'), 'the CLI reported')
        self.bad(d.replace(b'defaults nosave', b''), 'NOT a restore file')
        self.bad(d.replace(b'Betaflight /', b'Otherflight /'), 'from Otherflight')
        self.bad(b'', 'NOT a restore file')

    def test_more_than_one_output(self):
        d = diff()
        self.bad(d + b'\r\n' + d, '2 `diff all` in one file')
        self.bad(b'batch start\r\nset motor_poles = 26\r\nsave\r\n' + d, 'does not prove')
        self.bad(b'###ERROR IN save: PLEASE FIX ERRORS THEN \'SAVE\'###\r\n' + d, 'NOTHING WAS SAVED')
        self.bad(d + b'\r\nset motor_poles = 26', 'after')
        self.bad(d + b'\r\nset motor_poles = 26\r\nsave', '2 lines stand after the first `save`')
        self.bad(d + b'\r\n# version\r\n# batch start\r\n# set motor_poles = 26\r\n', 'another output follows')
        self.bad(d.replace(b'# save configuration\r\nsave\r\n# ', b'') + d.replace(b'# version\r\n', b''), 'two outputs run into each other')

    def test_defaults_that_would_erase_the_quad(self):
        for l in (b'defaults', b'defaults noto default settisave', b'defaults no save', b'defaults nosave group_id 5'):
            self.bad(diff().replace(b'defaults nosave', l), 'DANGEROUS LINE')
        self.bad(diff().replace(b'# feature\r\n', b'defaults\r\n# feature\r\n'), 'DANGEROUS LINE')

    def test_batch_and_save_must_be_exact(self):
        self.bad(diff().replace(b'batch start', b'batch star'), 'no `batch start`')
        self.bad(diff().replace(b'# master\r\n', b'batch end\r\n# master\r\n'), 'no complete, known settings')
        self.bad(diff().replace(b'# master\r\n', b'save noreboot\r\n# master\r\n'), 'no complete, known settings')

    def test_lines_of_fixed_length(self):
        for good in ('aux 2 13 4 1300 1700 0 0', 'adjrange 0 0 3 900 2100 12 3 0 0', 'serial UART1 64 115200 57600 0 115200', 'serial 20 1 115200 57600 0 38400', 'vtx 0 4 0 0 0 900 1300', 'rxrange 0 1015 1985',
                     'rxfail 2 h', 'rxfail 5 s 1500'):
            put = lambda l: diff().replace(b'# master\r\n', l.encode() + b'\r\n# master\r\n')
            code, out = self.run_('check', self.paste(put(good)))
            self.assertEqual(code, 0, out)
            if good != 'rxfail 2 h':
                self.bad(put(good.rsplit(' ', 1)[0]), 'no complete, known settings')

    def test_lines_that_lost_their_end(self):
        put = lambda l: diff().replace(b'# master\r\n', l.encode() + b'\r\n# master\r\n')
        for good in ('resource MOTOR 1 B07', 'resource LED_STRIP 1 NONE', 'timer B07 AF2', 'timer B07 NONE', 'dma ADC 1 0', 'dma pin B07 NONE', 'led 0 3,4:NE:CTO:6', 'led 1 5,2::C:3', 'color 2 30,10,255',
                     'mode_color 6 1 3', 'servo 1 1000 2000 1500 -100 2', 'smix 0 4 0 -100 0 0 100 0', 'smix reverse 1 2 r', 'mmix 0  1.000 -1.000  0.500 -1.000', 'map TAER1234', 'mixer HEX6X', 'beeper -GYRO_CALIBRATED',
                     'beacon RX_LOST', 'feature GPS', 'vtxtable bands 2', 'vtxtable band 1 MY_BAND  M CUSTOM  5700 5720', 'vtxtable powervalues 1 2', 'waypoint insert 0 1.0000000 2.0000000 500 300 FLYOVER 0 ORBIT 0 AUTO'):
            code, out = self.run_('check', self.paste(put(good)))
            self.assertEqual(code, 0, out)
        for cut in ('resource MOTOR 1', 'resource MOTOR', 'resource MOTOR 1 B', 'resource MOTOR 1 NON', 'timer B07', 'timer B07 AF', 'dma ADC 1', 'dma pin B07', 'led 0', 'led 0 3,4:NE:CTO:', 'color 2 30,10', 'mode_color 6 1',
                    'servo 1 1000', 'smix 0 4 0', 'smix', 'mmix 0  1.000 -1.000  0.500 -1.0', 'map AE', 'mixer', 'beeper', 'beacon', 'feature', 'feature -', 'vtxtable band 1 MY_BAND  M', 'vtxtable bands', 'waypoint insert 0 1.0',
                    'profile', 'rateprofile x', 'battery_profile 1x'):
            with self.subTest(cut):
                self.bad(put(cut), 'no complete, known settings')

    def test_damaged_characters_and_glued_lines(self):
        two = ('set align_board_roll = 180', 'set align_board_yaw = 45')
        good = diff(master=two)
        for a, b in ((b'180\r\nset', b'180set'), (b'= 45', b'= 4\xff'), (b'= 45', '= 4\u200b5'.encode()), (b'= 45', b'= 4\x005'), (b'= 45', b'= 4\x1c5'), (b'= 45', b'= 45 # x'),
                     (b'aux 1 1 7', b'aux 1 1\x0b7'), (b'aux 1 1 7', b'aux 1\t1 7'), (b'motor_poles = 22', b'motor_poles = 2\r2'), (b'set motor_poles', b'set\tmotor_poles'), (b'feature OSD', 'feature OSD\u00a0'.encode())):
            self.assertIn(a, good)
            self.bad(good.replace(a, b, 1), 'no complete, known settings')
        self.bad(diff(master=['set craft_name = Birdset motor_poles = 14']), 'no complete, known settings')
        for name in ('My Bird #2', 'Κόρακας'):
            self.assertEqual(self.run_('check', self.paste(diff(master=['set craft_name = ' + name])))[0], 0)

    def test_two_lines_for_one_slot(self):
        self.bad(diff().replace(b'aux 1 1 7', b'aux 0 1 7'), 'twice in one section')
        for x, y in (('timer A00 AF1', 'timer A00 AF2'), ('smix 0 4 0 -100 0 0 100 0', 'smix 0 4 0 100 0 0 100 0'), ('map TAER1234', 'map AETR1234'), ('mixer HEX6X', 'mixer QUADX'), ('vtxtable bands 2', 'vtxtable bands 3'),
                     ('vtxtable powervalues 25 200', 'vtxtable powervalues 25 400'), ('vtxtable band 1 A A CUSTOM 5700', 'vtxtable band 1 A A CUSTOM 5720'), ('feature GPS', 'feature -GPS'), ('beeper RX_LOST', 'beeper -RX_LOST')):
            with self.subTest(x):
                self.bad(diff().replace(b'# master\r\n', f'{x}\r\n{y}\r\n# master\r\n'.encode()), 'twice in one section')
                self.assertEqual(self.run_('check', self.paste(diff().replace(b'# master\r\n', f'{x}\r\n{x}\r\n# master\r\n'.encode())))[0], 0)

    def test_glued_vtxtable_lines(self):
        for l in ('vtxtable powervalues 25 200vtxtable powerlabels 25 200', 'vtxtable band 1 A A CUSTOM 5700vtxtable band 2 B B CUSTOM 5720', 'vtxtable powerlabels 25 200set osd_vbat_pos = 2433', 'vtxtable powerlabels 25 200vtx 0 1 0 0 0 900 1000'):
            self.bad(diff().replace(b'# master\r\n', l.encode() + b'\r\n# master\r\n'), 'no complete, known settings')

    def test_unknown_and_retired(self):
        self.bad(diff(NEW), NEW)
        self.bad(diff(OLD), 'RETIRED CONTROLLER (burnt). NEVER')

    def test_encodings(self):
        for d in (b'\xef\xbb\xbf' + diff(), diff().decode().encode('utf-16'), diff().replace(b'\r', b'')):
            self.assertEqual(self.run_('check', self.paste(d))[0], 0)

    def test_wrong_use(self):
        p = self.paste(diff())
        for a in (['check', self.tmp / 'none.txt'], ['check', p, '--fast'], ['compare', p, p, p], ['save', p], [], ['check', p, '--fleet', self.tmp / 'no'], ['compare', '-', p]):
            self.assertEqual(self.run_(*a, stdin=b'')[0], 2, a)
        self.assertEqual(self.run_('--help')[0], 0)
        (self.tmp / 'fleet.json').unlink()
        code, out = self.run_('check', p)
        self.assertEqual(code, 2)
        self.assertIn('No fleet.json', out)


class Save(Base):
    def test_exact_bytes_and_numbers(self):
        p = self.paste(diff())
        for n, why in enumerate(('after new rates', 'After new rates!', 'after 2026.12.2 restore')):
            code, out = self.run_('save', p, '--why', why)
            self.assertEqual(code, 0, out)
            self.assertEqual(len(self.files()), n + 1)
        self.assertEqual(self.files(), sorted(f'whoop/{TODAY}{x}-diff-all.txt' for x in ('-after-new-rates', '-2-after-new-rates', '-3-after-2026.12.2-restore')))
        for f in self.files():
            self.assertEqual((self.tmp / 'backups/quads' / f).read_bytes(), diff())
        self.assertIn('same settings as', out)

    def test_stdin_and_right_folder(self):
        code, out = self.run_('save', '-', '--why', 'first', stdin=diff(B))
        self.assertEqual((code, self.files()), (0, [f'five/{TODAY}-first-diff-all.txt']), out)
        code, out = self.run_('save', '-', '--why', 'first', '--quad', 'whoop', stdin=diff(C))
        self.assertEqual((code, len(self.files())), (0, 2), out)

    def test_number_counts_hand_made_names(self):
        self.put(f'{TODAY}-by-hand-diff-all.txt', diff(C))
        self.put(f'{TODAY}-7-by-hand-diff-all.txt', diff(C))
        self.run_('save', '-', '--why', 'x', stdin=diff())
        self.assertIn(f'whoop/{TODAY}-8-x-diff-all.txt', self.files())

    def test_wrong_quad(self):
        code, out = self.run_('save', '-', '--why', 'x', '--quad', 'five', stdin=diff(A))
        self.assertEqual((code, self.files()), (1, []), out)
        self.assertIn('belongs to "whoop"', out)
        self.assertEqual(self.run_('save', '-', '--why', 'x', '--quad', 'nope', stdin=diff(A))[0], 2)
        self.assertEqual(self.files(), [])

    def test_only_a_clean_one(self):
        for d, text in ((b'# status\r\nMCU G47X Clock=170MHz\r\n' + diff(), 'other text stands before'), (diff() + b'\r\n# version\r\nsomething', 'another output follows')):
            code, out = self.run_('save', '-', '--why', 'x', stdin=d)
            self.assertEqual((code, self.files()), (1, []), out)
            self.assertIn(text, out)
        code, out = self.run_('save', '-', '--why', 'x', stdin=b"Entering CLI Mode, type 'exit' to reboot, or 'help'\r\n\r\n# diff all\r\n\r\n" + diff())
        self.assertEqual(code, 0, out)

    def test_utf16_is_not_stored(self):
        code, out = self.run_('save', '-', '--why', 'x', stdin=diff().decode().encode('utf-16'))
        self.assertEqual((code, self.files()), (1, []), out)
        self.assertIn('UTF-8', out)

    def test_fresh_quad_without_master(self):
        """Allowed for the first file only, and said aloud. Later the same gap means a lost part."""
        d = re.sub(rb'# master\r\n.*?(?=profile 0)', b'', diff(), flags=re.S)
        code, out = self.run_('save', '-', '--why', 'fresh', stdin=d)
        self.assertEqual((code, len(self.files())), (1, 1), out)
        self.assertIn('! no `# master` heading', out)
        self.run_('save', '-', '--why', 'set up', stdin=diff())
        code, out = self.run_('save', '-', '--why', 'x', stdin=d)
        self.assertEqual((code, len(self.files())), (1, 2), out)
        self.assertIn('NOT SAVED', out)

    def test_names(self):
        for why, want in (('2 packs flown', 'after-2-packs-flown'), ('../../evil', 'evil'), ('restore-onto 2026.12.2', 'restored-onto-2026.12.2'), ('after x diff all', 'after-x')):
            shutil.rmtree(self.tmp / 'backups', ignore_errors=True)
            code, out = self.run_('save', '-', '--why', why, stdin=diff())
            self.assertEqual((code, self.files()), (0, [f'whoop/{TODAY}-{want}-diff-all.txt']), out)
        shutil.rmtree(self.tmp / 'backups')
        for why in ('', '...', 'μετά την πτήση'):
            self.assertEqual(self.run_('save', '-', '--why', why, stdin=diff())[0], 2)
        self.assertEqual(self.files(), [])

    def test_already_there_and_later_dates(self):
        p = self.put('2020-01-01-x-diff-all.txt', diff())
        code, out = self.run_('save', p, '--why', 'x')
        self.assertEqual((code, len(self.files())), (1, 1), out)
        self.put('2999-01-01-x-diff-all.txt', diff())
        code, out = self.run_('save', '-', '--why', 'x', stdin=diff())
        self.assertEqual((code, len(self.files())), (1, 3))
        self.assertIn('later date', out)

    @unittest.skipIf(os.name == 'nt' or hasattr(os, 'geteuid') and os.geteuid() == 0, 'needs folder permissions')
    def test_folder_not_writable(self):
        d = self.tmp / 'backups/quads/whoop'
        d.mkdir(parents=True)
        d.chmod(0o500)
        try:
            code, out = self.run_('save', '-', '--why', 'x', stdin=diff())
        finally:
            d.chmod(0o700)
        self.assertEqual((code, self.files()), (1, []))
        self.assertIn('NOT SAVED', out)

    def test_never_overwrites(self):
        """Two saves at the same moment: the second must fail, not replace the first."""
        self.put(f'{TODAY}-x-diff-all.txt', b'the first')
        code = "import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import quad; quad.dated = lambda n: None; sys.exit(quad.main(['save', '-', '--why', 'x']))"
        r = subprocess.run([sys.executable, '-c', code, str(SCRIPT.parent)], input=diff(), stdout=subprocess.PIPE, cwd=str(self.tmp), env={k: v for k, v in os.environ.items() if k != 'FPV_FLEET'})
        self.assertEqual(r.returncode, 1)
        self.assertIn(b'NOT SAVED', r.stdout)
        self.assertEqual((self.tmp / f'backups/quads/whoop/{TODAY}-x-diff-all.txt').read_bytes(), b'the first')

    def test_plugin_folder_stays_clean(self):
        """The plugin folder is read only at run time: no __pycache__ in it."""
        plugin = self.tmp / 'a plugin'
        plugin.mkdir()
        for n in ('quad.py', 'fleet.py'):
            shutil.copy(str(SCRIPT.parent / n), str(plugin))
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
        subprocess.run([sys.executable, str(plugin / 'quad.py'), '--fleet', str(self.tmp), 'list'], stdout=subprocess.DEVNULL, check=False, env=env)
        self.assertEqual(sorted(p.name for p in plugin.iterdir()), ['fleet.py', 'quad.py'])


class Compare(Base):
    def test_changes(self):
        o = self.paste(diff(master=['set osd_warn = ON'], stored=(0, 0)), 'o.txt')
        n = self.paste(diff(pid=['set d_pitch = 40'], rate=['set pitch_srate = 70'], stored=(1, 2)).replace(b'feature OSD', b'feature -OSD').replace(b'1650 2050', b'1600 2050'), 'n.txt')
        code, out = self.run_('compare', o, n)
        self.assertEqual(code, 0, out)
        for x in ('  osd_warn: ON -> (not listed)', '[profile 0] d_pitch: (not listed) -> 40', '[rateprofile 1] pitch_srate: (not listed) -> 70', 'feature OSD: on -> off',
                  'aux 0: 0 6 1650 2050 0 0 -> 0 6 1600 2050 0 0', 'stored profile: 0 -> 1   THE QUAD STARTS', '(stored rateprofile: 0 -> 2', '6 settings differ'):
            self.assertIn(x, out)

    def test_same_in_another_order(self):
        d = diff()
        e = d.replace(b'set acc_calibration = 1,2,3,1\r\nset motor_poles = 22', b'set motor_poles  =  22\r\n\r\nset acc_calibration = 1,2,3,1').replace(b'\r', b'')
        code, out = self.run_('compare', self.paste(d, 'o.txt'), self.paste(e, 'n.txt'))
        self.assertEqual(code, 0)
        self.assertIn('No setting differs. ', out)

    def test_same_value_in_another_profile(self):
        d = diff()
        e = d.replace(b'profile 0\r\n\r\n# profile 0\r\n', b'profile 0\r\n\r\nprofile 1\r\n\r\n# profile 1\r\n', 1).replace(b'\r\n\r\nprofile 1\r\n\r\nprofile 2', b'\r\n\r\nprofile 2')
        code, out = self.run_('compare', self.paste(d, 'o.txt'), self.paste(e, 'n.txt'))
        self.assertIn('[profile 1] p_pitch: (not listed) -> 50', out)

    def test_bad_input_is_never_clean(self):
        p = self.paste(diff(), 'o.txt')
        for a, b in ((p, self.paste(diff()[:-12], 'n.txt')), (self.paste(diff()[:-12], 'n.txt'), p)):
            code, out = self.run_('compare', a, b)
            self.assertEqual(code, 1, out)
            self.assertIn('INCOMPLETE OR UNUSABLE', out)

    def test_two_boards_and_retired(self):
        code, out = self.run_('compare', self.paste(diff(A), 'o.txt'), self.paste(diff(C), 'n.txt'))
        self.assertEqual(code, 0)
        self.assertIn('two different controllers. acc_calibration', out)
        code, out = self.run_('compare', self.paste(diff(OLD), 'o.txt'), self.paste(diff(A), 'n.txt'))
        self.assertEqual(code, 1)
        self.assertIn('RETIRED CONTROLLER', out)

    def test_across_versions(self):
        code, out = self.run_('compare', self.paste(diff(version='4.5.2'), 'o.txt'), self.paste(diff(), 'n.txt'))
        self.assertEqual(code, 0, out)
        self.assertIn('different firmware', out)
        self.assertIn('serial 6: 2048', out)
        self.assertNotIn('stored battery_profile', out)

    def test_finds_the_one_before(self):
        self.put('2026-01-01-a-diff-all.txt', diff(master=['set x = 1']))
        b = self.put('2026-01-02-b-diff-all.txt', diff(master=['set x = 2']))
        c = self.put('2026-01-02-2-c-diff-all.txt', diff(master=['set x = 3']))
        self.put('2026-01-02-3-other-board-diff-all.txt', diff(C))
        self.put('2026-01-03-restore-onto-2026.12.2.txt', diff(master=['set x = 9']))
        for new, old in ((b, '01-01-a-'), (c, '01-02-b-'), (self.paste(diff()), '02-2-c-'), (self.paste(diff(), '2026-01-02-paste.txt'), '02-2-c-'), ('-', '02-2-c-')):
            code, out = self.run_('compare', new, stdin=diff())
            self.assertEqual(code, 0, out)
            self.assertIn(old, out.splitlines()[0])
        self.assertIn('the pasted text', out)
        self.assertEqual(self.run_('compare', self.paste(diff(B)))[0], 2)

    def test_passes_over_a_damaged_one_aloud(self):
        self.put('2026-01-01-a-diff-all.txt', diff())
        self.put('2026-01-02-b-diff-all.txt', diff()[:-12])
        self.put('2026-01-03-c-diff-all.txt', diff().replace(b'mcu_id ' + A.encode(), b''))
        code, out = self.run_('compare', self.paste(diff()))
        self.assertIn('passed over, not usable: backups/quads/whoop/2026-01-02-b', out)
        self.assertIn('perhaps newer: backups/quads/whoop/2026-01-03-c', out)
        self.assertIn('old: backups/quads/whoop/2026-01-01-a', out)

    def test_later_date_is_told(self):
        """It is taken as the one before, or left out: the order is not sure either way."""
        self.put('2026-01-01-a-diff-all.txt', diff())
        self.assertEqual(self.run_('compare', self.paste(diff()))[0], 0)
        self.put('2999-01-01-x-diff-all.txt', diff(C))          # another controller
        self.assertEqual(self.run_('compare', self.paste(diff()))[0], 0)
        self.put('2999-01-02-x-diff-all.txt', diff())
        new = self.put('2026-01-02-b-diff-all.txt', diff())
        for f, old in ((self.paste(diff()), '2999-01-02-x'), (new, '2026-01-01-a')):
            code, out = self.run_('compare', f)
            self.assertEqual(code, 1, out)
            self.assertRegex(out, '! .*2999-01-02-x.*in the future')
            self.assertRegex(out, 'old: .*' + old)

    def test_tie(self):
        """Two files of one day without numbers: ask, do not guess. With git, the commit decides."""
        self.put('2026-01-01-zz-diff-all.txt', diff(master=['set x = 1']))
        code, out = self.run_('list')
        self.put('2026-01-01-aa-diff-all.txt', diff(master=['set x = 2']))
        code, out = self.run_('compare', self.paste(diff()))
        self.assertEqual(code, 2, out)
        self.assertIn('Cannot tell', out)
        code, out = self.run_('list')
        self.assertIn('nothing tells which one came last', out)

    @unittest.skipUnless(shutil.which('git'), 'no git')
    def test_git_decides_a_tie(self):
        def git(*a, day='01'):
            env = {**os.environ, 'GIT_AUTHOR_DATE': f'2026-02-{day}T12:00:00Z', 'GIT_COMMITTER_DATE': f'2026-02-{day}T12:00:00Z', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull}
            subprocess.run(['git', '-C', str(self.tmp), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *a], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        git('init')
        self.put('2026-01-01-zz-diff-all.txt', diff(master=['set x = 1']))
        git('add', '-A')
        git('commit', '-m', 'one')
        self.put('2026-01-01-aa-diff-all.txt', diff(master=['set x = 2']))
        git('add', '-A')
        git('commit', '-m', 'two', day='02')
        git('mv', 'backups/quads/whoop/2026-01-01-zz-diff-all.txt', 'backups/quads/whoop/2026-01-01-yy-diff-all.txt')
        git('commit', '-m', 'renamed, still the older one', day='03')
        code, out = self.run_('compare', self.paste(diff()))
        self.assertEqual(code, 0, out)
        self.assertIn('2026-01-01-aa-', out.splitlines()[0])


class List(Base):
    def test_clean(self):
        for q, m in (('whoop', A), ('whoop', C), ('five', B)):
            self.put(f'2026-01-01-{m[:4]}-diff-all.txt', diff(m), q)
            self.put(f'2026-01-02-{m[:4]}-diff-all.txt', diff(m), q)
        code, out = self.run_('list')
        self.assertEqual(code, 0, out)
        self.assertEqual((out.count('2026-01-02-'), out.count('2026-01-01-')), (3, 0))

    def test_retired(self):
        for q, m in (('whoop', A), ('whoop', C), ('five', B), ('whoop', OLD)):
            self.put(f'2026-01-01-{m[:4]}-diff-all.txt', diff(m), q)
        code, out = self.run_('list')
        self.assertEqual(code, 0, out)
        self.assertRegex(out, f'!!! RETIRED controller {OLD}.*NEVER restore')

    @unittest.skipIf(os.name == 'nt' or hasattr(os, 'geteuid') and os.geteuid() == 0, 'needs folder permissions')
    def test_folder_that_cannot_be_read(self):
        """'Could not read' is not 'nothing there'."""
        for q, m in (('whoop', A), ('whoop', C), ('five', B)):
            self.put(f'2026-01-01-{m[:4]}-diff-all.txt', diff(m), q)
        for d in ('whoop', '.'):
            d = self.tmp / 'backups/quads' / d
            d.chmod(0)
            try:
                code, out = self.run_('list')
                other = self.run_('compare', self.paste(diff()))[1]
            finally:
                d.chmod(0o700)
            self.assertEqual(code, 1, out)
            self.assertNotIn('NO SAVED', out)
            self.assertRegex(out, 'CANNOT USE backups/quads.*cannot be read')
            self.assertIn('cannot be read', other)

    def test_date_in_the_future(self):
        for q, m in (('whoop', A), ('whoop', C), ('five', B)):
            self.put(f'2026-01-01-{m[:4]}-diff-all.txt', diff(m), q)
        self.put('2999-01-01-x-diff-all.txt', diff(A))
        code, out = self.run_('list')
        self.assertEqual(code, 1)
        self.assertIn('in the future', out)

    def test_never_silently_clean(self):
        code, out = self.run_('list')
        self.assertEqual((code, out.count('NO SAVED')), (1, 3), out)
        for m, q in ((A, 'whoop'), (C, 'whoop'), (B, 'five')):
            self.put(f'2026-01-01-{m[:4]}-diff-all.txt', diff(m), q)
        self.assertEqual(self.run_('list')[0], 0)
        for name, data, q, text in (('2026-01-03-x-diff-all.txt', b'half a file', 'whoop', 'CANNOT USE'), ('2026-01-03-x-diff-all.txt', diff(A)[:-12], 'whoop', 'the last line is not'),
                                    ('2026-01-03-x-diff-all.txt', diff(NEW), 'whoop', 'UNKNOWN controller ' + NEW), ('2026-01-03-x-diff-all.txt', diff(A), 'five', 'in the folder of "five"')):
            p = self.put(name, data, q)
            code, out = self.run_('list')
            self.assertEqual(code, 1, out)
            self.assertIn(text, out)
            p.unlink()
        self.put('vendor.txt', diff(A))
        code, out = self.run_('list')
        self.assertIn('left out, the name does not start with a date', out)

    def test_empty_fleet_and_quad_without_controller(self):
        self.fleet({})
        code, out = self.run_('list')
        self.assertEqual(code, 1)
        self.assertIn('no quads', out)
        self.fleet({'new': {'name': 'not built yet'}})
        code, out = self.run_('list')
        self.assertEqual(code, 1)
        self.assertIn('NO CONTROLLER', out)


if __name__ == '__main__':
    unittest.main()
