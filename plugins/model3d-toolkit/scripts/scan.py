#!/usr/bin/env python3
"""Finds private text in files that are going to be shared. Exit 1 when it finds something.

  python3 -I scan.py <viewer folder or packed file> [...] [--words words.txt] [--allow REGEX]

Reads every text file whatever its name says, file names too, and looks for e-mail addresses, phone numbers, keys and tokens, home folders, order and tracking
numbers, prices and places. In pictures it looks for GPS position, camera, date, author and comments, and all text beside the pixels is examined like a text file. Files embedded as base64, as in a packed page, are decoded and examined like files:
what is neither text nor a known picture is listed as NOT READ, also exit 1, like a folder or file that cannot be opened and a link to a folder, except the vertex buffers of the viewer's own meshes.
  --words   a text file with one word or phrase per line that must not appear: the user's name, company, street, project names. # starts a comment.
            Found anywhere, in capitals or not, also inside longer words, file names and identifiers: "jane doe" finds jane_doe.jpg and JaneDoe. Words of up to three letters
            must stand between other characters than letters: "ann" finds ann_2.jpg, not "channel" and not AnnDesk
  --allow   leave out hits whose surroundings match this
Not covered: names without --words, street addresses in other forms than "12 Main Street", rounded coordinates, amounts without a currency, local phone numbers without
a word such as "phone" before them, serial numbers without the word "serial", text in base64 of fewer than 40 characters, base64 strings of fewer than 200 characters that hold no text, and text in an encoded web address.
In HEIC, AVIF and TIFF files pieces of text under 24 characters are examined only in the usual EXIF and XMP fields.
It cannot see text drawn into a picture, a texture or an outline, nor text that is private only by its meaning. So a clean scan is no proof: also read the text."""
import base64, binascii, os, re, struct, sys, zlib

RULES = {
    'e-mail': r'(?<![\w.+-])[\w.+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b(?!/)',
    'phone number': r'\btel:\+?\d|(?<![\w.,+-])\+\d{1,3}[\s.()-]{0,2}\d(?:[\s().-]{0,2}\d){6,12}(?![\w.])|(?<![\w.])\(\d{3}\)\s?\d{3}-\d{4}\b|\b(?:phone|mobile|call|whatsapp)\b\W{0,5}\d[\d\s().-]{6,}\d',
    'key or token': r'\b(?:sk-[\w-]{16,}|sk_live_\w+|gh[pousr]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|npm_\w{30,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]*)|-----BEGIN [A-Z ]*PRIVATE KEY',
    'password or secret': r'''\b(?:api[_-]?key|secret|password|passwd|access[_-]?token|auth[_-]?token|bind(?:ing)?[ _-]?phrase)["']?\s*[:=]\s*["']?[^\s"',;(){}]{6,}''',
    'home folder': r'/Users/[\w.-]+|/home/[\w.-]+/|[A-Z]:\\{1,2}Users\\{1,2}[\w.-]+|/private/(?:tmp|var)/|(?<![\w.)\]])~/[\w.]',
    'order number': r'\border(?:ed)?\s*(?:no\.?|number|nr\.?|id|#)\s*[:#]?\s*\w*\d|\border:?\s*#?\s?\d{5,}|\border(?:ed)?\b[^"\n]{0,25}#\s?\d{4,}(?![0-9a-f])|\borders?/\d{4}|\binvoice\s*(?:no\.?|number|#)?\s*[:#]?\s*\w*\d{4,}',
    'tracking number': r'\btracking\s*(?:no\.?|number|code|#)\s*[:#]?\s*\w*\d|(?-i:\b[A-Z]{2}\d{9}[A-Z]{2}\b)|(?-i:\b[A-Z]{2,4}\d{10,16}\b)|(?-i:\b1Z[0-9A-Z]{16}\b)|(?<![\d.\w/-])\d{15,22}(?![\d\w.])',
    'serial number': r'\bserial\s*(?:no\b\.?|number|nr\b\.?|#)?[\s:#]*(?:s/?n\b[\s:#]*)?[a-z0-9-]*\d{3,}|\bs/n[\s:#]*[a-z0-9-]*\d{3,}',
    'price paid or purchase': r'[£¥\u20a0-\u20cf]\s?\d|\$\s?\d[\d,]*\.\d\d\b|\d\s?[£\u20a0-\u20cf]|(?-i:\b\d[\d.,]*\s?(?:USD|EUR|GBP|KRW|BRL|MXN|ZAR|SGD|HKD|NZD|HUF|CHF|JPY|CNY|RUB|PLN|CZK|SEK|NOK|DKK|CAD|AUD|INR|UAH|TRY)\b|\b(?:USD|EUR|GBP|KRW|BRL|MXN|ZAR|SGD|HKD|NZD|HUF|CHF|JPY|CNY|RUB|PLN|CZK|SEK|NOK|DKK|CAD|AUD|INR|UAH|TRY)\s?\d)|\b(?:costs?|price|spent)\b[^"\n]{0,15}\$\s?\d|\b\d+(?:\.\d+)?\s(?:dollars|euros|pounds sterling|roubles|rubles)\b|\breceipt\b|\b(?:price|i|we|he|she|they) paid\b|\bpaid\s*(?:[$£¥\u20a0-\u20cf]|[A-Z]{3}\s?)\s*\d|\b(?:bought|purchased|ordered) (?:from|at|on|for|in) \w|\bmy parcel|\bparcels? arriv',
    'place': r'\b-?\d{1,2}\.\d{4,}\s*°?\s*[NS]\b[,\s]+-?\d{1,3}\.\d{4,}\s*°?\s*[EW]\b|\d{1,3}°\s?\d{1,2}[\'′]\s?[\d.]+(?:"|″|\'\')?\s?[NSEW]\b|\blat(?:itude)?["\']?\s*[:=]\s*["\']?-?\d{1,2}\.\d{3,}|(?<![\w.])-?\d{1,2}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}(?![\w.])|(?-i:\b\d{1,5}[a-z]?\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Boulevard|Blvd|Court|Square)\b)|maps\.google|google\.\w+/maps|goo\.gl/maps',
}
RX = {k: re.compile(v, re.I) for k, v in RULES.items()}
CODE_NOISE = re.compile(r'\borders?\s*(?:id|no)\b\s*[:=]')            # "orderId:" in program code names a variable, not an order
PAIR = re.compile(r'-?[\d.]+\s*,\s*-?[\d.]+')
B64 = re.compile(rb'(?:base64,([A-Za-z0-9+/_-]{8,}={0,2})|(?<=["\'`])([A-Za-z0-9+/_-]{40,}={0,2})(?=\\?["\'`])|(?<![^\s>"\'`])((?:[A-Za-z0-9+/_-]{60,}\r?\n[ \t]*){2,}[A-Za-z0-9+/_-]*={0,2})(?![^\s<"\'`]))')   # embedded files: data: addresses, and strings that are nothing but base64, blocks broken into lines; both alphabets
BUFFER = re.compile(rb'"uri\\?"\s*:\s*\\?"data:application/(?:octet-stream|gltf-buffer);$')                    # the vertex data of a .gltf.json
FILES = (b'%PDF', b'PK\3\4', b'\x1f\x8b', b'7z\xbc\xaf', b'Rar!', b'glTF', b'SQLite', b'\xd0\xcf\x11\xe0')     # never vertex data
EXIF = {0x010F: 'camera maker', 0x0110: 'camera model', 0x0132: 'date', 0x013B: 'author', 0x8298: 'copyright', 0x9003: 'date taken', 0xA430: 'owner', 0xA431: 'camera serial number', 0x010E: 'description'}
WINDOWS = {0x9C9B: 'title', 0x9C9C: 'comment', 0x9C9D: 'author', 0x9C9E: 'keywords', 0x9C9F: 'subject'}

RUNS = re.compile(rb'(?:[\x20-\x7e]|[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|\xf0[\x90-\xbf][\x80-\xbf]{2}){4,}'), re.compile(rb'(?:[\x20-\x7e]\0){4,}'), re.compile(rb'(?:\0[\x20-\x7e]){4,}')
XMP = re.compile(rb'((?:dc:(?:creator|description|title|rights|subject)|tiff:(?:Artist|Make|Model)|xmpRights:Owner|mwg-rs:Name|xmp:CreateDate|photoshop:(?:AuthorsPosition|City|State|Country|CaptionWriter|Headline|Credit|Source|Instructions)|Iptc4xmp\w+:\w+|\w+:(?:OwnerName|CameraOwnerName|\w*SerialNumber|PersonInImage|GPSL(?:at|ong)itude))\b)')

def strings(b):
    """Readable pieces of binary data: ASCII and UTF-8, and plain letters in UTF-16."""
    return [m.group().decode('utf-8', 'replace') for m in RUNS[0].finditer(b)] + [m.group().replace(b'\0', b'').decode() for r in RUNS[1:] for m in r.finditer(b)]

def inside(b):
    """The same for files whose pixels cannot be told from their text: the XMP packets, and only long pieces of the rest, because pixels can look like short words."""
    return [s for m in re.finditer(rb'<x:xmpmeta.*?</x:xmpmeta>', b, re.S) for s in strings(m.group())] + [s for s in strings(b) if len(s) >= 24]

def tiff(b):
    """Private entries of an EXIF block."""
    out = []; e = {b'II': '<', b'MM': '>'}.get(b[:2])
    if not e: return out
    def ifd(off, gps=False, deep=0):
        if off + 2 > len(b) or deep > 3: return
        for i in range(min(struct.unpack_from(e + 'H', b, off)[0], 200)):
            q = off + 2 + 12 * i
            if q + 12 > len(b): return
            tag, typ, n, val = struct.unpack_from(e + 'HHII', b, q); d = b[val:val + n] if n > 4 else b[q + 8:q + 8 + n]
            if gps: out.append('GPS position') if tag in (2, 4) else None
            elif tag == 0x8825: ifd(val, True, deep + 1)
            elif tag == 0x8769: ifd(val, False, deep + 1)
            else:
                s = d.split(b'\0')[0].decode('utf-8', 'replace') if tag in EXIF and typ == 2 else d.decode('utf-16-le', 'replace') if tag in WINDOWS else ' '.join(strings(d[8:])) if tag == 0x9286 else ''
                s = s.replace('\0', '').strip()
                if s: out.append(f'{EXIF.get(tag) or WINDOWS.get(tag) or "comment"}: {s[:60]}')
    if len(b) >= 8: ifd(struct.unpack_from(e + 'I', b, 4)[0])
    return list(dict.fromkeys(out))

def iptc(b):
    """Text entries of the IPTC block in a Photoshop segment."""
    out = []
    for m in re.finditer(rb'8BIM\x04\x04', b):
        i = m.end() + (b[m.end()] + 2 & ~1 if m.end() < len(b) else 0)
        if i + 4 > len(b): continue
        d = b[i + 4:i + 4 + struct.unpack_from('>I', b, i)[0]]; i = 0
        while i + 5 <= len(d) and d[i] == 0x1C:
            n = struct.unpack_from('>H', d, i + 3)[0]; k = n & 0x7FFF if n & 0x8000 else 0; head = i + 5 + k
            if k: n = int.from_bytes(d[i + 5:head], 'big')
            s = d[head:head + n].decode('utf-8', 'replace').strip(' \0')
            if d[i + 1] == 2 and d[i + 2] and s: out.append(f'IPTC text {d[i + 2]}: {s[:60]}')
            i = head + n
    return out

def inflate(d):
    try: return zlib.decompressobj().decompress(d, 1 << 24)
    except zlib.error: return d

def picture(b):
    """None if b is no picture, else (private things in its metadata, all text in its metadata, why it was not read to the end or '')."""
    if b[:3] == b'\xff\xd8\xff': kind = 'jpeg'
    elif b[:8] == b'\x89PNG\r\n\x1a\n': kind = 'png'
    elif b[:4] == b'RIFF' and b[8:12] == b'WEBP': kind = 'webp'
    elif b[4:8] == b'ftyp' and b[8:12] in (b'heic', b'heix', b'mif1', b'avif', b'msf1'): kind = 'heif'
    elif b[:4] in (b'II*\0', b'MM\0*'): return tiff(b) + ['XMP ' + m.group(1).decode() for m in XMP.finditer(b)], inside(b), ''
    else: return None
    out, parts, end = [], [], None                      # parts: metadata blocks. end: where the picture is over
    def exif(d):
        for m in re.finditer(rb'(?:\A|Exif\0\0)(?=II\*\0|MM\0\*)', d): out.extend(tiff(d[m.end():]))
    if kind == 'jpeg':
        i = 2
        while i < len(b):
            if b[i] != 0xFF: break
            while i < len(b) and b[i] == 0xFF: i += 1       # fill bytes may stand before a marker
            if i >= len(b): break
            m = b[i]; i += 1
            if m == 0xD9: end = i; break
            if m == 1 or 0xD0 <= m <= 0xD7: continue
            if i + 2 > len(b) or (n := struct.unpack_from('>H', b, i)[0]) < 2: break
            d = b[i + 2:i + n]; i += n
            if m == 0xFE and d.strip(b'\0 '): out.append('comment: ' + d[:60].decode('utf-8', 'replace'))
            if m == 0xFE or 0xE0 <= m <= 0xEF: parts.append(d)
            if m == 0xE1: exif(d)
            if m == 0xED: out += iptc(d)
            if m == 0xDA:
                q = re.compile(rb'\xff+[^\x00\xff\xd0-\xd7]').search(b, i)
                if not q: break
                i = q.start()
    elif kind == 'png':
        i = 8
        while i + 12 <= len(b):
            n, t = struct.unpack_from('>I4s', b, i); d = b[i + 8:i + 8 + n]; i += 12 + n
            if t == b'IEND': end = i; break
            if t == b'eXIf': exif(d)
            if t in (b'tEXt', b'iTXt', b'zTXt'):
                k, _, v = d.partition(b'\0')
                if t == b'zTXt': v = inflate(v[1:])
                if t == b'iTXt': v = (inflate if v[:1] == b'\1' else bytes)(v[2:].split(b'\0', 2)[-1])
                if not k.startswith((b'Software', b'date:', b'XML:com.adobe.xmp')): out.append('text: ' + k.decode('latin-1') + ' = ' + v[:60].decode('utf-8', 'replace'))
                d = k + b' ' + v
            if t not in (b'IDAT', b'fdAT', b'PLTE', b'iCCP'): parts.append(d)
    elif kind == 'webp':
        i, stop = 12, 8 + struct.unpack_from('<I', b, 4)[0]
        while i + 8 <= min(len(b), stop):
            t, n = struct.unpack_from('<4sI', b, i); d = b[i + 8:i + 8 + n]; i += 8 + n + n % 2
            if t == b'EXIF': exif(d)
            if t not in (b'VP8 ', b'VP8L', b'ALPH', b'ANMF', b'ICCP'): parts.append(d)
        end = stop if stop <= len(b) else None
    else: exif(b); parts, end = [b], len(b)
    for d in parts:
        for m in XMP.finditer(d): out.append('XMP ' + m.group(1).decode())
    why = 'the picture is damaged or cut off' if end is None else 'more data follows after the end of the picture' if b[end:].strip(b'\0\r\n ') else ''
    return list(dict.fromkeys(out)), [s for d in parts for s in (inside if kind == 'heif' else strings)(d)], why

def main(argv):
    opts = {'--allow': None, '--words': None}
    if '-h' in argv or '--help' in argv: print(__doc__); return 0
    for k in opts:
        if k in argv:
            i = argv.index(k)
            if i + 1 >= len(argv): print(f'{k} needs a value', file=sys.stderr); return 2
            opts[k] = argv[i + 1]; del argv[i:i + 2]
    if not argv or any(a.startswith('-') for a in argv): print(__doc__, file=sys.stderr); return 2
    try:
        allow = re.compile(opts['--allow']) if opts['--allow'] else None; rx = dict(RX)
        if opts['--words']:
            w = [x.strip() for x in open(opts['--words'], encoding='utf-8') if x.strip() and not x.startswith('#')]
            if not w: print('--words: the file is empty', file=sys.stderr); return 2
            rx['your word'] = re.compile('|'.join((r'(?<![^\W\d_])%s(?![^\W\d_])' if len(x) < 4 else '%s') % r'[\s_.\-]*'.join(map(re.escape, x.split())) for x in w), re.I)
    except (OSError, UnicodeError, re.error) as e: print(e, file=sys.stderr); return 2
    files = []; unread = []
    def tree(a):
        for d, ds, fs in os.walk(a, onerror=lambda e: unread.append(f'{e.filename}: {e.strerror}')):
            unread.extend(f'{os.path.join(d, x)}: a link to a folder, not followed' for x in ds if os.path.islink(os.path.join(d, x)))
            for f in fs: yield os.path.join(d, f), os.path.relpath(os.path.join(d, f), a)
    for a in argv:
        if not os.path.exists(a): print('no such file or folder: ' + a, file=sys.stderr); return 2
        files += tree(a) if os.path.isdir(a) else [(a, os.path.basename(a))]
    hits = read = pics = 0
    def look(text, where):
        nonlocal hits
        for kind, r in rx.items():
            for m in r.finditer(text):
                if kind == 'order number' and CODE_NOISE.match(m.group(0)): continue
                if PAIR.fullmatch(m.group(0)) and (re.search(r'(?:[\[,]|\w\()\s*(?:-\s*)?$', text[:m.start()][-12:]) or re.match(r'\s*[\],]', text[m.end():m.end() + 12])): continue  # a list of numbers or a call, not a place
                ctx = text[max(0, m.start() - 60):m.end() + 40].strip()
                if allow and allow.search(ctx): continue
                hits += 1; print(f'{where}: {kind}: ...{ctx}...')
    def shot(b, where):
        nonlocal hits, pics
        found = picture(b)
        if found is None: return False
        pics += 1
        for t in found[0]: hits += 1; print(f'{where}: picture data: {t}')
        for t in found[1]: look(t, f'{where} (picture data)')
        if found[2]: unread.append(f'{where}: {found[2]}')
        return True
    for p, rel in sorted(files):
        look(rel, f'{p} (its name)')
        try: raw = open(p, 'rb').read()
        except OSError as e: unread.append(f'{p}: {e.strerror}'); continue
        if shot(raw, p): continue
        if raw[:2] in (b'\xff\xfe', b'\xfe\xff'): raw = raw.decode('utf-16', 'replace').encode()
        if b'\0' in raw: unread.append(p + ': neither text nor a known picture'); continue
        read += 1
        def embedded(m):  # examines one base64 block; what was decoded leaves the text
            body = re.sub(rb'\s', b'', m.group(1) or m.group(2) or m.group(3)).replace(b'-', b'+').replace(b'_', b'/'); before = raw[max(0, m.start() - 200):m.start()]; key = re.search(rb'"([^"\\]{1,120})\\?"\s*:\s*\\?["\']?$', before)
            where = f'{p}:{raw.count(10, 0, m.start()) + 1} (embedded{" " + key.group(1).decode("utf-8", "replace") if key else ""})'
            try: b = base64.b64decode(body.rstrip(b'=') + b'=' * (-len(body.rstrip(b'=')) % 4))
            except (ValueError, binascii.Error): return m.group(0)
            if key: look(key.group(1).decode('utf-8', 'replace'), f'{where} (its name)')
            if shot(b, where): return b'<data>'
            u16 = b[:2] in (b'\xff\xfe', b'\xfe\xff')
            try:
                t = b.decode('utf-16' if u16 else 'utf-8')
                if '\0' not in t:
                    for line in t.split('\n'): look(line, where)
                    return b'<data>' + b'\n' * m.group(0).count(b'\n') if not m.group(2) or len(body) >= 200 else m.group(0)
            except UnicodeError: pass
            if m.group(2) and len(body) < 200: return m.group(0)                                    # a long word, not a file
            if not (m.group(1) and BUFFER.search(before) and not b.startswith(FILES)): unread.append(where + ': neither text nor a known picture')
            return b'<data>' + b'\n' * m.group(0).count(b'\n')
        for n, line in enumerate(B64.sub(embedded, raw).decode('utf-8', 'replace').split('\n'), 1): look(line, f'{p}:{n}')
    for p in unread: print(f'NOT READ: {p}')
    if not read + pics: print('NOT READ: nothing. There was no file to look at')
    print(f'{read} text files and {pics} pictures read, {hits} hits'); return 1 if hits or unread or not read + pics else 0

sys.exit(main(sys.argv[1:]))
