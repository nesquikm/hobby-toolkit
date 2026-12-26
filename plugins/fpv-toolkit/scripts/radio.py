#!/usr/bin/env python3
"""Back up and check the storage (SD card or internal memory) of an EdgeTX radio. Reads the radio, never writes to it.
  radio.py find                                    which mounted volumes are the storage of an EdgeTX radio (needs no fleet file)
  radio.py status                                  what changed since the newest backup; are the models and radio.yml healthy
  radio.py take "why, a few words" [--also PATH ...]   a new dated backup, compared with the card
  radio.py check [BACKUP] [--files FOLDER [--only PATH ...]]
                                                   card against a backup (the newest if none is named), and against your own files in FOLDER,
                                                   which is laid out as on the card
  radio.py models FILE_OR_FOLDER ...               look for damage in saved models and radio.yml
PATH is as on the card, for example IMAGES/plane.png.
Options: --radio ID          which radio of fleet.json (not needed if there is only one)
         --card DIR          use this folder or drive in place of the one that is found
         --same-radio        "yes, this is the same radio", after the script has asked
         --fleet FILE_OR_FOLDER

Exit code 0: nothing but normal bookkeeping changed and nothing is gone (check: apart from that the card equals the backup). 1: something to read and explain,
or no backup was made. 2: wrong use, or no fleet file.
A file models-to-confirm.txt in a backup names models that changed, or that could not be compared. Such a copy is not used to judge later
ones until the user has confirmed it and the line starts with CONFIRMED and a date."""
import argparse, datetime, difflib, filecmp, os, re, shutil, stat, subprocess, sys, unicodedata
from pathlib import Path

sys.dont_write_bytecode = True      # the plugin folder is read only
import fleet                        # noqa: E402

STATE = ['MODELS', 'RADIO', 'flights-history.csv', 'edgetx.sdcard.version']      # flights-history.csv: written by a flight counter widget, if there is one
CONFIRM = 'models-to-confirm.txt'
OWN = {'README.md', 'inventory.txt', CONFIRM}
JUNK = re.compile(r'(\._.*|\.DS_Store|\.Spotlight-V100|\.fseventsd|\.Trashes|\.Trash-\d+|\.TemporaryItems|\.metadata_never_index|System Volume Information)\Z')
MODEL = re.compile(r'model\d+\.yml\Z', re.I)      # EdgeTX 2.8 and later load no other name; black-and-white radios use model00.yml to model59.yml
FAT = {'msdos', 'exfat', 'vfat', 'fuseblk'}       # what an SD card or a radio's internal memory is formatted with
HALF = 'without one only about half of all damage is found'


# ---------------------------------------------------------------- the volume

def kind(p):
    """'dir', 'file' or None. A read error is raised: Path.exists() can hide it, and a hidden error looks like a missing file."""
    try:
        return 'dir' if stat.S_ISDIR(os.stat(p).st_mode) else 'file'
    except (FileNotFoundError, NotADirectoryError):
        return None


def names(p):
    return sorted(os.listdir(p)) if kind(p) == 'dir' else []


def parse_mac(table):
    """[(device, mount point, file system)] from the output of `mount` on macOS."""
    return [m.groups() for m in re.finditer(r'^(.+?) on (.+) \(([\w.+-]+)(?:, [^\n]*)?\)$', table, re.M)]


def parse_linux(table):
    """The same from /proc/self/mounts, where a space in a name is written \\040."""
    plain = lambda s: re.sub(rb'\\([0-7]{3})', lambda m: bytes([int(m[1], 8)]), os.fsencode(s))
    return [(f[0], os.fsdecode(plain(f[1])), f[2]) for f in (l.split(' ') for l in table.splitlines()) if len(f) > 2]


def mounts():
    if sys.platform == 'darwin':
        r = subprocess.run(['/sbin/mount'], capture_output=True)
        if r.returncode:
            sys.exit('STOP: `mount` failed, so it is not known what is connected.')
        return parse_mac(os.fsdecode(r.stdout))
    if sys.platform.startswith('linux'):
        return parse_linux(os.fsdecode(Path('/proc/self/mounts').read_bytes()))
    fleet.stop('This system has no mount table that the script can read. Name the drive of the radio: --card E:\\ or "volume" in fleet.json (not tested on Windows).')


def classify(c):
    """(what, text): 'edgetx', 'broken' (parts are missing), 'old' (binary storage), 'opentx' or None."""
    top, radio, models = names(c), names(Path(c) / 'RADIO'), names(Path(c) / 'MODELS')
    yml = [x for x in models if x.lower().endswith('.yml')]
    old = ['RADIO/' + x for x in radio if x.lower() == 'radio.bin'] + ['MODELS/' + x for x in models if x.lower().endswith('.bin')]
    if 'radio.yml' in radio and kind(Path(c) / 'MODELS') == 'dir':
        return 'edgetx', ''
    if 'radio.yml' in radio or 'radio_new.yml' in radio or yml:
        gone = [x for x, there in (('RADIO/radio.yml', 'radio.yml' in radio), ('MODELS', kind(Path(c) / 'MODELS') == 'dir')) if not there]
        return 'broken', f'it looks like an EdgeTX storage, but {" and ".join(gone)} is missing: badly damaged?'
    if old:
        return 'old', (f'it is an old binary storage ({", ".join(old[:3])}{" ..." if len(old) > 3 else ""}), from OpenTX or an early EdgeTX. This script reads only the .yml files of '
                       'EdgeTX. Copy the whole card by hand first. EdgeTX Companion can read and convert such models')
    if 'opentx.sdcard.version' in top:
        return 'opentx', ('it is an OpenTX card without models. Black-and-white radios with OpenTX keep models in the memory of the radio, not on the card: '
                          'save them with OpenTX Companion')
    return None, 'it has no RADIO/radio.yml and no models: not the storage of an EdgeTX radio'


def storages(table):
    """Look at every mounted FAT volume: ([(device, folder, what, text)], [folders that cannot be read])."""
    found, closed = [], []
    for device, where, system in table:
        if system.lower() not in FAT:
            continue
        try:
            what, note = classify(where)
        except OSError as e:
            closed.append(f'{where}: {e.strerror or e}')
            continue
        if what:
            found.append((device, where, what, note))
    return found, closed


def unreadable(closed):
    return ''.join(f'\nCannot read {x}' for x in closed) + ('\nOn macOS the terminal may need permission: System Settings, Privacy & Security, Files and Folders, Removable Volumes.'
                                                          if closed and sys.platform == 'darwin' else '')


def card(a, r):
    """The folder of the radio's storage. While a volume is being mounted, its folder can be a plain folder on the computer's own disk: trust the mount table only."""
    given = a.card or r.get('volume')
    if given:
        c = Path(given).expanduser()
        full = os.path.normpath(os.path.abspath(c))
        if os.name != 'nt' and (not a.card or re.match(r'/(Volumes|media|run/media)/', full)) and full not in [os.path.normpath(m[1]) for m in mounts()]:
            sys.exit(f'{c} is not mounted. Switch the radio on, connect the USB cable, choose "USB Storage" on the radio, wait 10 s.')
    else:
        found, closed = storages(mounts())
        good = [x for x in found if x[2] == 'edgetx']
        if len(good) > 1:
            sys.exit('STOP: more than one EdgeTX storage is mounted:\n' + '\n'.join(f'  {x[1]}  ({board_of(Path(x[1])) or "board not known"})' for x in good)
                     + '\nWhich one is it? Disconnect the other, or name it with --card. Nothing was done.' + unreadable(closed))
        if not good:
            sys.exit('No storage of an EdgeTX radio is mounted. Switch the radio on, connect the USB cable, choose "USB Storage" on the radio, wait 10 s.'
                     + ''.join(f'\n{x[1]}: {x[3]}.' for x in found) + unreadable(closed))
        if closed:
            print('Note:' + unreadable(closed))
        c = Path(good[0][1])
        print(f'Radio storage: {c}')
    what, note = classify(c) if kind(c) else (None, 'it does not exist')
    if what != 'edgetx':
        sys.exit(f'STOP: {c}: {note}. Nothing was done.')
    return c


# ---------------------------------------------------------------- files

def stop_walk(e):
    raise e


def files(base, tops=None):
    """{path from base: real path}. Stops on anything unreadable: a skipped folder would look like a good backup."""
    out, base = {}, Path(base)

    def add(p):
        out[unicodedata.normalize('NFC', p.relative_to(base).as_posix())] = p
    for top in tops or ['.']:
        p = base / top
        k = kind(p)
        if k == 'file':
            add(p)
        if k != 'dir':
            continue
        for d, ds, fs in os.walk(p, onerror=stop_walk):
            for x in ds:
                if os.path.islink(os.path.join(d, x)):
                    raise OSError(f'{os.path.join(d, x)} is a link to a folder, which is not followed. Put the real folder there')
            ds[:] = [x for x in ds if not JUNK.match(x)]
            for f in fs:
                if not JUNK.match(f):
                    add(Path(d) / f)
    return out


def junk(base):
    r = []
    for d, ds, fs in os.walk(base, onerror=stop_walk):
        ds[:] = [x for x in ds if not JUNK.match(x)]
        r += [(Path(d) / f).relative_to(base).as_posix() for f in fs if f.startswith('._') or f == '.DS_Store']
    print('macOS ._ and .DS_Store files on the card: ' + (', '.join(r) if r else 'none'))


def text(p):
    return p.read_bytes().decode('utf-8', 'replace').replace('\r\n', '\n')      # the radio writes CRLF


def compare(a, b, tops):
    """Differences by content, a = old, b = new."""
    A, B, r = files(a, tops), files(b, tops), []
    for k in sorted(A.keys() | B.keys()):
        if k not in B:
            r.append(('gone', k))
        elif k not in A:
            r.append(('new', k))
        elif not filecmp.cmp(A[k], B[k], shallow=False):
            r.append(('changed', k))
    return r


# ---------------------------------------------------------------- backups

def key(p):
    m = re.match(r'(\d{4}-\d\d-\d\d)(?:-(\d+))?-storage\Z', p.name)
    return (m[1], int(m[2] or 1)) if m else ('', 0)


def backups_in(folder):
    return sorted((folder / n for n in names(folder) if key(Path(n))[0] and kind(folder / n / 'MODELS') == 'dir'), key=key)


def confirm_lines(b):
    """(open, confirmed) models in models-to-confirm.txt. Every line that names a model is open, unless it is exactly CONFIRMED <real date>: modelN.yml"""
    wait, done = set(), set()
    for l in text(b / CONFIRM).splitlines() if kind(b / CONFIRM) == 'file' else []:
        found = {x.lower() for x in re.findall(r'model\d+\.yml', l, re.I)}
        m = re.match(r'CONFIRMED (\d{4}-\d\d-\d\d): +(model\d+\.yml)\b', l.strip(), re.I)
        try:
            good = {m[2].lower()} if m and datetime.date.fromisoformat(m[1]) else set()
        except ValueError:
            good = set()
        done |= good
        wait |= found - good
    return wait, done - wait


def flagged(b):
    return confirm_lines(b)[0]


def confirmed(b):
    return confirm_lines(b)[1]


def model_files(d):
    return {n.lower(): Path(d) / n for n in names(d) if MODEL.match(n)}


def baseline(n, older):
    """The newest earlier backup whose copy of this model is not waiting for confirmation."""
    for b in reversed(older):
        if n in model_files(b / 'MODELS') and n not in flagged(b):
            return b


# ---------------------------------------------------------------- one model, radio.yml

def split(t):
    """The lines as the radio reads them: only CR and LF end one. str.splitlines() knows ten more characters and would hide a damaged line end."""
    return re.split(r'\r\n|\r|\n', t[:-1] if t.endswith('\n') else t)


def blocks(t, name):
    m = re.search(rf'^{name}: *\n((?:[ \t].*\n|\n)*)', t, re.M)
    out = []
    for line in split(m[1]) if m else []:
        if re.match(r' ?-\s*$', line):
            out.append({})
        elif out:
            k = re.match(r'\s+(\w+):\s*(.*)', line)
            if k:
                out[-1].setdefault(k[1], k[2].strip('"'))
    return out


def title(t):
    m = re.search(r'^header:.*\n\s+name: "?([^"\n]*)', t, re.M)
    return m[1] if m else '?'


def mixes(t):
    out = []
    for b in blocks(t, 'mixData'):
        d = b.get('destCh', '')
        out.append((f'CH{int(d) + 1}' if d.isdecimal() else 'CH?', b.get('srcRaw'), b.get('weight'), b.get('name', ''), b.get('swtch')))
    return out


def steady(t, counters):
    """The lines of a model without what every flight changes: the flight counters (global variables named in fleet.json; counters=None: all of them)
    and the state of the screen or function buttons."""
    want = None if counters is None else {str(int(c[2:]) - 1) for c in counters}
    out, path = [], []
    for l in split(t):
        n = len(l) - len(l.lstrip())
        if l.strip():
            while path and path[-1][0] >= n:
                path.pop()
            path.append((n, l.strip().split(':')[0]))
        w = [x[1] for x in path]
        counter = (re.fullmatch(r'\s+val: -?\d+', l) and len(w) == 5 and w[0] == 'flightModeData' and w[2] == 'gvars' and (want is None or w[3] in want))
        button = re.fullmatch(r'\s+state: [01]', l) and w[0] == 'customSwitches' and len(w) == 3      # EdgeTX 2.12
        if counter or button or re.fullmatch(r'functionSwitchLogicalState: \d+', l):                  # EdgeTX 2.6 to 2.11
            l = l.split(':')[0] + ': *'
        out.append(l)
    return out


def flown(a, b, counters):
    """Do two files of a model differ only in what every flight changes? Line ends count here."""
    a, b = (p.read_bytes().decode('latin-1') for p in (a, b))
    return a.count('\r') == b.count('\r') and steady(a, counters) == steady(b, counters)


def delta(a, b):
    return [l for l in difflib.unified_diff(a, b, n=0, lineterm='') if not l.startswith(('--- ', '+++ ', '@@'))]


def check_model(p, old, counters):
    """(name, problems) of one model file. Models have no checksum, so the radio never warns about a hole in one."""
    raw, t, bad = p.read_bytes(), text(p), []
    if b'\0' in raw:
        bad.append('contains zero bytes')
    if re.search('[\x01-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]', t):
        bad.append('contains control characters')
    if '\ufffd' in t:
        bad.append('contains bytes that are not text')
    if not raw.endswith(b'\n'):
        bad.append('does not end with a line break: cut off?')
    for s in ('semver', 'header', 'mixData'):
        if not re.search(rf'^{s}:', t, re.M):
            bad.append(f'has no "{s}" section' + (' (normal only if it was last saved by an EdgeTX before 2.7)' if s == 'semver' else ''))
    for i, l in enumerate(split(t), 1):
        if l.strip() and not re.match(r'\s*(-\s*$|-?\s*"?[\w./ +-]*"?:)', l) and not l.startswith('   '):
            bad.append(f'line {i} looks broken: {l[:50]!r}')
    new = mixes(t)
    if not new:
        bad.append('no mixes at all')
    for m in new:
        if m[1] in (None, 'NONE'):
            bad.append(f'mix on {m[0]} "{m[3]}" has no source')
    if old:
        o = text(old)
        for m in mixes(o):
            if m in new:
                new.remove(m)
            else:
                bad.append('mix gone or changed: %s source %s weight %s "%s"' % m[:4])
        for m in new:
            bad.append('mix new or changed: %s source %s weight %s "%s"' % m[:4])
        d = delta(steady(o, counters), steady(t, counters))
        if d:
            bad.append(f'{len(d)} lines differ: ' + ' | '.join(l[0] + ' ' + l[1:].strip() for l in d[:6]) + (' | ...' if len(d) > 6 else ''))
            if steady(o, None) == steady(t, None):
                bad.append('only global variables changed. Is one of them a flight counter? Then name it in "flight_counters" in fleet.json')
    return title(t), bad


def check_radio(p):
    """radio.yml: CRC-16 (0x1021, start 0xFFFF) over everything after the first line."""
    if kind(p) != 'file':
        return 'is missing'
    head, _, rest = p.read_bytes().partition(b'\n')
    m = re.match(rb'checksum: (\d+)\s*$', head)
    if not m:
        return 'has no checksum line: damaged, or written by an EdgeTX before 2.8'
    c = 0xFFFF
    for b in rest:
        c ^= b << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return '' if rest and c == int(m[1]) else f'checksum is wrong (says {int(m[1])}, is {c}): damaged'


# ---------------------------------------------------------------- is it the same radio?

def radio_text(c):
    p = Path(c) / 'RADIO/radio.yml'
    return text(p) if kind(p) == 'file' else ''


def board_of(c):
    m = re.search(r'^board: *"?([\w.+-]+)', radio_text(c), re.M)
    return m[1] if m else None


def version_of(c):
    m = re.search(r'^semver: *"?(\d+)\.(\d+)([\w.+-]*)', radio_text(c), re.M)
    return ((int(m[1]), int(m[2])), m[1] + '.' + m[2] + m[3]) if m else (None, None)


def calibration(c):
    """The calibration of sticks and pots: numbers that two radios of one type hardly share."""
    m = re.search(r'^calib: *\n((?:[ \t].*\n)+)', radio_text(c), re.M)
    return m[1] if m else None


def titles(c):
    return {n: title(text(p)) for n, p in model_files(Path(c) / 'MODELS').items()}


def in_common(c, b):
    """Models that the card and a backup share. A default name such as "Model 1" says nothing, unless the calibration is the same too."""
    same = calibration(c) is not None and calibration(c) == calibration(b)
    here, there = titles(c), titles(b)
    plain = lambda t: t == '?' or not t.strip() or re.fullmatch(r'model ?\d*', t.strip(), re.I)
    r = {t for t in here.values() if t in there.values() and not plain(t)}
    return r | ({n for n in here if n in there and (here[n] == there[n] or plain(here[n]))} if same else set())


def same_radio(c, a, f, rid, last):
    """Stop with a question when the card does not look like the radio whose backups it would join."""
    if a.same_radio:
        return
    ask = f' Is this really the radio "{rid}"? If yes, run it again with --same-radio. If not, name the right one with --radio (a new radio first gets an entry in fleet.json). Nothing was done.'
    if last:
        x, y = board_of(c), board_of(last)
        if x and y and x != y:
            sys.exit(f'STOP: the card is from a radio with the board "{x}", the last backup {last.name} from "{y}".{ask}')
        if titles(c) and titles(last) and not in_common(c, last):
            sys.exit(f'STOP: the card has no model in common with the last backup {last.name}.{ask}')
    mine = calibration(c)
    for i in f.radios:
        others = backups_in(f.radio_dir(i)) if i != rid else []
        if others and mine and mine == calibration(others[-1]) and (not last or mine != calibration(last)):
            sys.exit(f'STOP: the card has the stick calibration of the radio "{i}" ({others[-1].name}).{ask}')
        if others and not last and board_of(c) == board_of(others[-1]) and in_common(c, others[-1]):
            sys.exit(f'STOP: "{rid}" has no backup yet, and the card shares models with the radio "{i}" ({others[-1].name}).{ask}')
    if a.cmd == 'take' and last and mine and calibration(last) and mine != calibration(last):      # the others write nothing, and since() names it
        sys.exit(f'STOP: the stick calibration is not the one of the last backup {last.name}: calibrated again, or another radio of the same type?{ask}')


# ---------------------------------------------------------------- judging a card or a backup

class Radio:
    """One radio of the fleet file, and its backups."""
    def __init__(self, a):
        self.fleet = fleet.load(a.fleet)
        if not self.fleet.radios:
            fleet.stop(f'there is no radio in {self.fleet.file} yet. Add one first (skill setup-fleet)')
        if a.radio is None and len(self.fleet.radios) > 1:
            fleet.stop(f'which radio? Name it with --radio. In {self.fleet.file}: {", ".join(self.fleet.radios)}')
        self.id, self.entry = self.fleet.radio(a.radio)
        self.dir = self.fleet.radio_dir(self.id)
        self.counters = self.entry.get('flight_counters', [])
        self.known = {k.lower(): v for k, v in self.entry.get('models', {}).items()}
        self.backups = backups_in(self.dir)
        self.last = self.backups[-1] if self.backups else None

    def future(self):
        """A backup with a later date than today stays the newest one, whatever is saved after it."""
        if self.last and key(self.last)[0] > f'{datetime.date.today()}':
            return [f'{self.last.name} is dated in the future: is the clock of this computer right, or was it wrong then? Until that day newer backups are not used to compare with. '
                    'If the date is wrong, rename that folder to the real day']
        return []

    def health(self, base, older, own=None, live=False):
        """Print the state of all models and radio.yml. own = the backup that base is, if it is one. live = base is the present card.
        Returns {model: problems}, [other things to explain]."""
        here, r, more = model_files(base / 'MODELS'), {}, []
        want = set(here)
        if older:
            want |= set(model_files(older[-1] / 'MODELS')) | flagged(older[-1])
        if own:
            want |= flagged(own) | confirmed(own)
        if live:
            want |= {n for n in self.known if MODEL.match(n)}
        labels = base / 'MODELS/labels.yml'
        listed = {x.lower() for x in re.findall(r'^\s+(model\d+\.yml):', text(labels), re.M | re.I)} if not older and kind(labels) == 'file' else set()
        want |= listed
        print('Models and radio settings:')
        for n in sorted(want, key=lambda x: (int(re.sub(r'\D', '', x)), x)):
            b = baseline(n, older)
            good = model_files(b / 'MODELS')[n] if b else None
            against = f'compared with {b.name}' if b else 'NOT compared'
            last = model_files(older[-1] / 'MODELS').get(n) if older else None
            if n not in here:
                t, bad = '?', ['is missing' + (f', was in {b.name}' if b else ', but labels.yml names it' if n in listed else ', but fleet.json names it' if n in self.known else '')]
            else:
                t, bad = check_model(here[n], good, self.counters)
                if not b:
                    bad.append('no earlier confirmed copy to compare with: ' + HALF)
                    if last and steady(text(last), self.counters) == steady(text(here[n]), self.counters):
                        bad.append(f'the same as the unconfirmed copy in {older[-1].name}')
            who = f'{n} "{t}"' + (f' ({self.known[n]})' if n in self.known and self.known[n] != t else '')
            if own and n in confirmed(own):
                print(f'  {who}: ok, the change was confirmed by the user ({against})')
                for x in bad:
                    print('     - ' + x)
                continue
            if own and n in flagged(own):
                bad.append(f'waits for confirmation in {CONFIRM}')
            if bad:
                r[n] = bad
            print(f'  {who}: {"LOOK AT THIS" if bad else "ok"} ({against})')
            for x in bad:
                print('     - ' + x)
            if not own and not bad and last and b != older[-1] and steady(text(last), self.counters) != steady(text(here[n]), self.counters):
                more.append(f'{n} is the last good copy again, but not the unconfirmed one in {older[-1].name}')
                print(f'     LOOK AT THIS: {more[-1]}. Repaired, or was a wanted change lost?')
        if not here:
            r.setdefault('model?.yml', ['no models at all'])
            print('  NO MODELS AT ALL')
        q = check_radio(base / 'RADIO/radio.yml')
        print('  radio.yml: ' + (f'LOOK AT THIS: {q}' if q else 'ok (checksum right)'))
        return r, more + ([f'radio.yml: {q}'] if q else []) + odd(base, here)

    def since(self, c):
        """Print what changed in the settings. Returns what has to be explained; the models are judged in health()."""
        if not self.last:
            print(f'There is no earlier backup of "{self.id}" in {self.dir}: NOTHING COULD BE COMPARED.')
            return [f'first backup of "{self.id}": nothing could be compared, so a loss before today is not seen']
        d, r = compare(self.last, c, STATE), self.future()
        print(f'Settings against {self.last.name}: ' + ('identical' if not d else ''))
        for w, k in d:
            usual, e = changes(self.last, c, k) if w == 'changed' else (False, '')
            print(f'  {w}: {k}{e}')
            top = k.split('/')
            if len(top) == 2 and top[0] == 'MODELS' and MODEL.match(top[1]):
                continue
            if k == 'flights-history.csv' and w == 'changed':
                new = (c / k).read_bytes()
                usual = new.startswith((self.last / k).read_bytes()) and b'\0' not in new
            if k == 'MODELS/labels.yml' and w == 'changed' and not usual:
                w = 'changed more than usual'
            if k in LEFTOVER or w != 'new' and not usual:
                r.append(f'{w}: {k}' + (f' ({LEFTOVER[k]})' if k in LEFTOVER else ''))
        x, y = calibration(self.last), calibration(c)
        if x and y and x != y:
            r.append('the calibration of the sticks is not the one of the last backup: calibrated again, or another radio of the same type?')
        return r

    def file_list(self, rows):
        prev = [p for p in self.backups if kind(p / 'inventory.txt') == 'file']
        if not prev:
            print(f'All {len(rows)} files on the card: no earlier file list to compare with.')
            return []

        def parse(lines):
            return {unicodedata.normalize('NFC', x[3]): x[0] for x in (l.split(' ', 3) for l in lines if l)}
        a = parse((prev[-1] / 'inventory.txt').read_text(encoding='utf-8', errors='surrogateescape').splitlines())
        b = parse(rows)
        d = [('GONE', k) for k in a if k not in b] + [('size changed', k) for k in b if k in a and a[k] != b[k]] + [('new', k) for k in b if k not in a]
        made = [x for x in d if x[1].endswith('.luac')]
        d = [x for x in d if x not in made]
        print(f'All {len(rows)} files on the card against the file list of {prev[-1].name} (names and sizes only): ' + ('same' if not d else f'{len(d)} differences'))
        for w, k in d:
            print(f'  {w}: {k}')
        if made:
            print(f'  and {len(made)} .luac files, which the radio makes itself')
        g = [k for w, k in d if w == 'GONE' and k.split('/')[0] not in STATE]
        z = [k for w, k in d if w == 'size changed' and k.split('/')[0] not in STATE + ['LOGS']]      # log files grow
        return [f'{len(x)} files {t}: {", ".join(x[:5])}' + (' ...' if len(x) > 5 else '') for x, t in ((g, 'gone from the card'), (z, 'with another size than before')) if x]


LEFTOVER = {'RADIO/radio_new.yml': 'the radio was stopped while it saved its settings', 'RADIO/radio_error.yml': 'the radio found its settings damaged at a start and put them aside here'}
USUAL = {'MODELS/labels.yml': (r'\s*(hash|lastopen):', 'only hashes and last-opened times'),
         'RADIO/radio.yml': (r'(checksum|globalTimer|currModelFilename|currModel):', 'only checksum, on-time, current model')}


def odd(base, here):
    """Files that the radio, or this script, treats in a special way. Printed; returned when a model may be hidden behind them."""
    r, folder = [], base / 'MODELS'
    loose = [n for n in names(folder) if kind(folder / n) == 'file' and not JUNK.match(n) and not MODEL.match(n)]
    other = [n for n in loose if n.lower().endswith('.yml') and n.lower() not in ('labels.yml', 'models.yml')]
    if other:
        print(f'  not checked: MODELS/{", MODELS/".join(other)}. EdgeTX 2.8 and later load only model<number>.yml')
        if (version_of(base)[0] or (0, 0)) < (2, 8):
            r.append(f'models with other names were not checked: {", ".join(other)}')
    old = [n for n in loose if n.lower().endswith('.bin')]
    if old:
        print(f'  not checked: {len(old)} old binary models (.bin) in MODELS')
    sub = {}
    for k in files(base, ['MODELS']):
        parts = k.split('/')
        if len(parts) > 2 and k.lower().endswith('.yml'):
            sub.setdefault('/'.join(parts[:-1]), []).append(parts[-1])
    for d, x in sorted(sub.items()):
        print(f'  not checked: {len(x)} .yml files in {d}, a folder that the radio does not load models from')
        if not here:
            r.append(f'there are models in {d}, but none in MODELS')
    for k in ('MODELS/models.yml', 'RADIO/models.yml'):
        if kind(base / k) == 'file':
            r.append(f'{k} is there: at its next start a colour radio with EdgeTX 2.8 or later moves every model that this list does not name to MODELS/UNUSED')
            print(f'  LOOK AT THIS: {r[-1]}')
    return r


def changes(a, b, k):
    """(harmless bookkeeping only?, text) for one changed file, line by line and in order."""
    top = [k.split('/')[0]]
    A, B = files(a, top)[k], files(b, top)[k]
    if not k.endswith(('.yml', '.csv', '.lua', '.txt')):
        return False, f'  {A.stat().st_size} -> {B.stat().st_size} bytes'
    ch = delta(text(A).split('\n'), text(B).split('\n'))
    if k in USUAL and ch and all(re.match(USUAL[k][0], l[1:]) for l in ch):
        return True, '  ' + USUAL[k][1]
    if not ch:
        return False, '  only line endings, or bytes that are not text'
    return False, ''.join(f'\n       {l[0]} {l[1:].strip()}' for l in ch[:60]) + (f'\n       ... {len(ch) - 60} MORE LINES, look at them with diff' if len(ch) > 60 else '')


def inventory(c):
    rows = []
    for k, p in sorted(files(c).items(), key=lambda i: i[0].lower()):
        s = p.stat()
        rows.append(f'{s.st_size} {datetime.datetime.fromtimestamp(s.st_mtime):%Y-%m-%d %H:%M} {k}')
    return rows


def verdict(bad, more):
    if bad or more:
        print('\nTO EXPLAIN, ask the user if it was not planned:')
        for x in [f'{m}: {"; ".join(v)}' for m, v in bad.items()] + more:
            print('  - ' + x)
    return 1 if bad or more else 0


# ---------------------------------------------------------------- commands

def find(a):
    if a.card:
        found, closed = [('', a.card, *classify(a.card))] if kind(a.card) == 'dir' else fleet.stop(f'no folder {a.card}'), []
    else:
        table = mounts()
        found, closed = storages(table)
        fat = [m[1] for m in table if m[2].lower() in FAT]
        print(f'FAT volumes mounted: {", ".join(fat) or "none"}')
    for device, where, what, note in found:
        if what == 'edgetx':
            print(f'{where}: EdgeTX {version_of(where)[1] or "(version not known)"}, board {board_of(where) or "not known"}, {len(model_files(Path(where) / "MODELS"))} models' + (f', device {device}' if device else ''))
        else:
            print(f'{where}: NOT USABLE, {note}')
    if closed:
        print(unreadable(closed).strip())
    good = [x for x in found if x[2] == 'edgetx']
    if len(good) > 1:
        print('More than one radio: name the right one with --card, or disconnect the other.')
    if not found:
        print('No storage of an EdgeTX radio. Radio on, USB cable in, choose "USB Storage" on the radio, wait 10 s.')
    return 0 if len(good) == 1 and len(found) == 1 and not closed else 1


def status(a):
    r = Radio(a)
    c = card(a, r.entry)
    same_radio(c, a, r.fleet, r.id, r.last)
    more = r.since(c)
    bad, q = r.health(c, r.backups, live=True)
    more += q + r.file_list(inventory(c))
    junk(c)
    return verdict(bad, more)


def real(c, x):
    """--also PATH as it is really spelled on the card; nothing outside the card, none of our own names."""
    p = Path(x)
    p = Path(os.path.normpath(p if p.is_absolute() else c / p))
    base = Path(os.path.normpath(c))
    try:
        parts = p.relative_to(base).parts
    except ValueError:
        parts = ()
    if not parts:
        fleet.stop(f'--also {x}: must be a file or folder on the card')
    fold = lambda s: unicodedata.normalize('NFC', s).casefold()
    q = c
    for part in parts:
        n = [e for e in names(q) if e == part] or [e for e in names(q) if fold(e) == fold(part)]
        if not n:
            fleet.stop(f'not on the card: {x}')
        q = q / n[0]
    r = q.relative_to(c).as_posix()
    if r.casefold() in {o.casefold() for o in OWN} or r.casefold().startswith('after-'):       # after-...: notes and undo copies that are put into a backup later
        fleet.stop(f'--also {x}: that name is used by the backup itself')
    if not files(c, [r]):
        fleet.stop(f'--also {x}: nothing in it')
    return r


def take(a):
    if len(a.arg) != 1 or not a.arg[0].strip():
        fleet.stop('Say why, in quotes, in a few words: take "before the new mixes". Files to save too go after --also')
    r = Radio(a)
    c = card(a, r.entry)
    same_radio(c, a, r.fleet, r.id, r.last)
    state = [s for s in STATE if kind(c / s)]
    also = [t for t in dict.fromkeys(real(c, x) for x in a.also) if t.split('/')[0] not in STATE]
    tops, day = state + also, f'{datetime.date.today()}'
    used = [int(m[1] or 1) for m in (re.match(rf'(?:\.partial-)?{day}(?:-(\d+))?-storage\Z', n) for n in names(r.dir)) if m]
    n = max(used, default=0) + 1
    dst = r.dir / (f'{day}-storage' if n == 1 else f'{day}-{n}-storage')
    tmp = r.dir / ('.partial-' + dst.name)      # gets its real name only when complete and compared
    try:
        tmp.mkdir(parents=True)
        src = files(c, tops)
        for p in src.values():
            t = tmp / p.relative_to(c)
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, t)
            os.utime(t, (p.stat().st_mtime,) * 2)
        rows = inventory(c)
        if not {'MODELS', 'RADIO'} <= set(state) or classify(c)[0] != 'edgetx':
            raise OSError('the storage cannot be read any more. Was the radio disconnected?')
        d = compare(c, tmp, tops)
        if d or not src.keys() <= files(tmp).keys():
            raise OSError(f'the copy differs from the card: {d}')
        more = r.since(c)
        bad, q = r.health(tmp, r.backups, live=True)
        more += q + r.file_list(rows)
        (tmp / 'inventory.txt').write_text('\n'.join(rows) + '\n', encoding='utf-8', errors='surrogateescape')
        if bad:
            (tmp / CONFIRM).write_text('Changed, or not compared, when this backup was taken. When the user has confirmed that a model is as wanted, put "CONFIRMED YYYY-MM-DD: " in front of its line.\n'
                                       + ''.join(f'{m}: {"; ".join(x)}\n' for m, x in bad.items()), encoding='utf-8')
        explain = [f'`{m}`: see `{CONFIRM}`' for m in bad] + more
        (tmp / 'README.md').write_text(
            f'# {r.entry["name"]}: storage backup{"" if n == 1 else f" #{n}"}, taken {day} ({a.arg[0]})\n\n'
            + ('**To explain before anything here is restored** (damage, or a wanted change?):\n\n' + ''.join(f'- {x}\n' for x in explain) + '\n' if explain else '')
            + f'{", ".join(f"`{t}`" for t in tops)}: copied at {datetime.datetime.now():%H:%M}, identical to the card. `inventory.txt`: all {len(rows)} files on the card.\n'
            'Keep it private: models and `radio.yml` can hold receiver and owner IDs, names and other personal settings.\n\n'
            'TODO: ' + (f'what changed since [{r.last.name}](../{r.last.name}/README.md)' if r.last else 'this is the first backup, so note what the user checked on the radio')
            + ', what is written to the card afterwards, and the undo command.\n', encoding='utf-8')
        tmp.rename(dst)
    except (OSError, UnicodeError, KeyboardInterrupt) as e:
        sys.exit(f'BACKUP FAILED, do not write to the card: {e or type(e).__name__}\nThe incomplete copy is {tmp}; it does not count as a backup, delete it after a good one.')
    print(f'\nBACKUP COMPLETE: {dst}, {len(src)} files, all compared with the card.' + (f' Also saved: {", ".join(also)}' if also else ''))
    e = verdict(bad, more)
    print('Now finish its README.md (the TODO line).')
    return e


def own_files(c, a):
    """Compare the user's own files (--files FOLDER) with the card. Returns the number of problems."""
    base, bad = Path(a.files).expanduser(), 0
    if kind(base) != 'dir':
        fleet.stop(f'--files {a.files}: no such folder')
    x, y = base.resolve(), c.resolve()
    if x == y or y in x.parents or x in y.parents:
        fleet.stop(f'--files {a.files}: is on the card itself, so nothing would be compared')
    have = files(base)
    if a.only:
        want = [unicodedata.normalize('NFC', Path(os.path.normpath(o)).as_posix()) for o in a.only]
        for o in want:
            if o not in have:
                fleet.stop(f'--only {o}: no such file in {base}. Name single files as on the card, for example IMAGES/plane.png')
    else:
        want = [k for k in have if k.casefold() != 'readme.md']
    if not want:
        fleet.stop(f'--files {a.files}: no files in it')
    now = files(c)
    print(f'\nYour {len(want)} files in {base}:')
    for k in want:
        e = 'is NOT ON THE CARD' if k not in now else '' if filecmp.cmp(have[k], now[k], shallow=False) else 'DIFFERS on the card'
        bad += bool(e)
        if e or len(want) <= 20:
            print(f'  {k}: ' + (e or 'same on the card'))
    print(f'  {len(want) - bad} same, {bad} not')
    return bad


def check(a):
    if len(a.arg) > 1:
        fleet.stop('check takes one backup. Your own files go after --files')
    if a.only and not a.files:
        fleet.stop('--only needs --files FOLDER')
    r = Radio(a)
    b = r.last if not a.arg else next((p for p in (r.dir / a.arg[0], Path(a.arg[0]).expanduser()) if kind(p) == 'dir'), None)
    if a.arg and not b:
        fleet.stop(f'no such backup: {a.arg[0]}')
    c = card(a, r.entry)
    same_radio(c, a, r.fleet, r.id, r.last)
    late = [] if a.arg else r.future()
    for x in late:
        print('LOOK AT THIS: ' + x)
    more, differ = late, []
    if b:
        x, y = board_of(c), board_of(b)
        if x and y and x != y and not a.same_radio:
            sys.exit(f'STOP: the card is from a radio with the board "{x}", {b.name} from "{y}". Is it the right backup? If yes, add --same-radio.')
        held = {k: p for k, p in files(b).items() if k not in OWN and not k.startswith('after-')}
        if not held:
            fleet.stop(f'{b} holds no files of the card')
        now = files(c)
        d = [('gone', k) for k in held if k not in now] + [('changed', k) for k in held if k in now and not filecmp.cmp(held[k], now[k], shallow=False)]
        d += [('new', k) for k in now if k.split('/')[0] in ('MODELS', 'RADIO') and k not in held]
        print(f'Card against the {len(held)} files in {b.name}: ' + ('identical' if not d else ''))
        for w, k in sorted(d, key=lambda x: x[1]):
            ok, e = changes(b, c, k) if w == 'changed' else (False, '')
            if w == 'changed' and k.startswith('MODELS/') and MODEL.match(k[7:]) and flown(held[k], now[k], r.counters):
                ok, e = True, e + '\n       only what every flight changes'
            print(f'  {w}: {k}{e}')
            if not ok:
                differ.append(f'{w}: {k}')
        for s in STATE:
            if s in now and s not in held:
                print(f'  not in this backup, so not compared: {s}')
    else:
        more.append(f'there is no backup of "{r.id}" yet: NOTHING COULD BE COMPARED with one')
        print(more[-1])
    if a.files:
        n = own_files(c, a)
        more += [f'{n} of your own files are not on the card as they should be, see above'] if n else []
    print()
    m, q = r.health(c, r.backups, live=True)
    junk(c)
    return verdict(m, more + differ + q)


def models(a):
    if not a.arg:
        fleet.stop('Name a backup folder or a model file')
    r, worst = Radio(a), 0
    for x in a.arg:
        p = Path(x).expanduser()
        p = p if kind(p) else r.dir / x
        if not kind(p):
            fleet.stop(f'not found: {x}')
        full = p.resolve()
        if full.name == 'MODELS' and kind(full.parent / 'RADIO') == 'dir':      # so that a missing model is seen
            p = full = full.parent
        own = next((q for q in [full, *full.parents] if key(q)[0]), None)
        older = [b for b in r.backups if not own or key(b) < key(own)]          # a folder from elsewhere, such as rescued files: compare with all
        if kind(p / 'MODELS') == 'dir':
            print(f'{full.name}:')
            m, q = r.health(p, older, own)
            worst |= bool(m or q)
            continue
        one = [p] if kind(p) == 'file' else sorted(model_files(p).values())
        if not one:
            what, note = classify(p)
            fleet.stop(f'no model files (model<number>.yml) in {p}' + (f': {note}' if what else ''))
        for f in one:
            n = f.name.lower()
            b = baseline(n, older)
            t, bad = check_model(f, model_files(b / 'MODELS')[n] if b else None, r.counters)
            if own and n in confirmed(own):
                print(f'{f.name} "{t}": ok, the change was confirmed by the user')
                continue
            if own and n in flagged(own):
                bad.append(f'waits for confirmation in {own.name}/{CONFIRM}')
            worst |= bool(bad or not b)
            print(f'{f.name} "{t}": {"LOOK AT THIS" if bad or not b else "ok"} (' + (f'compared with {b.name}' if b else 'NOT compared with an earlier copy: ' + HALF) + ')')
            for y in bad:
                print('   - ' + y)
    return int(worst)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument('cmd', choices=['find', 'status', 'take', 'check', 'models'])
    ap.add_argument('arg', nargs='*')
    ap.add_argument('--also', nargs='+', action='extend', default=[], metavar='PATH')
    ap.add_argument('--files', metavar='FOLDER')
    ap.add_argument('--only', nargs='+', action='extend', default=[], metavar='PATH')
    ap.add_argument('--radio', metavar='ID')
    ap.add_argument('--card', metavar='DIR')
    ap.add_argument('--same-radio', action='store_true')
    ap.add_argument('--fleet')
    a = ap.parse_intermixed_args(argv)
    for o, v, cmds in (('--also', a.also, ['take']), ('--files', a.files, ['check']), ('--only', a.only, ['check']),
                       ('--card', a.card, ['find', 'status', 'take', 'check']), ('--same-radio', a.same_radio, ['status', 'take', 'check'])):
        if v and a.cmd not in cmds:
            ap.error(f'{o} belongs to {", ".join(cmds)}')
    if a.cmd in ('find', 'status') and a.arg:
        ap.error(f'{a.cmd} takes no names')
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, 'reconfigure'):
            s.reconfigure(errors='backslashreplace')
    try:
        return {'find': find, 'status': status, 'take': take, 'check': check, 'models': models}[a.cmd](a)
    except (OSError, UnicodeError) as e:
        sys.exit(('BACKUP FAILED, do not write to the card' if a.cmd == 'take' else 'STOP, could not read something, so nothing above is a clean result') + f': {e}')


if __name__ == '__main__':
    sys.exit(main())
