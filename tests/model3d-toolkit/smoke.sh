#!/bin/bash
# Tests model3d-toolkit: tests/model3d-toolkit/smoke.sh [--keep]      exit 0 only if every line says ok
# It copies the plugin, read only, to a folder with spaces in its path, installs the packages into an empty data folder, makes models from the template,
# runs every command of every SKILL.md on them as written, and shows that each check finds a planted fault. --keep leaves the folder with all pictures.
# Needs node, npm, uv, a Chromium, a graphics chip and internet; claude for the validation. Never more than two browsers at once.
set -u; cd "$(dirname "$0")/../.." || exit 2; REPO=$PWD; SRC="$REPO/plugins/model3d-toolkit"; KEEP=
case "${1:-}" in '') ;; --keep) KEEP=1;; *) sed -n '2,5p' "$0"; exit 2;; esac
for t in node npm uv python3; do command -v $t >/dev/null || { echo "missing: $t"; exit 2; }; done
T=$(mktemp -d "${TMPDIR:-/tmp}/m3d smoke.XXXXXX") && T=$(cd "$T" && pwd -P) && [ -n "$T" ] || exit 2
mkdir -p "$T/logs" "$T/w/scratch dir"
finish() { chmod -R u+w "$T"; if [ "$KEEP" ]; then echo "kept: $T"; else rm -rf "$T"; fi; }; trap finish EXIT; trap 'exit 130' INT TERM

# want <exit code> <text that must be printed, or ""> <name> <command ...>
want() { local code=$1 text=$2 name=$3 log t0=$SECONDS e; shift 3; log="$T/logs/$(echo "$name" | tr -c 'A-Za-z0-9\n' _).txt"
  "$@" >"$log" 2>&1; e=$?
  if [ $e -eq "$code" ] && { [ -z "$text" ] || grep -qF -- "$text" "$log"; }; then echo "ok    $name ($((SECONDS - t0)) s)"
  else echo "FAIL  $name: exit $e, expected $code${text:+ and \"$text\"}"; tail -12 "$log" | sed 's/^/        /'; echo "$name" >>"$T/failed"; fi; }

echo "== texts"
if command -v claude >/dev/null; then want 0 passed "validate the marketplace" claude plugin validate --strict "$REPO"; want 0 passed "validate the plugin" claude plugin validate --strict "$SRC"
else echo "FAIL  claude is not installed, nothing validated"; echo validate >>"$T/failed"; fi
want 0 "" "commands, options and paths in the texts exist" python3 "$REPO/tests/commands.py" check "$SRC"
want 0 "" "template data is up to date" node "$SRC/scripts/assemble.mjs" "$SRC/template" --check

export CLAUDE_PLUGIN_ROOT="$T/plug in" CLAUDE_PLUGIN_DATA="$T/da ta" MODEL="$T/w/my model" SCRATCH="$T/w/scratch dir" FILE="$T/w/my file"
export M3D_DATA="$CLAUDE_PLUGIN_DATA" PYTHONDONTWRITEBYTECODE=1; S="$CLAUDE_PLUGIN_ROOT/scripts"; cp -R "$SRC" "$CLAUDE_PLUGIN_ROOT"; chmod -R a-w "$CLAUDE_PLUGIN_ROOT"; cd "$T/w" || exit 2
py() { local s=$1; shift; uv run -q --script "$S/$s" "$@"; }
fix() { uv run -q --script "$REPO/tests/model3d-toolkit/fixtures.py" "$@"; }
skill() { python3 "$REPO/tests/commands.py" script "$CLAUDE_PLUGIN_ROOT" "$1" >"$T/$1.sh" && bash "$T/$1.sh"; }
create() { # the shape file belongs in the model that the second command makes, so it is put there on the way
  python3 "$REPO/tests/commands.py" script "$CLAUDE_PLUGIN_ROOT" create-model | awk '/cad2json/ && !d { print "mkdir -p \"$MODEL/shapes\"; cp grip.py \"$MODEL/shapes/\""; d = 1 } { print }' >"$T/create.sh" && bash "$T/create.sh"; }
cp "$REPO/tests/model3d-toolkit/fixtures/box-30x20x10.step" part.step; py sdf.py --help | sed -n '/from sdf import/,/# NAME/p' | sed 's/^    //' >grip.py

echo "== the commands of each skill, as written"
want 2 "Run once" "scripts say when setup is missing" node "$S/facts.mjs" "$SRC/template"
want 0 "ok   phone" "skill create-model" create
want 0 "ready" "setup again, as after an update" bash -c 'rm -rf "$M3D_DATA/node_modules/esbuild"; node "$CLAUDE_PLUGIN_ROOT/scripts/setup.mjs"'
photo() { fix cam . && node "$S/shots.mjs" "$MODEL" --shots truth.json --out true && fix photo . true/left.png; }
want 0 "" "make a photo from a known camera" photo
want 0 "" "skill measure-from-photos" skill measure-from-photos
want 0 "" "  a tick on the turned photo is measured where the spec has it" fix tick flat.png
eyes() { python3 -c 'import json, sys
a, b = (json.load(open(f))[0] for f in ("truth.json", "shots.json")); d = sum((x - y) ** 2 for x, y in zip(a["eye"], b["eye"])) ** .5
print(d, a["fov"], b["fov"]); sys.exit(d > 8 or abs(a["fov"] - b["fov"]) > .6)'; }
want 0 "" "  the fitted camera is the true one (8 mm, 0.6 degrees)" eyes
refine() { local k n; cp camera-read.json r0.json; py fit-camera.py r0.json --shots rs0.json; for k in 0 1; do n=$((k + 1)); node "$S/shots.mjs" "$MODEL" --shots rs$k.json --out rr$k && py through-camera.py refine --shots rs$k.json --photo photo.jpg --render rr$k/left.png --points r$k.json --patch 60 --out r$n.json || return 1; py fit-camera.py r$n.json --shots rs$n.json; done; }
want 0 "" "corners read 6 px too far in are corrected with the render" refine
same() { python3 -c 'import json, sys
a, b, c = (json.load(open(f))[0] for f in ("truth.json", "rs0.json", "rs2.json")); d = lambda s: sum((x - y) ** 2 for x, y in zip(a["eye"], s["eye"])) ** .5
print("distance from the true camera, mm:", d(b), "->", d(c)); sys.exit(d(c) > 6 or d(c) > d(b))'; }
want 0 "" "  and the camera gets nearer to the true one" same
mm() { python3 -c 'import json; print(*("--px=%s,%s" % tuple(p) for p in json.load(open("face-points.json"))[-1]["px"]))' | xargs uv run -q --script "$S/through-camera.py" mm --shots truth.json --plane y=15; }
want 0 "50.0" "millimetres on a plane, through the true camera" mm
want 0 "x 20.0" "  on the right side of the object" mm
want 0 "" "skill match-photo" skill match-photo
cp shots.json "$SCRATCH/"; cp -R before "$SCRATCH/before"
want 0 "" "skill check-model" skill check-model
want 0 "" "skill share-model" skill share-model

echo "== other states and sizes"
want 0 " 0 wrong" "plates and shells are closed and their holes open" node "$REPO/tests/model3d-toolkit/geometry.mjs" "$SRC"
{ want 0 "" "collisions, other finish" node "$S/collisions.mjs" "$MODEL" --variant finish=graphite
  want 0 "" "clearance, other finish" node "$S/clearance.mjs" "$MODEL" --variant finish=graphite
  want 0 "" "facts, other finish" node "$S/facts.mjs" "$MODEL" --variant finish=graphite --parts --json facts.json
  want 0 "size 30.000 x 20.000 x 10.000" "a CAD file" py cad2json.py part.step --out "$MODEL-empty/viewer/parts/bracket.gltf.json"
} &
{ want 0 "" "page, dark, phone size" node "$S/page.mjs" "$MODEL" --theme dark --size 390x844
  want 0 "" "page, empty model" node "$S/page.mjs" "$MODEL-empty"
  want 0 "" "collisions, empty model" node "$S/collisions.mjs" "$MODEL-empty"
} & wait
cat >"$MODEL-empty/assembly.mjs" <<'JS'
export default ({ meta, add }) => {
  meta({ name: 'Meshes', groups: ['Parts'] });
  add({ id: 'a.bracket', part: 'bracket', mesh: 'bracket', label: 'Bracket', group: 'Parts', at: [0, 0, 0], explode: [0, 0, 40], status: 'est.', source: 'test' });
  add({ id: 'a.grip', part: 'bracket', mesh: 'grip', label: 'Grip', group: 'Parts', at: [0, -14.9, 0], status: 'est.', source: 'test' });
};
JS
cp "$MODEL/viewer/parts/grip.gltf.json" "$MODEL-empty/viewer/parts/"; mv "$MODEL-empty/specs/block.json" "$MODEL-empty/specs/bracket.json"
want 0 "" "a CAD part and a moulded part in a model" node "$S/assemble.mjs" "$MODEL-empty"
want 0 "50.00 x 49.90 x 12.00" "  their size on the page" node "$S/facts.mjs" "$MODEL-empty"

echo "== planted faults must be found"
plant() { # <number> <file> <text> <new text>: a fresh copy of the model with one change
  local m="$T/w/fault $1"; rm -rf "$m"; cp -R "$MODEL" "$m"; python3 -c 'import sys
p, a, b = sys.argv[1:]; s = open(p).read(); assert a in s, "not found: " + a; open(p, "w").write(s.replace(a, b, 1))' "$m/$2" "$3" "$4" || { echo "plant $2" >>"$T/failed"; return; }
  [ "${5:-}" ] || node "$S/assemble.mjs" "$m" >/dev/null || echo "plant $2" >>"$T/failed"; }
F1="$T/w/fault 1"; F2="$T/w/fault 2"; F3="$T/w/fault 3"
{ plant 1 assembly.mjs 'E.board_gap, foot + 28.5]' 'E.board_gap - 1.5, foot + 28.5]'; want 1 board.main "a board pushed into its posts" node "$S/collisions.mjs" "$F1"
  plant 1 assembly.mjs 'at: [0, front, axis]' 'at: [0, front + 5, axis]'; want 1 fan.guard "a guard in the air" node "$S/collisions.mjs" "$F1"
  plant 1 assembly.mjs 'at: [0, 1, axis]' 'at: [0, 9, axis]'; want 1 fan.guard "a rotor too close to its guard" node "$S/clearance.mjs" "$F1"
  plant 1 viewer/build/lib.js 'geo.translate(x, y, z);' 'geo.translate(x, y, z); { const u = geo.attributes.uv; for (let i = 0; i < 4; i++) u.setX(i, 1 - u.getX(i)); }'; want 1 mirrored "a mirrored print" node "$S/facts.mjs" "$F1"
  echo '[{"name":"a","zom":2}]' >bad.json; want 2 "unknown key" "a misspelled key in a shot" node "$S/shots.mjs" "$MODEL" --shots bad.json
} &
{ plant 2 viewer/build/enclosure.js 'export function buildFoot(spec) {' 'export function buildFoot(spec) { nope();'; want 1 nope "a script error" node "$S/page.mjs" "$F2"
  plant 2 viewer/app.js 'model.whenReady = main()' 'setInterval(() => { if (photo.refined) invalidate(); }, 50); model.whenReady = main()'; want 1 "still drawing while idle" "a page that never rests" node "$S/page.mjs" "$F2" --cycles 3
  plant 2 viewer/app.js "controls.addEventListener('start', () => {" "controls.addEventListener('start', () => { const t = new THREE.DataTexture(new Uint8Array(4), 1, 1); t.needsUpdate = true; renderer.initTexture(t);"; want 1 grows "a texture leak" node "$S/page.mjs" "$F2"
} & wait
stale() { local s; for s in facts collisions clearance page shots pack; do node "$S/$s.mjs" "$F3" >"$T/stale.txt" 2>&1; [ $? -eq 1 ] && grep -q "does not match specs" "$T/stale.txt" || { echo "$s says nothing"; cat "$T/stale.txt"; return 1; }; done; [ ! -e "$F3/fault 3.html" ]; }
plant 3 specs/enclosure.json '"value": 62' '"value": 63' raw; want 0 "" "all six scripts stop at old data" stale
node "$S/assemble.mjs" "$F3" >/dev/null; want 1 "wrong size: 63.00" "an overall size that is not the source's" node "$S/facts.mjs" "$F3"
plant 3 assembly.mjs "at: [0, rear, foot + 33], facing: 'rear'" "at: [0, rear, foot + 33], facing: 'front'"; want 1 "nobody can see: case.label" "a label that faces into the case" node "$S/facts.mjs" "$F3"
plant 3 viewer/parts.js "case 'knob':" "// case 'knob':" raw; want 1 "no case 'knob'" "a case that is commented out" node "$S/assemble.mjs" "$F3"
plant 3 viewer/build/enclosure.js "name: 'rubber' }" "name: 'rubber', map: new THREE.TextureLoader().load('parts/t.png') }"
mkdir -p "$F3/viewer/parts"; python3 -c 'import base64, sys; open(sys.argv[1], "wb").write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))' "$F3/viewer/parts/t.png"
want 0 "" "a picture loaded by three.js is packed" node "$S/pack.mjs" "$F3" --out tex.html; want 0 "" "  and found by the packed page" node "$S/page.mjs" --file tex.html; want 0 "Permission is hereby granted" "  with the licence of three.js" cat tex.html
printf '%%PDF-1.7\0 jane.doe@example.org %0300d' 0 >"$F3/viewer/parts/notes.pdf"; node "$S/pack.mjs" "$F3" --out pdf.html >/dev/null; want 1 "embedded parts/notes.pdf" "a private file inside a packed page" python3 -I "$S/scan.py" pdf.html
plant 3 viewer/build/enclosure.js "name: 'rubber' }" "name: 'rubber', map: new THREE.TextureLoader().load(new URL('t.png', import.meta.url).href) }"; want 1 "import.meta.url" "a path that packing breaks" node "$S/pack.mjs" "$F3" --out url.html
spec() { plant 3 specs/knob.json "$2" "$3" raw; want 1 "$4" "$1" node "$S/assemble.mjs" "$F3"; }
plant 3 viewer/parts.js "case 'knob':" "case 'knob' :" raw; want 0 "" "a blank before the colon of a case" node "$S/assemble.mjs" "$F3"
plant 3 specs/knob.json '"mass_g"' '"massg"' raw; want 0 'did you mean "mass_g"' "a misspelled mass" node "$S/assemble.mjs" "$F3"
spec "a number without a source" '"source"' '"sorce"' "no source"
spec "a wrong date" '"checked": "' '"checked": "x' "must be a date"
spec "a day that does not exist" '"checked": "2026' '"checked": "2026-02-30", "was": "2026' "must be a date"
spec "a home folder in a spec" '"material": "' '"material": "/Users/someone/x ' "path of your computer"
plant 3 specs/knob.json '"material": "' '"material": "from jane.doe@example.org, '; want 1 jane.doe "a mail address in a model" python3 -I "$S/scan.py" "$F3/viewer"
echo Knobbly >words.txt; plant 3 specs/knob.json '"material": "' '"material": "Knobbly '; want 1 Knobbly "a word from the user's list" python3 -I "$S/scan.py" "$F3/viewer" --words words.txt
echo jane >words.txt; mkdir -p names; echo 'photo JaneDesk' >names/jane_desk.txt; want 1 "2 hits" "a name inside a file name and a longer word" python3 -I "$S/scan.py" names --words words.txt
hidden() { python3 -c 'import base64
b = bytes(range(200, 256)) * 6; t = base64.b64encode(b"my mail is jane.doe@example.org, " * 12).decode()
print("const a = %r;" % base64.urlsafe_b64encode(b + b"jane.doe@example.org" + b).decode(), file=open("url64.js", "w")); print(*(t[i:i + 76] for i in range(0, len(t), 76)), sep=chr(10), file=open("lines64.txt", "w"))'
  python3 -I "$S/scan.py" url64.js | grep "NOT READ" && python3 -I "$S/scan.py" lines64.txt | grep "e-mail"; }
want 0 "" "base64 in its other forms" hidden
unseen() { mkdir -p seen/a "seen/closed" none real && echo x >seen/a/t.txt && ln -sfn ../real seen/link; python3 -I "$S/scan.py" seen >scan.txt && return 1; grep "link to a folder" scan.txt || return 1
  rm seen/link; chmod 000 seen/closed; python3 -I "$S/scan.py" seen >scan.txt; local e=$?; chmod 755 seen/closed; [ $e -eq 1 ] && grep closed scan.txt || return 1; python3 -I "$S/scan.py" none && return 1; python3 -I "$S/scan.py" seen; }
want 0 "" "a folder that the scan cannot read is never clean" unseen
jpeg() { python3 -c 'import struct
seg = lambda t, d: b"\xff" + bytes([t]) + struct.pack(">H", len(d) + 2) + d
open("notes.jpg", "wb").write(b"\xff\xd8" + seg(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0") + seg(0xED, b"Photoshop 3.0\x008BIM\4\4\0\0\0\0\0\x0d\x1c\x02\x50\0\x08Jane Doe") + seg(0xFE, b"from Jane") + b"\xff\xd9")'; python3 -I "$S/scan.py" notes.jpg; }
want 1 "2 hits" "the comment and the author of a JPEG" jpeg
hidden_in_pictures() { python3 - <<'P'
import os, random, struct, subprocess, sys, zlib
S = os.environ['CLAUDE_PLUGIN_ROOT'] + '/scripts/scan.py'; mail = b'jane.doe@example.org'; xmp = b'<x:xmpmeta><dc:description>' + mail + b'</dc:description></x:xmpmeta>'
seg = lambda t, d: b'\xff' + bytes([t]) + struct.pack('>H', len(d) + 2) + d
scan = seg(0xDA, bytes(6)) + b'\1\2\xff\0\3\xff\xd0\4'; jpg = lambda a=b'', c=b'', e=b'': b'\xff\xd8' + a + scan + c + b'\xff\xd9' + e
ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d)); png = lambda a=b'', e=b'': b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 0, 0, 0, 0)) + a + ch(b'IDAT', zlib.compress(b'\0\0')) + ch(b'IEND', b'') + e
wc = lambda t, d: t + struct.pack('<I', len(d)) + d + b'\0' * (len(d) % 2); web = lambda a=b'', e=b'': (lambda d: b'RIFF' + struct.pack('<I', len(d)) + d)(b'WEBP' + wc(b'VP8L', bytes(9)) + a) + e
rec = lambda n, d: b'\x1c\2' + bytes([n]) + struct.pack('>H', len(d)) + d; ps = lambda d: b'Photoshop 3.0\x008BIM\4\4\0\0' + struct.pack('>I', len(d)) + d
ex = lambda tag, typ, d: b'II*\0' + struct.pack('<IHHHIII', 8, 1, tag, typ, len(d), 26, 0) + d
heic = b'\0\0\0\x18ftypheic\0\0\0\0mif1heic'; noise = random.Random(1).randbytes(3000000)
bad = {'jpeg xmp': jpg(seg(0xE1, b'http://ns.adobe.com/xap/1.0/\0' + xmp)), 'png xmp': png(ch(b'iTXt', b'XML:com.adobe.xmp\0\0\0\0\0' + xmp)), 'png packed': png(ch(b'zTXt', b'Software\0\0' + zlib.compress(b'by ' + mail))), 'png packed itxt': png(ch(b'iTXt', b'XML:com.adobe.xmp\0\1\0\0\0' + zlib.compress(xmp))),
  'png software': png(ch(b'tEXt', b'Software\0by ' + mail)), 'webp xmp': web(wc(b'XMP ', xmp)), 'city': jpg(seg(0xE1, b'<photoshop:City>Springfield<')), 'user comment': jpg(seg(0xE1, b'Exif\0\0' + ex(0x9286, 7, b'ASCII\0\0\0hello from Jane'))),
  'windows author': jpg(seg(0xE1, b'Exif\0\0' + ex(0x9C9D, 1, 'Jane Doe'.encode('utf-16-le')))), 'long caption': jpg(seg(0xED, ps(rec(120, b'x' * 300)))), 'instructions': jpg(seg(0xED, ps(rec(40, b'call Jane')))), 'fill byte': jpg(b'\xff' + seg(0xFE, b'from Jane')),
  'comment after the pixels': jpg(b'', seg(0xFE, b'from Jane')), 'after a jpeg': jpg(e=mail), 'after a png': png(e=mail), 'after a webp': web(e=mail), 'cut off': jpg()[:-2], 'artist': jpg(seg(0xE1, b'<x:xmpmeta tiff:Artist="Jane Doe">')), 'heic xmp': heic + b'<x:xmpmeta>\n<a>' + mail + b'</a></x:xmpmeta>', 'late binary': b'a' * 9000 + b'\0\1\2' + mail}
good = {'jpeg': jpg(seg(0xE0, b'JFIF\0\1\1\0\0\1\0\1\0\0')), 'png': png(ch(b'tEXt', b'Software\0Paint 3')), 'webp': web(), 'heic': heic + noise, 'tiff': b'II*\0\0\0\0\0' + noise}; wrong = 0
for want, group in ((1, bad), (0, good)):
    for name, data in group.items():
        open('pic.bin', 'wb').write(data); r = subprocess.run([sys.executable, '-I', S, 'pic.bin'], capture_output=True, text=True)
        if r.returncode != want or r.stderr: wrong += 1; print(name, r.returncode, r.stdout, r.stderr)
sys.exit(wrong > 0)
P
}
want 0 "" "text in 20 hidden places of pictures, and 5 clean pictures" hidden_in_pictures
needs() { local n=0 t; rm -rf need; cp -R "$MODEL" need; cp need/viewer/index.html i.html; echo x >need/viewer/x.jpg
  while IFS= read -r t; do python3 -c 'import sys; s = open("i.html").read(); open("need/viewer/index.html", "w").write(s.replace("</body>", sys.argv[1] + "</body>"))' "$t"; node "$S/pack.mjs" need --out need.html >need.txt 2>&1; [ $? -eq 1 ] && grep -q "the page needs x.jpg" need.txt || { echo "not found: $t"; tail -3 need.txt; n=1; }; done; return $n; }
want 0 "" "files that a packed page would miss" needs <<<$'<style>p{background:url(x.jpg)}</style>\n<p style="background:url(x.jpg)">\n<link rel="icon" href="x.jpg">\n<svg><image href="x.jpg"/></svg>\n<object data="x.jpg"></object>\n<img src=x.jpg>\n<img alt="a > b" src="x.jpg">'
fine() { python3 -c 's = open("i.html").read(); open("need/viewer/index.html", "w").write(s.replace("</body>", "<link rel=\"canonical\" href=\"https://example.com/\"><!-- <img src=x.jpg> --><a href=\"x.jpg\">x</a><p>gap <thickness of the rubber feet measured without load, 5\" pipe</p></body>"))'; echo 'console.log("<!--");' >>need/viewer/app.js; node "$S/pack.mjs" need --out need.html & local p=$! i; for i in $(seq 60); do kill -0 $p 2>/dev/null || { wait $p; return; }; sleep 1; done; kill $p; echo "still running after 60 s"; return 1; }
want 0 "" "  no false alarm and no hang on a loose < in a text" fine
mkdir own; echo '{"name":"mine"}' >own/package.json; want 1 "packages of something else" "setup in a folder with another project" env M3D_DATA="$T/w/own" node "$S/setup.mjs"; want 0 mine "  which is unchanged" cat own/package.json
mkdir -p own2/node_modules/leftpad; want 1 "packages of something else" "  also without a package.json" env M3D_DATA="$T/w/own2" node "$S/setup.mjs"; want 0 "" "  whose packages stay" test -d own2/node_modules/leftpad
private() { local n=0 t; while IFS= read -r t; do echo "$t" >private.txt; python3 -I "$S/scan.py" private.txt >/dev/null && { echo "not found: $t"; n=1; }; done; echo 'vec2( 0.12345, 0.67890 ) [0.57735, 0.57735] 5 V = 0.5 A, "$1.$2", ISO 4762' >private.txt; python3 -I "$S/scan.py" private.txt || n=1; return $n; }
want 0 "" "prices, places, parcels and serial numbers" private <<<$'cost me $45.99 in March\nPrice: 45 CHF\n₹ 450\n45 ₹\npaid ₹450\n48.85837, 2.29448\nparcel LP00123456789012\nserial number SN 4839201\n12 Main Street, Springfield'
want 1 "WRONG" "sizes all 1.4 times too large, camera" py fit-camera.py camera-scale.json --shots x.json
want 0 "SCALE NOT PROVED" "  nobody can tell without a known size" py fit-camera.py camera-open.json --shots x.json
want 1 "WRONG" "sizes all 1.4 times too large, face" py rectify.py --photo face.jpg --points face-scale.json --size=-20,-15,20,15 --out x.png
want 0 "SCALE NOT PROVED" "  nobody can tell without a known size, face" py rectify.py --photo face.jpg --points face-open.json --size=-20,-15,20,15 --out x.png
python3 -c 'import json; l = json.load(open("face-open.json")); l.append({"known": 3, "px": [l[0]["px"], l[0]["px"]], "source": "pin"}); json.dump(l, open("short.json", "w"))'
want 1 "proves little" "a known size that is too short to prove much" py rectify.py --photo face.jpg --points short.json --size=-20,-15,20,15 --out x.png
want 2 "does nothing for a STEP file" "a unit for a file that has its own" py cad2json.py part.step --list --units inch
want 1 BAD "a wrong check point for the camera" py fit-camera.py camera-bad.json --shots x.json
want 1 "TOO FAR" "a wrong check point on a face" py rectify.py --photo face.jpg --points face-bad.json --size=-20,-15,20,15 --out x.png
want 1 "" "pictures that miss on one side" py pixdiff.py "$SCRATCH/shots" before
want 2 "not empty" "a folder that is not empty is left alone" node "$S/new-model.mjs" "$MODEL" --name x
want 2 "outside the plugin" "no model inside the plugin" node "$S/new-model.mjs" "$CLAUDE_PLUGIN_ROOT/x" --name x

echo "== afterwards"
want 0 "" "the plugin folder is unchanged" diff -r "$SRC" "$CLAUDE_PLUGIN_ROOT"
if [ -s "$T/failed" ]; then KEEP=1; echo "FAILED: $(wc -l <"$T/failed" | tr -d ' ') of the checks above"; exit 1; fi; echo "all passed in $SECONDS s"
