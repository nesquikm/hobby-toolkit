"""Invented quad, radio and fleet folder for smoke.sh. No real device is looked at.
  fixtures.py make FOLDER              fleet "my fleet", radio storage "my radio card", CLI outputs and OSD lines
  fixtures.py radio SCRIPT ARGS ...    runs radio.py with an invented mount table: "my radio card" of the current folder's parent is mounted, nothing else"""
import datetime, json, os, re, subprocess, sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent


def radio(script, *args):
    sys.path.insert(0, str(Path(script).parent))
    import radio as r
    r.mounts = lambda: [('/dev/disk0s1', '/', 'apfs'), ('/dev/disk99s1', str(Path.cwd().parent / 'my radio card'), 'msdos')]
    return r.main(list(args))


def make(folder):
    sys.path.insert(0, str(HERE))
    import test_quad, test_radio
    t, today = Path(folder), datetime.date.today().isoformat()
    root = t / 'my fleet'
    quads = root / 'backups/quads/whoop'
    quads.mkdir(parents=True)
    pilot = {'version': 1, 'backups': 'backups',
             'quads': {'whoop': {'name': '75 mm whoop', 'controllers': {test_quad.A: 'in the quad'}, 'retired': {test_quad.OLD: 'burnt'}, 'build_options': ['USE_OSD_HD', 'USE_SERIALRX_CRSF']}},
             'radios': {'main': {'name': 'Radio', 'volume': None, 'flight_counters': ['GV5']}},
             'firmware': [{'id': 'whoop-betaflight', 'device': 'whoop', 'name': 'Betaflight', 'track': 'github:betaflight/betaflight', 'installed': '2026.6.2', 'read': '2026-09-01 CLI version', 'hold': None},
                          {'id': 'goggles', 'device': None, 'name': 'Goggles', 'track': 'url:https://example.com/downloads', 'installed': None, 'read': None, 'hold': None}]}
    (root / 'fleet.json').write_text(json.dumps(pilot, indent=2))

    def diff(**kw):       # test_quad's complete output, for a board that anybody can buy, so that preview-osd can build it
        s = test_quad.diff(**kw).decode().replace('TESTBOARD', 'SPEEDYBEEF405V4').replace('manufacturer_id TEST', 'manufacturer_id SPBE').replace('STM32G47X (SG47)', 'STM32F405 (S405)')
        return s.replace('abcdef123', 'f2dcc029b').encode()

    old, new = diff(), diff(rate=['set pitch_srate = 66'])
    (quads / '2026-12-01-after-build-diff-all.txt').write_bytes(old)
    (t / 'old.txt').write_bytes(old)
    (t / 'new diff.txt').write_bytes(new)
    (t / 'cut.txt').write_bytes(new[:-300])
    (t / 'stranger.txt').write_bytes(diff(mcu='feedfacefeedfacefeedface'))
    (t / 'burnt.txt').write_bytes(diff(mcu=test_quad.OLD))
    (t / 'cli.txt').write_bytes(b'# version\r\n' + new.split(b'\r\n')[1] + b'\r\n\r\n# status\r\nBUILD KEY: 0123456789abcdef0123456789abcdef (2026.12.2)\r\n\r\n' + new)
    (root / 'my-diff-all.txt').write_bytes(new)
    (root / 'lines.txt').write_text('batch start\nset osd_vbat_pos = 14883\nsave\n')
    (t / 'refused.txt').write_text('batch start\nset osd_vbat_pos = 14883\nset osd_no_such_thing = 1\nsave\n')
    card = test_radio.make_card(t / 'my radio card')
    (t / 'my files/IMAGES').mkdir(parents=True)
    (t / 'my files/IMAGES/plane.png').write_bytes((card / 'IMAGES/plane.png').read_bytes())
    # a first backup whose models the user has confirmed
    script = HERE.parents[1] / 'plugins/fpv-toolkit/scripts/radio.py'
    r = subprocess.run([sys.executable, __file__, 'radio', str(script), 'take', 'first'], cwd=root, stdout=subprocess.PIPE, universal_newlines=True)
    f = root / f'backups/radios/main/{today}-storage/models-to-confirm.txt'
    f.write_text(re.sub(r'(?m)^(?=model\d+\.yml)', f'CONFIRMED {today}: ', f.read_text()))
    return 0 if r.returncode == 1 and 'BACKUP COMPLETE' in r.stdout else print(r.stdout) or 1


if __name__ == '__main__':
    if len(sys.argv) < 3 or sys.argv[1] not in ('make', 'radio'):
        print(__doc__)
        sys.exit(2)
    sys.exit(make(sys.argv[2]) if sys.argv[1] == 'make' else radio(*sys.argv[2:]))
