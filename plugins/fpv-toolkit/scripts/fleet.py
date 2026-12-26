#!/usr/bin/env python3
"""The fleet file: which quads, radios and firmware you have, and where their backups are.
  fleet.py init FOLDER        make FOLDER/fleet.json and the backup folders (never overwrites)
  fleet.py show               what the file says, in plain words
  fleet.py check              mistakes in the file
  fleet.py cli FILE           what a saved Betaflight CLI output says for the fleet file: mcu_id, version, board, build key (- = standard input). Writes nothing
Options: --fleet FILE_OR_FOLDER. Without it: $FPV_FLEET, then fleet.json in this folder or a folder above it.
Exit code: 0 ok, 1 something to read, 2 wrong use or no fleet file."""
import argparse, json, os, re, sys
from pathlib import Path

ID = re.compile(r'[a-z0-9][a-z0-9_-]*\Z')
MCU = re.compile(r'[0-9a-f]{24}\Z')
TRACK = re.compile(r'(github:[\w.-]+/[\w.-]+|url:https://\S+)\Z')
KEYS = {'version', 'backups', 'quads', 'radios', 'firmware'}
QUAD = {'name', 'controllers', 'retired', 'build_options', 'rf_mode', 'notes'}
RADIO = {'name', 'volume', 'flight_counters', 'models', 'notes'}
VERSION = re.compile(r'#?\s*Betaflight / (\S+) \((\S+)\) (\S+) (\w{3} +\d+ \d{4}) / (\S+) \((\w+)\)')
FIRMWARE = {'id', 'device', 'name', 'track', 'installed', 'read', 'hold', 'notes'}


def stop(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def decode(data):
    """Text of a saved CLI output. Some Windows programs save it as UTF-16."""
    return data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig', errors='replace')


def find(path=None):
    """The fleet file as a Path. An explicit path that is wrong is an error, not a reason to look elsewhere."""
    given = path or os.environ.get('FPV_FLEET')
    if given:
        p = Path(given).expanduser()
        p = p / 'fleet.json' if p.is_dir() else p
        return p.resolve() if p.is_file() else stop(f'no fleet file at {p}')
    here = Path.cwd()
    for folder in (here, *here.parents):
        if (folder / 'fleet.json').is_file():
            return folder / 'fleet.json'
    stop('No fleet.json in this folder or above it. Name it with --fleet, or make one: fleet.py init FOLDER')


def once(pairs):
    """JSON quietly keeps the last of two equal keys, so a quad entered twice would lose its first entry."""
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f'"{k}" is there twice')
        d[k] = v
    return d


def problems(d):
    """Mistakes in a fleet file, as text."""
    if not isinstance(d, dict):
        return ['the file must hold one { ... } object']
    r, seen, ids = [], {}, set()
    text = lambda x: isinstance(x, str) and x.strip() != ''

    def unknown(where, have, known):
        r.extend(f'{where}: unknown key "{k}"' for k in have if k not in known)

    unknown('fleet.json', d, KEYS)
    if d.get('version') != 1:
        r.append('"version" must be 1')
    if 'backups' in d and not text(d['backups']):
        r.append('"backups" must be a folder name')
    for kind, known in (('quads', QUAD), ('radios', RADIO)):
        group = d.get(kind, {})
        if not isinstance(group, dict):
            r.append(f'"{kind}" must be an object {{id: {{...}}}}')
            continue
        for i, x in group.items():
            where = f'{kind}.{i}'
            if not ID.match(i):
                r.append(f'{where}: an id is small letters, digits, - and _')
            if i in ids:
                r.append(f'{where}: this id is used twice')
            ids.add(i)
            if not isinstance(x, dict):
                r.append(f'{where}: must be an object')
                continue
            unknown(where, x, known)
            if not text(x.get('name')):
                r.append(f'{where}: has no name')
            for k in ('controllers', 'retired', 'models'):
                if k in x and k in known and not (isinstance(x[k], dict) and all(isinstance(v, str) for v in x[k].values())):
                    r.append(f'{where}.{k}: must be an object of texts')
                elif k in known and k != 'models':
                    for m in x.get(k, {}):
                        if not MCU.match(m):
                            r.append(f'{where}.{k}: "{m}" is no mcu_id (24 small hex digits, from the `mcu_id` line of a `diff all`)')
                        if m in seen:
                            r.append(f'{where}.{k}: controller {m} is also in {seen[m]}')
                        seen[m] = f'{where}.{k}'
            for k in ('build_options', 'flight_counters'):
                if k in x and not (isinstance(x[k], list) and all(text(v) for v in x[k])):
                    r.append(f'{where}.{k}: must be a list of texts')
            if isinstance(x.get('flight_counters'), list):
                r.extend(f'{where}.flight_counters: "{v}" is not GV1 to GV15' for v in x['flight_counters'] if not re.match(r'GV([1-9]|1[0-5])\Z', str(v)))
            if x.get('volume') is not None and not text(x['volume']):
                r.append(f'{where}.volume: must be a path or null')
            if x.get('rf_mode') is not None and (isinstance(x['rf_mode'], bool) or not isinstance(x['rf_mode'], int)):
                r.append(f'{where}.rf_mode: must be a whole number')
    rows, names = d.get('firmware', []), set()
    if not isinstance(rows, list):
        return r + ['"firmware" must be a list']
    for n, x in enumerate(rows):
        where = f'firmware[{n}]'
        if not isinstance(x, dict):
            r.append(f'{where}: must be an object')
            continue
        unknown(where, x, FIRMWARE)
        i = x.get('id')
        where = f'firmware "{i}"'
        if not isinstance(i, str) or not ID.match(i):
            r.append(f'{where}: an id is small letters, digits, - and _')
        elif i in names:
            r.append(f'{where}: this id is used twice')
        names.add(str(i))
        if not text(x.get('name')):
            r.append(f'{where}: has no name')
        if not isinstance(x.get('track'), str) or not TRACK.match(x['track']):
            r.append(f'{where}: "track" must be github:owner/repo or url:https://...')
        if x.get('device') is not None and not text(x['device']):
            r.append(f'{where}: "device" must be an id or null')
        elif x.get('device') is not None and x['device'] not in ids:
            r.append(f'{where}: device "{x["device"]}" is no quad or radio in this file')
        for k in ('installed', 'read', 'hold'):
            if x.get(k) is not None and not text(x[k]):
                r.append(f'{where}: "{k}" must be a text or null')
        if x.get('installed') and not x.get('read'):
            r.append(f'{where}: "installed" without "read": say when and where the version was read')
    return r


class Fleet:
    def __init__(self, file, data):
        self.file, self.root, self.data = file, file.parent, data
        self.backups = self.root / Path(data.get('backups', 'backups')).expanduser()
        self.quads, self.radios, self.firmware = data.get('quads', {}), data.get('radios', {}), data.get('firmware', [])

    def _one(self, kind, group, i):
        if i is None and len(group) == 1:
            return next(iter(group))
        if i in group:
            return i
        have = ', '.join(group) or 'none'
        stop(f'which {kind}? In {self.file}: {have}' if i is None else f'no {kind} "{i}" in {self.file}. There: {have}')

    def quad(self, i=None):
        """(id, entry). The id may be left out when there is only one."""
        i = self._one('quad', self.quads, i)
        return i, self.quads[i]

    def radio(self, i=None):
        i = self._one('radio', self.radios, i)
        return i, self.radios[i]

    def quad_dir(self, i):
        return self.backups / 'quads' / i

    def radio_dir(self, i):
        return self.backups / 'radios' / i

    def controller(self, mcu_id):
        """(quad id, note, retired) of a flight controller, or None if the file does not know it."""
        for i, q in self.quads.items():
            for key in ('controllers', 'retired'):
                if mcu_id in q.get(key, {}):
                    return i, q[key][mcu_id], key == 'retired'
        return None


def read(file):
    try:
        return json.loads(file.read_text(encoding='utf-8'), object_pairs_hook=once)
    except (OSError, ValueError) as e:
        stop(f'cannot read {file}: {e}')


def load(path=None):
    file = find(path)
    data = read(file)
    bad = problems(data)
    if bad:
        stop(f'{file} has mistakes:\n' + '\n'.join('  - ' + b for b in bad))
    return Fleet(file, data)


def cli_facts(text):
    """Facts in a Betaflight CLI output, each a list of the different values found: one value is an answer, two are a contradiction."""
    d = {'mcu_id': [], 'version': [], 'built': [], 'commit': [], 'target': [], 'board': [], 'build_key': [], 'bad': []}

    def add(key, value):
        if value not in d[key]:
            d[key].append(value)

    for line in re.split(r'\r\n|\r|\n', text):
        line = line.strip()
        m = VERSION.match(line)
        if m:
            for key, value in zip(('target', 'version', 'built', 'commit'), (m[1], m[3], f'{m[4]} {m[5]}', m[6])):
                add(key, value)
        m = re.match(r'(?:# *)?mcu_id\s+(\S+)', line)
        if m:
            add('mcu_id' if MCU.match(m[1]) else 'bad', m[1] if MCU.match(m[1]) else f'mcu_id "{m[1]}" is not 24 small hex digits: was the paste cut off?')
        m = re.match(r'(?:# board: .*)?\bboard_name:? +(\S+)', line)
        if m:
            add('board', m[1])
        m = re.match(r'BUILD KEY: *(\S+)', line, re.I)
        if m:
            good = re.match(r'[0-9a-f]{32}\Z', m[1])
            add('build_key' if good else 'bad', m[1] if good else f'build key "{m[1]}" is not 32 hex digits')
    return d


def show_cli(name, fleet):
    try:
        text = decode(sys.stdin.buffer.read() if name == '-' else Path(name).expanduser().read_bytes())
    except OSError as e:
        stop(f'cannot read {name}: {e}')
    d, wrong = cli_facts(text), False
    ask = {'mcu_id': 'it is in the output of `diff all`', 'version': 'send the output of `version`', 'board': '`version` and `diff all` have it',
           'build_key': '`status` prints it for a cloud build; a build made by hand has none'}
    for key in ('mcu_id', 'version', 'built', 'commit', 'target', 'board', 'build_key'):
        if len(d[key]) == 1:
            print(f'{key:10} {d[key][0]}')
        elif d[key]:
            wrong = True
            print(f'{key:10} {len(d[key])} DIFFERENT VALUES: {", ".join(d[key])}. Is this output of more than one board or firmware?')
        elif key in ask:
            wrong |= key in ('mcu_id', 'version')
            print(f'{key:10} NOT FOUND: {ask[key]}')
    for b in d['bad']:
        wrong = True
        print('! ' + b)
    for k in d['build_key']:
        print(f'build options of {k}: "request.options" in https://build.betaflight.com/api/builds/{k}/json')
    if fleet:
        for m in d['mcu_id']:
            known = fleet.controller(m)
            print(f'{m} is ' + (f'{"RETIRED in " if known[2] else ""}quad {known[0]}: {known[1]}' if known else f'not in {fleet.file}'))
    return 1 if wrong else 0


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--fleet', default=argparse.SUPPRESS)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False, parents=[common])
    sub = ap.add_subparsers(dest='cmd', required=True)
    add = lambda name: sub.add_parser(name, parents=[common], allow_abbrev=False)
    add('init').add_argument('folder')
    add('show')
    add('check')
    add('cli').add_argument('file')
    a = ap.parse_args(argv)
    a.fleet = getattr(a, 'fleet', None)
    if a.cmd == 'cli':
        near = any((d / 'fleet.json').is_file() for d in (Path.cwd(), *Path.cwd().parents))
        return show_cli(a.file, load(a.fleet) if a.fleet or os.environ.get('FPV_FLEET') or near else None)
    if a.cmd == 'init':
        root = Path(a.folder).expanduser()
        file = root / 'fleet.json'
        if file.exists():
            stop(f'{file} exists already, nothing was changed')
        try:
            for kind in ('quads', 'radios'):
                (root / 'backups' / kind).mkdir(parents=True, exist_ok=True)
            with open(file, 'x', encoding='utf-8') as f:
                f.write(json.dumps({'version': 1, 'backups': 'backups', 'quads': {}, 'radios': {}, 'firmware': []}, indent=2) + '\n')
        except OSError as e:
            stop(f'cannot make {file}: {e}')
        print(f'made {file.resolve()}\nBackups can hold secrets (ELRS bind data, names, home position): keep this folder private.')
        return 0
    if a.cmd == 'check':
        file = find(a.fleet)
        bad = problems(read(file))
        print(f'{file}: ' + ('ok' if not bad else f'{len(bad)} mistakes'))
        for b in bad:
            print('  - ' + b)
        return 1 if bad else 0
    f = load(a.fleet)
    print(f'{f.file}\nbackups in {f.backups}')
    if not (f.quads or f.radios or f.firmware):
        print('the file is empty: no quads, radios or firmware yet')
    for i, q in f.quads.items():
        print(f'quad {i}: {q["name"]}')
        for key, word in (('controllers', 'controller'), ('retired', 'RETIRED controller')):
            for m, note in q.get(key, {}).items():
                print(f'  {word} {m}: {note}')
        if q.get('build_options'):
            print('  build options ' + ' '.join(q['build_options']))
    for i, q in f.radios.items():
        print(f'radio {i}: {q["name"]}, storage: {q.get("volume") or "found by itself"}')
    for x in f.firmware:
        print(f'firmware {x["id"]}: {x["name"]} on {x.get("device") or "no device"}, installed {x.get("installed") or "NOT KNOWN"}' + (f' ({x["read"]})' if x.get('read') else '') + (f', HOLD: {x["hold"]}' if x.get('hold') else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
