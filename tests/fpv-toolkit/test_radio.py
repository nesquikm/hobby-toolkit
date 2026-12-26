"""Tests of radio.py with invented radios in temporary folders. No network, no hardware, no mounted volume is looked at.
  python3 tests/fpv-toolkit/test_radio.py"""
import contextlib, datetime, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path.insert(0, str(SCRIPTS))
import radio      # noqa: E402

TODAY = f'{datetime.date.today()}'


def model(name, flights=3, button=0, weight=100, semver='2.12.0', extra='', gv1=0):
    lines = ([f'semver: {semver}'] if semver else []) + ['header: ', f'   name: "{name}"', '   bitmap: ""', 'mixData: ']
    for ch, src in enumerate(('I0', 'I1', 'I2', 'I3')):
        lines += [' -', f'   destCh: {ch}', f'   srcRaw: {src}', f'   weight: {weight if ch == 0 else 100}', '   swtch: "NONE"', f'   name: "m{ch}"']
    lines += ['expoData: '] + [f' -\n   srcRaw: S{i}\n   chn: {i}\n   weight: 100' for i in range(4)]
    lines += ['flightModeData: ', '   0:', '      name: "FM0"', '      gvars: ', '         0:', f'            val: {gv1}', '         4:', f'            val: {flights}']
    lines += ['thrTraceSrc: Thr', 'customSwitches: ', '   SW1:', '      type: TOGGLE', f'      state: {button}', 'view: 0'] + ([extra] if extra else [])
    return ('\n'.join(lines) + '\n').replace('\n', '\r\n').encode()


def crc(data):
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return c


def settings(board='boardx', mid=1024, timer=10, volume=5, semver='2.12.0'):
    body = f'semver: {semver}\r\nboard: {board}\r\ncalib: \r\n   LH:\r\n      mid: {mid}\r\n      spanNeg: 900\r\nglobalTimer: {timer}\r\nspeakerVolume: {volume}\r\n'.encode()
    return b'checksum: %d\r\n' % crc(body) + body


def make_card(folder, models=None, **kw):
    for d in ('MODELS', 'RADIO', 'SOUNDS/en', 'IMAGES'):
        (folder / d).mkdir(parents=True)
    for n, m in (models or {'model1.yml': model('Alpha'), 'model2.yml': model('Beta')}).items():
        (folder / 'MODELS' / n).write_bytes(m)
    (folder / 'MODELS/labels.yml').write_bytes(b'Labels:\r\n  "Favorites":\r\nModels:\r\n' + b''.join(b'  %s:\r\n    hash: "aa"\r\n    lastopen: 1\r\n' % n.encode() for n in (models or {'model1.yml': 0, 'model2.yml': 0})))
    (folder / 'RADIO/radio.yml').write_bytes(settings(**kw))
    (folder / 'edgetx.sdcard.version').write_bytes(b'2.12\n')
    (folder / 'SOUNDS/en/hello.wav').write_bytes(b'RIFF' + bytes(40))
    (folder / 'IMAGES/plane.png').write_bytes(b'picture')
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix='radio test ')      # with a space on purpose
        self.addCleanup(t.cleanup)
        self.t = Path(t.name).resolve()
        self.card = make_card(self.t / 'card')
        self.root = self.t / 'my fleet'
        self.root.mkdir()
        self.fleet(main={'name': 'Radio One', 'flight_counters': ['GV5']})

    def fleet(self, **radios):
        (self.root / 'fleet.json').write_text(json.dumps({'version': 1, 'radios': radios}))

    def run_(self, *args, card=True, code=None, table=None):
        """(exit code, all output) of one command, in this process. The real mount table is never read."""
        args = [args[0], '--fleet', str(self.root), *(['--card', str(self.card)] if card and args[0] != 'models' else []), *map(str, args[1:])]
        o = io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o), mock.patch.object(radio, 'mounts', lambda: table or []):
            try:
                c = radio.main(args)
            except SystemExit as e:
                c = e.code
                if isinstance(c, str):
                    o.write(c)
                    c = 1
        if code is not None:
            self.assertEqual(c, code, o.getvalue())
        return c, o.getvalue()

    @property
    def dir(self):
        return self.root / 'backups/radios/main'

    def saved(self):
        return sorted(os.listdir(self.dir)) if self.dir.is_dir() else []

    def good(self):
        """A first backup whose models the user has confirmed."""
        self.run_('take', 'first', code=1)
        b = self.dir / f'{TODAY}-storage'
        f = b / radio.CONFIRM
        head, *rest = f.read_text().splitlines()
        f.write_text('\n'.join([head] + [f'CONFIRMED {TODAY}: ' + l for l in rest]) + '\n')
        return b

    def write(self, name, data):
        (self.card / name).parent.mkdir(parents=True, exist_ok=True)
        (self.card / name).write_bytes(data)


class First(Base):
    def test_status_without_backup(self):
        _, o = self.run_('status', code=1)
        self.assertIn('NOTHING COULD BE COMPARED', o)
        self.assertEqual(self.saved(), [])

    def test_check_without_backup(self):
        self.assertIn('NOTHING COULD BE COMPARED', self.run_('check', code=1)[1])

    def test_take(self):
        before = {k: p.read_bytes() for k, p in radio.files(self.card).items()}
        _, o = self.run_('take', 'first', code=1)
        self.assertIn('NOTHING COULD BE COMPARED', o)
        self.assertIn('BACKUP COMPLETE', o)
        b = self.dir / f'{TODAY}-storage'
        self.assertEqual(radio.flagged(b), {'model1.yml', 'model2.yml'})
        self.assertIn('nothing could be compared', (b / 'README.md').read_text())
        self.assertEqual((b / 'RADIO/radio.yml').read_bytes(), (self.card / 'RADIO/radio.yml').read_bytes())
        self.assertIn('IMAGES/plane.png', (b / 'inventory.txt').read_text())
        self.assertEqual(before, {k: p.read_bytes() for k, p in radio.files(self.card).items()})      # the card was only read

    def test_damage_is_seen_without_an_earlier_copy(self):
        self.write('MODELS/model1.yml', model('Alpha').replace(b'srcRaw: I1', b'srcRaw: NONE'))
        self.write('RADIO/radio.yml', settings().replace(b'900', b'901'))
        _, o = self.run_('take', 'first', code=1)
        self.assertIn('has no source', o)
        self.assertIn('checksum is wrong', o)

    def test_model_named_by_labels_or_fleet_is_missing(self):
        (self.card / 'MODELS/model2.yml').unlink()
        self.assertIn('labels.yml names it', self.run_('status')[1])
        (self.card / 'MODELS/labels.yml').unlink()
        self.assertNotIn('model2.yml', self.run_('status')[1])
        self.fleet(main={'name': 'R', 'models': {'model2.yml': 'My plane'}})
        self.assertIn('fleet.json names it', self.run_('status')[1])

    def test_unconfirmed_copy_is_no_reference(self):
        self.run_('take', 'first')
        _, o = self.run_('status', code=1)
        self.assertIn('NOT compared', o)
        self.assertIn('the same as the unconfirmed copy', o)


class Later(Base):
    def setUp(self):
        super().setUp()
        self.b = self.good()

    def test_nothing_changed(self):
        self.assertIn('identical', self.run_('status', code=0)[1])
        self.run_('check', code=0)
        self.run_('take', 'again', code=0)
        self.assertEqual(self.saved(), [f'{TODAY}-2-storage', f'{TODAY}-storage'])
        self.assertFalse((self.dir / f'{TODAY}-2-storage' / radio.CONFIRM).exists())
        self.run_('models', f'{TODAY}-2-storage', code=0)

    def test_bookkeeping_is_normal(self):
        self.write('MODELS/model1.yml', model('Alpha', flights=4, button=1))
        self.write('RADIO/radio.yml', settings(timer=99))
        lab = (self.card / 'MODELS/labels.yml').read_bytes()
        self.write('MODELS/labels.yml', lab.replace(b'lastopen: 1', b'lastopen: 2'))
        self.run_('status', code=0)
        self.assertRegex(self.run_('check', code=0)[1], 'changed: MODELS/model1.yml(.|\n)*only what every flight changes')

    def test_check_says_what_to_explain(self):
        for data in (model('Alpha', flights=4, gv1=7), model('Alpha').replace(b'weight: 100', b'weight: 90', 1), model('Alpha').replace(b'\r\n', b'\n')):
            self.write('MODELS/model1.yml', data)
            _, o = self.run_('check', code=1)
            self.assertIn('changed: MODELS/model1.yml', o.split('TO EXPLAIN')[1])

    def test_flight_counter_comes_from_the_fleet_file(self):
        self.fleet(main={'name': 'R'})
        self.write('MODELS/model1.yml', model('Alpha', flights=4))
        self.assertIn('flight_counters', self.run_('status', code=1)[1])
        self.fleet(main={'name': 'R', 'flight_counters': ['GV1']})
        self.run_('status', code=1)
        self.fleet(main={'name': 'R', 'flight_counters': ['GV5', 'GV1']})
        self.write('MODELS/model1.yml', model('Alpha', flights=4, gv1=7))
        self.run_('status', code=0)

    def test_old_function_switch_state(self):
        for v in (1, 2):
            self.write('MODELS/model1.yml', model('Alpha', extra=f'functionSwitchLogicalState: {v}'))
            _, o = self.run_('status')
            if v == 1:
                self.b = self.dir / f'{TODAY}-2-storage'
                self.run_('take', 'x')
                f = self.b / radio.CONFIRM
                f.write_text(f.read_text().replace('model1.yml:', f'CONFIRMED {TODAY}: model1.yml:'))
        self.assertIn('"Alpha": ok', o)

    def test_planted_faults(self):
        good = model('Alpha')
        mix = good.index(b' -\r\n   destCh: 1')
        end = good.index(b' -\r\n   destCh: 2')
        faults = {'mix cut out': good[:mix] + good[end:], 'weight': model('Alpha', weight=90), 'cut off': good[:-30], 'zeros': good[:200] + bytes(60) + good[260:],
                  'no text': good[:200] + b'\xff\xfe' + good[202:], 'empty': b'', 'expo': good.replace(b'chn: 2', b'chn: 1')}
        for what, data in faults.items():
            with self.subTest(what):
                self.assertNotEqual(data, good)
                self.write('MODELS/model1.yml', data)
                _, o = self.run_('status', code=1)
                self.assertRegex(o, r'model1.yml "[^"]*": LOOK AT THIS')

    def test_every_block_of_a_model(self):
        good, step = model('Alpha'), 64
        for i in range(0, len(good), step):
            for data in (good[:i] + good[i + step:], good[:i] + bytes(len(good[i:i + step])) + good[i + step:], good[:i] + good[i:i + step] + good[i:]):
                p = self.t / 'model1.yml'
                p.write_bytes(data)
                self.assertTrue(radio.check_model(p, self.b / 'MODELS/model1.yml', ['GV5'])[1], (i, data[i:i + step]))

    def test_line_end_turned_into_another_control_character(self):
        p = self.card / 'MODELS/model1.yml'
        for bad in (b'\x0b', b'\x0c', b'\x1c', b'\x1e', b'\xc2\x85', b'\xe2\x80\xa8'):
            p.write_bytes(model('Alpha').replace(b'100\r\n   swtch', b'100' + bad + b'   swtch', 1))
            self.assertIn('control characters', self.run_('status', code=1)[1])
            self.assertIn('control characters', self.run_('models', p, code=1)[1])

    def test_missing_model(self):
        (self.card / 'MODELS/model2.yml').unlink()
        self.assertIn('is missing, was in', self.run_('status', code=1)[1])
        for p in (self.card / 'MODELS').glob('*'):
            p.unlink()
        self.assertIn('NO MODELS AT ALL', self.run_('take', 'x', code=1)[1])

    def test_radio_yml(self):
        self.write('RADIO/radio.yml', settings(volume=6))
        self.assertIn('changed: RADIO/radio.yml', self.run_('status', code=1)[1])
        self.write('RADIO/radio.yml', settings().split(b'\n', 1)[1])
        self.assertIn('no checksum line', self.run_('status', code=1)[1])

    def test_interrupted_save(self):
        self.write('RADIO/radio_error.yml', b'x: 1\r\n')
        self.assertIn('found its settings damaged', self.run_('status', code=1)[1])

    def test_file_list(self):
        self.write('SOUNDS/en/new.wav', b'1')
        self.write('SCRIPTS/a.luac', b'1')
        self.run_('status', code=0)
        (self.card / 'IMAGES/plane.png').unlink()
        self.write('SOUNDS/en/hello.wav', b'short')
        _, o = self.run_('status', code=1)
        self.assertIn('gone from the card: IMAGES/plane.png', o)
        self.assertIn('another size than before: SOUNDS/en/hello.wav', o)

    def test_flight_log_only_grows(self):
        self.write('flights-history.csv', b'a\n')
        self.run_('take', 'x')
        self.write('flights-history.csv', b'a\nb\n')
        self.run_('status', code=0)
        self.write('flights-history.csv', b'b\n')
        self.run_('status', code=1)

    def test_macos_leftovers(self):
        self.write('MODELS/._model1.yml', b'junk')
        _, o = self.run_('status', code=0)
        self.assertIn('MODELS/._model1.yml', o)

    def test_confirm(self):
        self.write('MODELS/model1.yml', model('Alpha', weight=90))
        self.run_('take', 'x', code=1)
        b = self.dir / f'{TODAY}-2-storage'
        f = b / radio.CONFIRM
        line = f.read_text()
        self.assertEqual(radio.flagged(b), {'model1.yml'})
        self.run_('status', code=1)                                                     # still judged by the first backup
        self.write('MODELS/model1.yml', model('Alpha'))
        self.assertIn('last good copy again', self.run_('status', code=1)[1])
        self.write('MODELS/model1.yml', model('Alpha', weight=90))
        for wrong in ('CONFIRMED: ', 'confirmed 2026-13-40: ', 'OK ', '# '):
            f.write_text(line.replace('model1.yml:', wrong + 'model1.yml:'))
            self.assertEqual(radio.flagged(b), {'model1.yml'}, wrong)
        f.write_text(line.replace('model1.yml:', f'CONFIRMED {TODAY}: model1.yml:'))
        self.run_('status', code=0)
        self.assertIn('confirmed by the user', self.run_('models', b.name, code=0)[1])

    def test_other_names_and_folders(self):
        self.write('MODELS/glider.yml', b'broken')
        self.write('MODELS/UNUSED/model7.yml', b'broken')
        _, o = self.run_('status', code=0)
        self.assertIn('not checked: MODELS/glider.yml', o)
        self.assertIn('1 .yml files in MODELS/UNUSED', o)
        self.write('RADIO/radio.yml', settings(semver='2.7.0'))
        self.assertIn('other names were not checked', self.run_('status', code=1)[1])
        self.write('MODELS/models.yml', b'- x:\r\n')
        self.assertIn('MODELS/UNUSED', self.run_('status', code=1)[1])

    def test_black_and_white_names(self):
        shutil.rmtree(self.card)
        make_card(self.card, {'model00.yml': model('Gamma'), 'model10.yml': model('Delta')}, board='boardbw')
        (self.card / 'MODELS/labels.yml').unlink()
        self.fleet(small={'name': 'Small one', 'flight_counters': ['GV5']})
        _, o = self.run_('take', 'first', code=1)
        self.assertIn('model00.yml "Gamma"', o)
        self.assertEqual(radio.flagged(self.root / f'backups/radios/small/{TODAY}-storage'), {'model00.yml', 'model10.yml'})


class Failure(Base):
    def test_unreadable_file(self):
        self.good()
        real_open = shutil.copyfile

        def broken(src, dst, **k):
            if str(src).endswith('radio.yml'):
                raise OSError(5, 'Input/output error', str(src))
            return real_open(src, dst, **k)
        with mock.patch.object(shutil, 'copyfile', broken):
            _, o = self.run_('take', 'x', code=1)
        self.assertIn('BACKUP FAILED', o)
        self.assertNotIn('COMPLETE', o)
        self.assertEqual(self.saved(), [f'.partial-{TODAY}-2-storage', f'{TODAY}-storage'])
        self.run_('take', 'x', code=0)
        self.assertIn(f'{TODAY}-3-storage', self.saved())                               # a partial copy is never reused or counted

    def test_copy_that_differs(self):
        def lossy(src, dst, **k):
            Path(dst).write_bytes(Path(src).read_bytes()[:-1])
        with mock.patch.object(shutil, 'copyfile', lossy):
            self.assertIn('differs from the card', self.run_('take', 'x', code=1)[1])
        self.assertEqual(self.saved(), [f'.partial-{TODAY}-storage'])

    def test_stat_error_is_not_a_missing_file(self):
        self.write('flights-history.csv', b'a\n')
        self.good()
        real_stat = os.stat

        def broken(p, *a, **k):
            if str(p).endswith(what) and str(self.card) in str(p):
                raise OSError(5, 'Input/output error')
            return real_stat(p, *a, **k)
        for what in ('MODELS', 'flights-history.csv'):
            for cmd in (['status'], ['take', 'x']):
                with mock.patch.object(os, 'stat', broken):
                    self.assertRegex(self.run_(*cmd, code=1)[1], 'BACKUP FAILED|could not read')
        self.assertEqual(self.saved(), [f'{TODAY}-storage'])

    @unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'needs file permissions')
    def test_card_gone_before_the_copy(self):
        real = radio.same_radio
        with mock.patch.object(radio, 'same_radio', lambda *a: (real(*a), shutil.rmtree(self.card))):
            out = self.run_('take', 'x', code=1)[1]
        self.assertIn('BACKUP FAILED', out)
        self.assertNotIn('BACKUP COMPLETE', out)

    def test_unreadable_folder(self):
        self.good()
        d = self.card / 'SOUNDS/en'
        d.chmod(0)
        self.addCleanup(d.chmod, 0o755)
        self.assertIn('could not read', self.run_('status', code=1)[1])
        self.assertIn('BACKUP FAILED', self.run_('take', 'x', code=1)[1])

    def test_other_storages(self):
        for what, make in (('OpenTX', lambda c: (c / 'opentx.sdcard.version').write_text('x')), ('binary', lambda c: ((c / 'RADIO').mkdir(), (c / 'RADIO/radio.bin').write_text('x'))),
                           ('binary', lambda c: ((c / 'MODELS').mkdir(), (c / 'MODELS/plane.bin').write_text('x'))), ('not the storage', lambda c: None),
                           ('RADIO/radio.yml is missing', lambda c: ((c / 'MODELS').mkdir(), (c / 'MODELS/model1.yml').write_text('x'))),
                           ('MODELS is missing', lambda c: ((c / 'RADIO').mkdir(), (c / 'RADIO/radio.yml').write_text('x')))):
            with self.subTest(what):
                self.card = Path(tempfile.mkdtemp(dir=self.t))
                make(self.card)
                self.assertIn(what, self.run_('take', 'x', code=1)[1])
                self.run_('find', code=1)
        self.assertEqual(self.saved(), [])


class WhichRadio(Base):
    def test_other_board(self):
        self.good()
        self.write('RADIO/radio.yml', settings(board='boardy'))
        for cmd in (['status'], ['take', 'x'], ['check']):
            self.assertIn('Is this really the radio', self.run_(*cmd, code=1)[1])
        self.assertEqual(len(self.saved()), 1)
        self.run_('take', 'x', '--same-radio', code=1)
        self.assertEqual(len(self.saved()), 2)

    def test_no_model_in_common(self):
        self.good()
        for n in ('model1.yml', 'model2.yml'):
            self.write('MODELS/' + n, model('Other ' + n[5]))
        self.assertIn('no model in common', self.run_('take', 'x', code=1)[1])
        self.assertEqual(len(self.saved()), 1)

    def test_default_names_prove_nothing(self):
        shutil.rmtree(self.card)
        make_card(self.card, {'model1.yml': model('Model 1')})
        self.good()
        self.run_('status', code=0)
        self.write('RADIO/radio.yml', settings(mid=990))
        self.assertIn('no model in common', self.run_('status', code=1)[1])

    def test_calibration_is_mentioned(self):
        self.good()
        self.write('RADIO/radio.yml', settings(mid=990))
        self.assertIn('calibration of the sticks', self.run_('status', code=1)[1])
        self.assertIn('another radio of the same type', self.run_('take', 'x', code=1)[1])      # a second radio with the same models must not get into these backups
        self.assertEqual(len(self.saved()), 1)
        self.assertIn('BACKUP COMPLETE', self.run_('take', 'x', '--same-radio', code=1)[1])
        self.run_('take', 'x', code=0)

    def test_backup_with_a_later_date(self):
        self.good().rename(self.dir / '2999-01-01-storage')
        for cmd in (['status'], ['check'], ['take', 'x']):
            self.assertIn('2999-01-01-storage is dated in the future', self.run_(*cmd, code=1)[1])

    def test_two_radios_in_the_fleet(self):
        self.good()
        self.fleet(main={'name': 'A', 'flight_counters': ['GV5']}, second={'name': 'B'})
        self.assertIn('which radio?', self.run_('status', code=2)[1])
        self.run_('status', '--radio', 'main', code=0)
        self.assertIn('the radio "main"', self.run_('take', 'x', '--radio', 'second', code=1)[1])
        self.assertFalse((self.root / 'backups/radios/second').exists())
        self.run_('status', '--radio', 'third', code=2)
        self.write('RADIO/radio.yml', settings(mid=990))                                # the same models on another radio of this type
        self.assertIn('shares models with the radio "main"', self.run_('take', 'x', '--radio', 'second', code=1)[1])
        self.run_('take', 'x', '--radio', 'second', '--same-radio', code=1)
        self.write('RADIO/radio.yml', settings())                                       # and now the first one again
        self.assertIn('calibration of the radio "main"', self.run_('take', 'x', '--radio', 'second', code=1)[1])
        self.assertEqual(len(os.listdir(self.root / 'backups/radios/second')), 1)

    def test_no_radio_in_the_fleet(self):
        self.fleet()
        self.assertIn('no radio in', self.run_('status', code=2)[1])


class Volumes(Base):
    def table(self, *folders):
        return [('/dev/disk1s1', '/', 'apfs')] + [(f'/dev/disk{9 + i}s1', str(p), 'msdos') for i, p in enumerate(folders)]

    def test_parse(self):
        mac = ('/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\nmap auto_home on /System/Volumes/Data/home (autofs, automounted, nobrowse)\n'
               '/dev/disk9s1 on /Volumes/NO NAME (1) (msdos, local, nodev, nosuid, noowners, noatime, fskit)\n/dev/disk8 on /Volumes/R on B (exfat, local)\n')
        self.assertEqual(radio.parse_mac(mac)[2:], [('/dev/disk9s1', '/Volumes/NO NAME (1)', 'msdos'), ('/dev/disk8', '/Volumes/R on B', 'exfat')])
        self.assertEqual(radio.parse_linux('/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 /media/u/NO\\040NAME vfat rw,nosuid 0 0\n')[1], ('/dev/sdb1', '/media/u/NO NAME', 'vfat'))

    def test_found_by_content_not_by_name(self):
        camera = self.t / 'EDGETX'
        (camera / 'DCIM').mkdir(parents=True)
        table = self.table(camera, self.card)
        _, o = self.run_('find', card=False, table=table, code=0)
        self.assertIn(f'{self.card}: EdgeTX 2.12.0, board boardx, 2 models', o)
        self.assertNotIn(f'{camera}: EdgeTX', o)
        self.run_('take', 'x', card=False, table=table, code=1)
        self.assertEqual(self.saved(), [f'{TODAY}-storage'])

    def test_plain_folder_is_not_a_volume(self):
        """The folder is there and looks right, but the mount table does not have it (yet)."""
        self.assertIn('No storage', self.run_('take', 'x', card=False, table=self.table(), code=1)[1])
        self.fleet(main={'name': 'R', 'volume': str(self.card)})
        self.assertIn('not mounted', self.run_('take', 'x', card=False, table=self.table(), code=1)[1])
        self.assertIn('is not mounted', self.run_('take', 'x', '--card', '/Volumes/no-such-radio', card=False, table=self.table(), code=1)[1])
        self.assertEqual(self.saved(), [])
        self.run_('take', 'x', card=False, table=self.table(self.card), code=1)
        self.assertEqual(len(self.saved()), 1)

    def test_only_fat_volumes(self):
        self.assertIn('No storage', self.run_('find', card=False, table=[('/dev/disk9s1', str(self.card), 'apfs'), ('//u@server/x', str(self.card), 'smbfs')], code=1)[1])

    def test_two_mounted(self):
        two = make_card(self.t / 'card2', board='boardy')
        table = self.table(self.card, two)
        self.run_('find', card=False, table=table, code=1)
        _, o = self.run_('take', 'x', card=False, table=table, code=1)
        self.assertIn('more than one', o)
        self.assertIn(str(two), o)
        self.assertEqual(self.saved(), [])

    def test_volume_that_cannot_be_read(self):
        real_list = os.listdir

        def denied(p='.'):
            if str(p) == str(self.card):
                raise PermissionError(1, 'Operation not permitted')
            return real_list(p)
        for cmd in (['find'], ['take', 'x']):
            with mock.patch.object(os, 'listdir', denied):
                self.assertIn('Cannot read', self.run_(*cmd, card=False, table=self.table(self.card), code=1)[1])


class OwnFiles(Base):
    def setUp(self):
        super().setUp()
        self.good()
        self.mine = self.t / 'mine'
        (self.mine / 'IMAGES').mkdir(parents=True)
        (self.mine / 'IMAGES/plane.png').write_bytes(b'picture')
        (self.mine / 'README.md').write_text('notes')

    def test_files(self):
        self.assertIn('1 same, 0 not', self.run_('check', '--files', self.mine, code=0)[1])
        (self.mine / 'IMAGES/plane.png').write_bytes(b'Picture')
        self.assertIn('DIFFERS', self.run_('check', '--files', self.mine, code=1)[1])
        (self.mine / 'IMAGES/other.png').write_bytes(b'x')
        self.assertIn('NOT ON THE CARD', self.run_('check', '--files', self.mine, '--only', 'IMAGES/other.png', code=1)[1])

    def test_wrong_use(self):
        self.run_('check', '--files', self.card, code=2)
        self.run_('check', '--files', self.card / 'IMAGES', code=2)
        self.run_('check', '--files', self.t / 'nothing', code=2)
        self.run_('check', '--files', self.mine, '--only', 'IMAGES/no.png', code=2)
        self.run_('check', '--only', 'IMAGES/plane.png', code=2)

    def test_linked_folder_is_not_passed_over(self):
        (self.t / 'elsewhere').mkdir()
        os.symlink(self.t / 'elsewhere', self.mine / 'SOUNDS')
        c, out = self.run_('check', '--files', self.mine)
        self.assertNotEqual(c, 0)
        self.assertIn('is a link to a folder', out)

    def test_check_against_an_older_backup(self):
        self.write('RADIO/radio.yml', settings(volume=6))
        self.run_('take', 'x')
        self.run_('check', code=0)
        self.assertIn('changed: RADIO/radio.yml', self.run_('check', f'{TODAY}-storage', code=1)[1])
        self.run_('check', '2020-01-01-storage', code=2)

    def test_also(self):
        self.run_('take', 'x', '--also', 'images/PLANE.png', code=0)
        self.assertTrue((self.dir / f'{TODAY}-2-storage/IMAGES/plane.png').is_file())
        self.run_('check', code=0)
        self.write('IMAGES/plane.png', b'new one')
        self.assertIn('changed: IMAGES/plane.png', self.run_('check', code=1)[1])
        self.write('readme.md', b'x')
        self.write('after-burner.txt', b'x')
        for bad in ('IMAGES/no.png', '../my fleet/fleet.json', '.', 'readme.md', 'after-burner.txt'):
            self.run_('take', 'x', '--also', bad, code=2)
        self.assertEqual(len(self.saved()), 2)


class Models(Base):
    def test_rescued_files(self):
        self.good()
        d = self.t / 'rescue'
        d.mkdir()
        (d / 'model1.yml').write_bytes(model('Alpha'))
        self.run_('models', d, code=0)
        (d / 'model1.yml').write_bytes(model('Alpha', weight=1))
        self.assertIn('LOOK AT THIS', self.run_('models', d, code=1)[1])
        (d / 'model9.yml').write_bytes(model('New'))
        self.assertIn('NOT compared', self.run_('models', d / 'model9.yml', code=1)[1])

    def test_wrong_use(self):
        self.run_('models', code=2)
        self.run_('models', 'nothing', code=2)
        self.run_('models', self.t, code=2)


class CommandLine(Base):
    def test_usage(self):
        for args in (['--help'],):
            r = subprocess.run([sys.executable, str(SCRIPTS / 'radio.py'), *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('radio.py take', r.stdout)
        for args in (['status', 'x'], ['take'], ['take', 'two', 'words'], ['take', ' '], ['status', '--unknown'], ['status', '--also', 'x'], ['take', 'x', '--files', 'y'],
                     ['check', 'a', 'b'], ['status', '--same'], ['nothing']):
            with self.subTest(args):
                self.run_(*args, code=2)
        self.assertEqual(self.saved(), [])

    def test_as_a_program_from_a_read_only_folder_with_a_space(self):
        d = self.t / 'plug in'
        d.mkdir()
        for n in ('radio.py', 'fleet.py'):
            shutil.copy(SCRIPTS / n, d)
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONDONTWRITEBYTECODE'}
        r = subprocess.run([sys.executable, str(d / 'radio.py'), 'take', 'first', '--card', str(self.card)], capture_output=True, text=True, cwd=self.root, env=env)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('BACKUP COMPLETE', r.stdout)
        self.assertEqual(sorted(os.listdir(d)), ['fleet.py', 'radio.py'])


if __name__ == '__main__':
    unittest.main()
