#!/usr/bin/env python3
"""Save, read, check and compare Betaflight `diff all` output. Works on files only, never talks to a quad.
  quad.py list                            newest saved `diff all` of every flight controller in fleet.json
  quad.py check FILE                      which quad, which firmware, is something cut off
  quad.py compare OLD NEW                 setting by setting, inside the right profile; ignores order, blanks, comments
  quad.py compare NEW                     the same, against the newest earlier file of the same controller
  quad.py save FILE --why "after x" [--quad ID]
                                          store exactly these bytes as backups/quads/ID/DATE-after-x-diff-all.txt. The controller (mcu_id) decides the quad.
                                          Never overwrites: the second file of a day is DATE-2-..., the third DATE-3-...
FILE, or NEW, can be - for standard input. Options: --fleet FILE_OR_FOLDER (see fleet.py).
A file can hold several outputs (version, status, a pasted block, diff all): check and compare read the last `diff all` in it, save takes only a clean one.
Exit code: 0 ok (differences alone are ok too), 1 something to read (lines with !; two different controllers or firmware versions in
compare are only mentioned) or nothing saved, 2 wrong use, file not readable or no fleet file."""
import argparse, collections, datetime, os, re, subprocess, sys
from pathlib import Path
sys.dont_write_bytecode = True      # the plugin folder is read only
import fleet

SELECT = {'profile', 'rateprofile', 'battery_profile'}
BOARD = ('board_name', 'manufacturer_id', 'signature')
# how many words name the thing, the rest is its value (formats printed by cli.c)
WORDS = {**dict.fromkeys('aux adjrange rxfail rxrange led color servo mmix smix serial vtx timer'.split(), 2),
         **dict.fromkeys('resource mode_color vtxtable dma waypoint'.split(), 3), 'map': 1, 'mixer': 1}
# whole lines, as cli.c prints them in 4.3.2 to 2026.12.2 (`serial` until 2026.6.2, `waypoint` from 2026.6.2). Not seen: a name or number that lost its end, a shorter list in `vtxtable`
PIN = r'[A-Z]\d\d+'
WHOLE = {'aux': r'aux( \d+){7}', 'adjrange': r'adjrange( \d+){7}( -?\d+){2}', 'serial': r'serial \S+( \d+){5}', 'vtx': r'vtx( \d+){7}', 'rxrange': r'rxrange( \d+){3}',
         'rxfail': r'rxfail \d+ ([ah]|s \d+)', 'set': r'set \w+ = \S.*', 'resource': rf'resource \S+ \d+ ({PIN}|NONE)', 'timer': rf'timer {PIN} (AF\d+|NONE)',
         'dma': rf'dma (pin {PIN}|\S+ \d+) (\d+|NONE)', **{c: rf'{c} -?\w+' for c in ('feature', 'beeper', 'beacon')}, 'map': r'map \w{8}', 'mixer': r'mixer \w+',
         'mmix': r'mmix (reset|\d+( -?\d+\.\d{3}){4})', 'smix': r'smix (reset|reverse \d+ \d+ r|\d+( -?\d+){7})', 'servo': r'servo \d+( -?\d+){5}',
         'led': r'led \d+ \d+,\d+:\w*:\w+:\d+', 'color': r'color \d+ \d+,\d+,\d+', 'mode_color': r'mode_color( \d+){3}',
         'vtxtable': r'vtxtable ((bands|channels|powerlevels) \d+|band \d+ .*(FACTORY|CUSTOM)( \d+)+|powervalues( -?\d+)*|powerlabels( +\S{1,3})*)',
         'waypoint': r'waypoint (clear|insert( \S+){8}(( \S+){2})?)', 'simplified_tuning': r'simplified_tuning (apply|disable)', **{c: rf'{c} \d+' for c in SELECT}}
# what a `diff all` prints of these commands. Anything else is a damaged line, and `defaults` without `nosave` is a dangerous one
# cli.c takes a number up to its first wrong character and says nothing, and it drops every character outside plain ASCII. Only names may hold blanks and other letters
CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028\u2029\ufeff\ufffd]')
FREE = re.compile(r'\w*(name|commands)\Z')
ONCE = set('aux adjrange rxfail rxrange led color servo mmix smix serial vtx resource timer dma mode_color map mixer vtxtable'.split())      # one line for each
FIXED = {'batch': 'batch start', 'defaults': 'defaults nosave', 'save': 'save'}
KNOWN = set(WORDS) | SELECT | {'set', 'feature', 'beacon', 'beeper', 'simplified_tuning', 'board_name', 'manufacturer_id', 'mcu_id', 'signature', 'batch', 'defaults', 'save'}
COMMAND = re.compile(rf'(({"|".join(sorted(KNOWN))})\s+\S|save\s*$)')
NO_MASTER = 'no `# master` heading'
FLEET = None        # the user's fleet, set in main()
STDIN = 'the pasted text'
FUTURE = 'its date is in the future, so newer files do not count as newer. Was the clock of the computer wrong?'


def raw(p):
    try:
        return sys.stdin.buffer.read() if str(p) == '-' else Path(p).read_bytes()
    except OSError as e:
        fleet.stop(f'cannot read {p}: {e.strerror}')


def lines(data):
    return re.sub(r'\r+(\n|\Z)', r'\1', fleet.decode(data)).split('\n')       # a CR elsewhere is damage, see CONTROL


def bare(l):
    """The line without the prompt or comment sign in front."""
    return re.sub(r'^[#\s]+', '', l)


def parse(p, data=None):
    """The last `diff all` in the file, or the last output if there is none."""
    L = lines(raw(p) if data is None else data)
    cut = [n for n, l in enumerate(L) if re.match(r'#\s*version\s*$', l.strip())] or [0]
    parts = [L[a:b] for a, b in zip(cut, cut[1:] + [len(L)])]
    full = [k for k, x in enumerate(parts) if any(re.match(r'defaults\b', l.strip()) for l in x)]
    k = full[-1] if full else len(parts) - 1
    i = read(parts[k])
    front = L[:cut[0]] + [l for x in parts[:k] for l in x]
    i.update(path=None if str(p) == '-' else Path(p), diffs=len(full))
    i['later'] = any(COMMAND.match(bare(l)) for x in parts[k + 1:] for l in x)
    i['before'] = bool(full) and any(COMMAND.match(bare(l)) for l in front)
    i['front'] = [l.strip() for l in front if l.strip() and not l.lstrip().startswith('#') and not l.startswith('Entering CLI Mode')]
    i['behind'] = [l.strip() for x in parts[k + 1:] for l in x if l.strip()]
    i['errors'] = [l.strip() for l in L if '###' in l]           # from the whole file: a refused `save` stands before the diff
    return i


def damaged(text, l):
    """Characters that no CLI line has, or a `set` line with something glued to its value."""
    k, eq, v = l[4:].partition(' = ') if l.startswith('set ') else ('', '', '')
    if CONTROL.search(text) or re.search(r'.(set \w+ ?= |vtxtable (bands|band|channels|power\w+) )', l):
        return True
    if FREE.match(k):
        return False
    return not text.isascii() or bool(re.search(r'[\s#]', v))


def read(L):
    sec = note = ''
    s = {}
    i = {'errors': [], 'stored': {}, 'seen': set(), 'batch': 0, 'defaults': 0, 'mcus': 0, 'last': '', 'wipe': '', 'odd': [], 'twice': [], 'after': 0, 'master': False, 'saved': False}
    for text in L:
        l = re.sub(r'\s+', ' ', text).strip()
        if l.startswith('#'):
            b = l.lstrip('# ').strip()
            note = b or note
            i['master'] |= b == 'master'
            m = re.match(r'Betaflight / (\S+).*? (\d[\w.\-]+) (\w{3} +\d+ \d{4}).*?\((\w+)\)', b)
            other = re.match(r'(\w+) ?/ ?\S+.* \w{3} +\d+ \d{4} ', b)
            if m:
                i['fw'], i['version'] = f'{m[2]} ({m[4]}, {m[1]})', m[2]
            elif other and other[1] != 'Betaflight':
                i['other'] = other[1]
            if b.startswith('name:'):
                i['name'] = b[5:].strip()
            continue
        if not l:
            continue
        w = l.split(' ')
        c = w[0]
        i['last'] = l
        if '###' in l:
            continue
        i['after'] += i['saved']
        if damaged(text, l):
            i['odd'].append(l)
        if c in SELECT and re.fullmatch(WHOLE[c], l):
            sec = l
            if note.startswith(f'restore original {c}'):       # not the header of that profile
                i['stored'][c] = w[1]
                note = ''
                i['seen'].add('restore ' + c)
            else:
                i['seen'].add(l)
            continue
        if c in FIXED:
            if c == 'defaults' and l != FIXED[c]:
                i['wipe'] = l
            elif l != FIXED[c]:
                i['odd'].append(l)
            i['batch'] += l == 'batch start'
            i['defaults'] += c == 'defaults'
            if c == 'defaults':
                sec = ''
            if l == 'save':
                i['saved'] = True
            continue
        if c == 'mcu_id' or c in BOARD:
            i[c] = ' '.join(w[1:]).lower() if c == 'mcu_id' else ' '.join(w[1:])
            i['mcus'] += c == 'mcu_id'
            continue
        if c not in KNOWN or c in WHOLE and not re.fullmatch(WHOLE[c], l):
            i['odd'].append(l)
        if c == 'set' and '=' in l:
            k, v = (x.strip() for x in l[4:].split('=', 1))
            k = k.lower()
        elif c in ('feature', 'beacon', 'beeper') and len(w) == 2:
            k, v = f'{c} {w[1].lstrip("-")}', 'off' if w[1].startswith('-') else 'on'
            if s.get(('', k), v) != v:
                i['twice'].append(k)
        else:
            n = 4 if l.startswith('smix reverse') else 2 if c == 'vtxtable' and w[1:2] != ['band'] else WORDS.get(c, 2)
            k, v = ' '.join(w[:n]), ' '.join(w[n:])
            if s.get(('', k), v) != v:            # two different lines about one thing: keep both, hide nothing
                if c in ONCE and k != l:
                    i['twice'].append(k)
                k, v = l, 'present'
        q = (sec if c in ('set', 'simplified_tuning') else '', k)
        if c == 'set' and q in s:
            i['twice'].append(k)
        s[q] = v
    i['settings'] = s
    return i


def version(i):
    return tuple(map(int, re.findall(r'\d+', i.get('version', '0'))[:2]))


def needed(i):
    """The headings a complete `diff all` prints even when nothing was changed. Counts from common_pre.h of 4.3.2, 4.4.3, 4.5.2, 2025.12.5, 2026.6.2, 2026.12.2."""
    v = version(i)
    pid, rate = 4, 4
    if (0,) < v < (4, 4):       # 4.3: 3 and 6, on small chips 2 and 3
        pid, rate = (3, 6) if i['seen'] & {'profile 2', 'rateprofile 3', 'rateprofile 4', 'rateprofile 5'} else (2, 3)
    need = [f'{p} {n}' for p, m in (('profile', pid), ('rateprofile', rate)) for n in range(m)] + ['restore profile', 'restore rateprofile']
    if v >= (2026, 6):
        need += [f'battery_profile {n}' for n in range(3)] + ['restore battery_profile']
    return need


def problems(i):
    """What makes this no complete `diff all`."""
    r = []
    if not i['defaults']:
        r.append('not a `diff all` (no `defaults nosave`): a dump, a status or a part. NOT a restore file')
    if i['wipe']:           # cli.c cliDefaults(): it saves and restarts at once, unless it reads `nosave`
        r.append(f'DANGEROUS LINE {i["wipe"][:50]!r}, it must be `defaults nosave`. Without `nosave` the quad erases all settings, saves that and restarts before it reads the rest. NEVER load this file')
    if 'fw' not in i:
        r.append(f'this is from {i["other"]}, not from Betaflight' if 'other' in i else 'no firmware line: the start is missing')
    if not i.get('mcu_id'):
        r.append('no mcu_id: the start is missing, or a file prepared for another board')
    if i['last'] != 'save':
        r.append(f'the last line is not `save` but {i["last"][:40]!r}: cut off, or something was pasted after it')
    elif i['after']:
        r.append(f'{i["after"]} lines stand after the first `save`: save them as a separate file')
    if i['defaults'] and not i['batch']:
        r.append('no `batch start`: without it one bad line does not stop the `save`')
    if i.get('mcu_id') and not fleet.MCU.match(i['mcu_id']):
        r.append('the mcu_id is damaged')
    if i['defaults'] and not i['master'] and any(' ' not in k[1] for k in i['settings']):
        r.append(NO_MASTER + ': the main settings are missing in the middle (or none was ever changed: only on a freshly flashed quad)')
    if i['twice']:
        r.append(f'twice in one section, with different values: {", ".join(i["twice"][:4])}: two outputs mixed up?')
    if i['before']:
        r.append('commands or another output stand before the `diff all`. If they are from the same CLI session, this diff does not prove that anything was SAVED: '
                 'save it as a separate file, or ask for a new one after the restart')
    if i['mcus'] > 1 or i['batch'] > 1 or i['defaults'] > 1:
        r.append('two outputs run into each other: save them as separate files')
    if i['later']:
        r.append('another output follows the `diff all` and is not read here: save it as a separate file')
    if i['diffs'] > 1:
        r.append(f'{i["diffs"]} `diff all` in one file, only the last is read: save them as separate files')
    gone = [x for x in needed(i) if x not in i['seen']]
    if gone and i['defaults']:
        r.append('a part is missing in the middle: ' + ', '.join(gone))
    if i['odd']:
        r.append(f'{len(i["odd"])} lines that are no complete, known settings, e.g. {i["odd"][0][:50]!r}')
    return r + [f'the CLI reported: {e}' + (' -> NOTHING WAS SAVED in that session' if 'save' in e.lower() else '') for e in i['errors']]


def board(i):
    """What fleet.json says against this controller."""
    m = i.get('mcu_id', '')
    if not fleet.MCU.match(m):
        return []                       # problems() has said so
    c = FLEET.controller(m)
    if not c:
        return [f'controller {m} is not in {FLEET.file.name}. Compare the whole number with the ones there, not only the end; if it is new, add it to "controllers" of its quad']
    r = [f'RETIRED CONTROLLER ({c[1]}). NEVER restore this file'] if c[2] else []
    if folder_of(i) not in (None, c[0]):
        r.append(f'the file is in the folder of "{folder_of(i)}", but its controller belongs to "{c[0]}"')
    return r


_born = {}


def born(p):
    """When a file was first committed, if the folder is in git. Not its date on this disk: a fresh clone gives all files the same one. Unknown = newest."""
    p = p.resolve()
    top = next((x for x in p.parents if (x / '.git').exists()), None)
    if top is None:
        return float('inf')
    if top not in _born:
        found, t = _born.setdefault(top, {}), 0
        try:
            out = subprocess.run(['git', '-C', str(top), '-c', 'core.quotepath=off', 'log', '--reverse', '-M100%', '--diff-filter=AR', '--format=@%ct', '--name-status'],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode('utf-8', 'replace')
        except OSError:
            out = ''
        for l in out.splitlines():
            if re.match(r'@\d+$', l):
                t = int(l[1:])
            elif l:
                f = l.split('\t')
                found.setdefault(f[-1], found.get(f[1], t) if f[0][0] == 'R' else t)      # a renamed file keeps its age
    return _born[top].get(p.relative_to(top).as_posix(), float('inf'))


def dated(name):
    """(date, number on that day) from a file name, or None. No number means the first."""
    m = re.match(r'(\d{4}-\d\d-\d\d)(?:-(\d{1,2})(?=-))?', name)
    return (m[1], int(m[2] or 1)) if m else None


def folder_of(i):
    """The name of the backup folder this file is in, or None if it is somewhere else. Folders may be links."""
    if i['path']:
        p = i['path'].resolve().parent
        return next((d.name for d in (FLEET.backups / 'quads').glob('*') if d.resolve() == p), None)


def order(i):
    d = dated(i['path'].name) if i['path'] else None
    if not folder_of(i):
        return (d[0] if d else '9999', float('inf'))        # a fresh paste is newer than what is saved
    return d or ('9999', 1)


def newest(files):
    """The last of these; several if nothing tells which one came last. Git is asked only then."""
    top = [i for i in files if order(i) == max(map(order, files))]
    if len(top) > 1:
        t = {id(i): born(i['path']) for i in top}
        top = [i for i in top if t[id(i)] == max(t.values())]
    return top


def saved():
    """All dated files with a `diff all` of a real board; the ones that look like it but cannot be used, and folders that cannot be read; and the ones without a date."""
    ok, odd, undated = [], [], []

    def inside(folder):         # not glob: it hides a folder that it may not read
        try:
            return [folder / n for n in sorted(os.listdir(folder))]
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as e:
            odd.append({'path': folder, 'unread': f'cannot be read: {e.strerror}', 'folder': True})
            return []

    for p in [f for d in inside(FLEET.backups / 'quads') for f in inside(d)]:
        if p.suffix.lower() != '.txt' or p.name.startswith('.') or 'restore-onto' in p.name:
            continue
        try:
            data = p.read_bytes()
        except OSError as e:
            odd.append({'path': p, 'unread': f'cannot be read: {e.strerror}'})
            continue
        i = parse(p, data)
        if not dated(p.name):
            if i['defaults']:
                undated.append(i)
        elif i['defaults'] and i.get('mcu_id'):
            ok.append(i)
        elif 'diff-all' in p.name or i['defaults'] or 'dump' not in p.name and any(re.match(r'#?\s*(diff all|save configuration)\s*$', l.strip()) for l in lines(data)):
            odd.append(i)
    return ok, odd, undated


def closed(odd, quad):
    """Is a folder that can hold backups of this quad unreadable? Then nobody knows what is in it."""
    return any('folder' in i and i['path'] in (FLEET.backups / 'quads', FLEET.quad_dir(quad)) for i in odd)


def future(i):
    d = dated(i['path'].name)
    return bool(d) and d[0] > datetime.date.today().isoformat()


def fault(i):
    return i.get('unread') or problems(i)[0]


def where(p):
    if p is None:
        return STDIN
    p, root = p.resolve(), FLEET.root.resolve()
    return p.relative_to(root) if root in p.parents else p


def show(i):
    m = i.get('mcu_id', '')
    c = FLEET.controller(m)
    who = f'quad "{c[0]}", {"RETIRED " if c[2] else ""}controller {m} ({c[1]})' if c else f'UNKNOWN controller {m}' if m else 'no mcu_id'
    n = collections.Counter(k[0] for k in i['settings'])
    r = f'{where(i["path"])}\n    {who}, {i.get("name") or "no craft name"}, {i.get("fw", "unknown firmware")}, {len(i["settings"])} settings'
    r += ' (' + ', '.join(f'{x} in {k or "master"}' for k, x in n.items()) + ')' if n else ''
    if 'fw' in i and version(i) not in ((2026, 6), (2026, 12)):
        r += f'\n    note: this script was tried on real output of 2026.6 and 2026.12. For {i["version"]} it was not tested on hardware'
    return r


def bang(rows):
    for x in rows:
        print('    ! ' + x)
    return bool(rows)


def do_list():
    ok, odd, undated = saved()
    bad = False
    if not FLEET.quads:
        print(f'! no quads in {FLEET.file}')
        bad = True
    groups = collections.OrderedDict((m, []) for q in FLEET.quads.values() for m in q.get('controllers', {}))
    for i in ok:
        groups.setdefault(i['mcu_id'], []).append(i)
    retired = []
    for m, files in groups.items():
        c = FLEET.controller(m)
        if c and c[2]:
            retired.append((c, m, files))
            continue
        if not files:
            print(f'quad "{c[0]}", controller {m} ({c[1]})')
            bad |= bang(['NOT KNOWN if there is a saved `diff all`: the folder cannot be read, see below' if closed(odd, c[0]) else 'NO SAVED `diff all` of this controller'])
            continue
        top = newest(files)
        for i in top:
            print(show(i))
            bad |= bang(problems(i) + board(i) + ([FUTURE] if future(i) else []))
        if len(top) > 1:
            bad |= bang(['these have the same date, and nothing tells which one came last: see the README in the folder'])
    for q, x in FLEET.quads.items():
        if not x.get('controllers'):
            print(f'quad "{q}"')
            bad |= bang([f'NO CONTROLLER in {FLEET.file.name}, so no backup can be found for it'])
    for i in odd:
        bad = True
        print(f'! CANNOT USE {where(i["path"])}: {fault(i)}')
    for i in undated:
        print(f'note: left out, the name does not start with a date: {where(i["path"])}')
    for c, m, files in retired:
        print(f'!!! RETIRED controller {m} of "{c[0]}" ({c[1]}): {len(files)} saved files, the last is {where(newest(files)[-1]["path"])}. NEVER restore them')
    print('\nNewest by the date and number in the name. The README in the folder says which file is the one to restore, for that controller and that firmware.')
    return int(bad)


def do_check(file):
    i = parse(file)
    print(show(i))
    p = problems(i)
    bad = bang(p + board(i))
    if not p:
        print('    no cut found: start, all profile headings and the final `save` are there. A line lost inside a section, or a name or number that lost its end, has a wrong character or (a name) got the next line glued to it, shows only in `compare`, and only if the older file has it.')
    return int(bad)


def before(n):
    """(the newest usable file of the same controller that is older than n, is the order in doubt?)"""
    if not fleet.MCU.match(n.get('mcu_id', '')):
        fleet.stop('The new file has no usable mcu_id, so its earlier files cannot be found. Name one: compare OLD NEW')
    ok, odd, _ = saved()
    for i in odd:
        if 'folder' in i:
            print(f'! passed over: folder {where(i["path"])}: {fault(i)}')
    late = [i for i in ok if i['mcu_id'] == n['mcu_id'] and future(i)]      # taken as the newest, or left out although it came before n
    for i in late:
        print(f'! {where(i["path"])}: {FUTURE}')
    me = n['path'].resolve() if n['path'] else None
    e = [i for i in ok if i['mcu_id'] == n['mcu_id'] and i['path'].resolve() != me and order(i) <= order(n)]
    if me and folder_of(n):
        e = [i for i in e if order(i) < order(n) or born(i['path']) <= born(n['path'])]
    skip, e = [i for i in e if problems(i)], [i for i in e if not problems(i)]
    top = newest(e) if e else []
    for i in skip:
        if not e or order(i) > order(top[0]) or order(i) == order(top[0]) and born(i['path']) >= born(top[0]['path']):
            print(f'! passed over, not usable: {where(i["path"])}: {problems(i)[0]}')
    if not e:
        fleet.stop('No earlier usable file of this controller. Name one: compare OLD NEW')
    if len(top) > 1 or order(top[0]) == order(n) and born(top[0]['path']) == born(n['path']):
        fleet.stop('Cannot tell which file came just before. Name one: compare OLD NEW\n' + '\n'.join('  ' + str(where(i['path'])) for i in top))
    c = FLEET.controller(n['mcu_id'])
    folders = {n['path'].resolve().parent if me else None, FLEET.quad_dir(c[0]).resolve() if c else None}
    for i in odd:
        if i['path'].resolve().parent in folders and order(top[0])[0] <= order(i)[0] <= order(n)[0] and i['path'].resolve() != me:
            print(f'! passed over, not usable and perhaps newer: {where(i["path"])}: {fault(i)}')
    return top[0], bool(late)


def differences(o, n):
    """[(section, name, old, new)]"""
    r = [('', k, o.get(k), n.get(k)) for k in BOARD if o.get(k, '') != n.get(k, '')]
    A, B = o['settings'], n['settings']
    return r + [(k[0], k[1], A.get(k, '(not listed)'), B.get(k, '(not listed)')) for k in sorted(A.keys() | B.keys()) if A.get(k) != B.get(k)]


def do_compare(files):
    if files[0] == '-' and len(files) == 2:
        fleet.stop('only NEW can be -')
    n = parse(files[-1])
    o, late = (parse(files[0]), False) if len(files) == 2 else before(n)
    print('old: ' + show(o))
    bad = bang(problems(o))
    old_board = bang(board(o))
    print('new: ' + show(n))
    bad |= bang(problems(n))
    warn = bang(board(n)) or old_board
    if o.get('mcu_id') != n.get('mcu_id'):
        print('  ! two different controllers. acc_calibration belongs to one board: never copy it across')
    if o.get('version') != n.get('version'):
        print('  ! different firmware: names can change, and a setting that stood at the old default is in neither file')
    d = differences(o, n)
    for sec, k, x, y in d:
        print(f'  {f"[{sec}] " if sec else ""}{k}: {x} -> {y}')
    c = len(d)
    for k in sorted(o['stored'].keys() | n['stored'].keys()):
        x, y = o['stored'].get(k), n['stored'].get(k)
        if x == y or None in (x, y):
            continue                    # older firmware has no battery profiles
        if k == 'rateprofile':
            print(f'  (stored rateprofile: {x} -> {y}. Only the one active at the last save, a switch on the radio may pick another)')
        else:
            c += 1
            print(f'  stored {k}: {x} -> {y}   THE QUAD STARTS WITH ANOTHER PROFILE')
    print((f'{c} settings differ' if c else 'No setting differs') + (', BUT A FILE IS INCOMPLETE OR UNUSABLE, see ! above' if bad else '. (not listed) = at the default of its firmware'))
    return int(bad or warn or late)


def slug(why):
    s = re.sub(r'[^a-z0-9.]+', '-', why.lower())
    s = re.sub(r'-?diff-all$', '', s.strip('-.'))[:60].strip('-.')
    if not re.search(r'[a-z0-9]', s) or re.search(r'[^\W\d_]', re.sub(r'[ -~]', '', why)):
        fleet.stop('--why needs a few words in plain Latin letters or digits: they become the file name, e.g. --why "after new rates"')
    if re.match(r'\d{1,2}(-|$)', s):        # would read as "the second file of the day"
        s = 'after-' + s
    return s.replace('restore-onto', 'restored-onto')       # that name is for prepared copies, which are never counted as backups


def do_save(file, why, quad):
    name = slug(why)
    data = raw(file)
    i = parse(file, data)
    no, notes = [], []
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        no.append('the file is UTF-16 text. The Betaflight App may not read that at a restore (not tested). Save it again as UTF-8 and give that file')
    ok, _, _ = saved()
    mine = [x for x in ok if x['mcu_id'] == i.get('mcu_id')]
    for p in problems(i):
        fresh = p.startswith(NO_MASTER) and not any(x['master'] for x in mine)
        (notes if fresh else no).append(p)
    if i['front'] and not i['before']:
        no.append(f'other text stands before the `diff all`, e.g. {i["front"][0][:50]!r}: save it as a separate file')
    if i['behind'] and not i['later']:
        no.append(f'another output follows the `diff all`, e.g. {i["behind"][0][:50]!r}: save it as a separate file')
    if folder_of(i):
        no.append('this file is already in the backup folder')
    if quad is not None:
        FLEET.quad(quad)                    # stops if there is no such quad
    c = FLEET.controller(i.get('mcu_id', ''))
    if c is None or c[2]:
        no += board(i)
    elif quad is not None and quad != c[0]:
        no.append(f'you said --quad {quad}, but controller {i["mcu_id"]} belongs to "{c[0]}" ({c[1]}). Wrong paste, or a mistake in {FLEET.file.name}?')
    if no:
        print(show(i))
        bang(no)
        print('NOT SAVED. Nothing was written. Do not repair the text: get a new `diff all` in a new CLI connection.' if problems(i) else 'NOT SAVED. Nothing was written.')
        return 1
    folder = FLEET.quad_dir(c[0])
    try:
        folder.mkdir(parents=True, exist_ok=True)
        today = datetime.date.today().isoformat()
        there = [d for d in (dated(p.name) for p in folder.iterdir() if not p.name.startswith('.') and p.suffix.lower() == '.txt') if d]
        number = max([d[1] for d in there if d[0] == today], default=0) + 1
        target = folder / f'{today}{f"-{number}" if number > 1 else ""}-{name}-diff-all.txt'
        with open(target, 'xb') as f:
            try:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            except OSError:         # disk full: leave no half file with a good name
                f.close()
                target.unlink()
                raise
        if target.read_bytes() != data:
            print(f'! {target} does not hold what was given. Do not trust it')
            return 1
    except OSError as e:
        print(f'NOT SAVED: {e}')
        return 1
    i['path'] = target
    print('saved ' + show(i))
    same = [x for x in mine if not differences(x, i) and x['stored'] == i['stored']]
    if mine and newest(mine)[-1] in same:
        print(f'    note: same settings as {where(newest(mine)[-1]["path"])}. If you changed something in between, it was NOT saved on the quad')
    if number > 99:
        notes.append('more than 99 files today: the order of the names is no longer sure')
    if any(d[0] > today for d in there):
        notes.append('there are files with a later date in this folder, so `list` will not call this one the newest. Is the clock of this computer right?')
    bad = bang(notes)
    print(f'Next: quad.py compare "{target}", then a row in {where(folder)}/README.md')
    return int(bad)


def main(argv=None):
    global FLEET
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument('--fleet')
    sub = ap.add_subparsers(dest='cmd', required=True)
    new = lambda n: sub.add_parser(n, allow_abbrev=False)
    parts = {n: new(n) for n in ('list', 'check', 'compare', 'save')}
    for p in parts.values():
        p.add_argument('--fleet', default=argparse.SUPPRESS)
    parts['check'].add_argument('file')
    parts['compare'].add_argument('files', nargs='+', metavar='FILE')
    parts['save'].add_argument('file')
    parts['save'].add_argument('--why', required=True)
    parts['save'].add_argument('--quad')
    a = ap.parse_args(argv)
    if a.cmd == 'compare' and len(a.files) > 2:
        ap.error('compare takes one or two files')
    FLEET = fleet.load(a.fleet)
    if a.cmd == 'list':
        return do_list()
    if a.cmd == 'check':
        return do_check(a.file)
    if a.cmd == 'compare':
        return do_compare(a.files)
    return do_save(a.file, a.why, a.quad)


if __name__ == '__main__':
    sys.exit(main())
