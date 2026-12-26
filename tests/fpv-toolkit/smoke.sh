#!/bin/bash
# Tests fpv-toolkit: tests/fpv-toolkit/smoke.sh [--keep]      exit 0 only if every line says ok
# It runs the unit tests, copies the plugin, read only, to a folder with spaces in its path, runs every command of every SKILL.md on an invented fleet as written,
# and shows that planted faults are found. No quad, radio or mounted volume is looked at: radio.py gets an invented mount table. --keep leaves the folder with all pictures.
# Needs macOS with the Xcode command line tools, uv and internet (Betaflight source, GitHub); claude for the validation. The scripts run with /usr/bin/python3 if there is one.
set -u; cd "$(dirname "$0")/../.." || exit 2; REPO=$PWD; SRC="$REPO/plugins/fpv-toolkit"; HERE="$REPO/tests/fpv-toolkit"; KEEP=
case "${1:-}" in '') ;; --keep) KEEP=1;; *) sed -n '2,5p' "$0"; exit 2;; esac
for t in uv git clang python3; do command -v $t >/dev/null || { echo "missing: $t"; exit 2; }; done
PY=/usr/bin/python3; [ -x $PY ] || PY=$(command -v python3)
T=$(mktemp -d "${TMPDIR:-/tmp}/fpv smoke.XXXXXX") && T=$(cd "$T" && pwd -P) && [ -n "$T" ] || exit 2
mkdir -p "$T/logs" "$T/w"; unset FPV_FLEET
finish() { chmod -R u+w "$T"; if [ "$KEEP" ]; then echo "kept: $T"; else rm -rf "$T"; fi; }; trap finish EXIT; trap 'exit 130' INT TERM
export PYTHONDONTWRITEBYTECODE=1 CLAUDE_PLUGIN_ROOT="$T/plug in" CLAUDE_PLUGIN_DATA="$T/da ta" PY HERE; export FPV_DATA="$CLAUDE_PLUGIN_DATA"

# want <exit code> <text that must be printed, or ""> <name> <command ...>
want() { local code=$1 text=$2 name=$3 log t0=$SECONDS e; shift 3; log="$T/logs/$(echo "$name" | tr -c 'A-Za-z0-9\n' _).txt"
  "$@" >"$log" 2>&1; e=$?
  if [ $e -eq "$code" ] && { [ -z "$text" ] || grep -qF -- "$text" "$log"; } && ! grep -q '^Traceback' "$log"; then echo "ok    $name ($((SECONDS - t0)) s)"
  else echo "FAIL  $name: exit $e, expected $code${text:+ and \"$text\"}"; tail -12 "$log" | sed 's/^/        /'; echo "$name" >>"$T/failed"; fi; }

echo "== texts and unit tests"
if command -v claude >/dev/null; then want 0 passed "validate the marketplace" claude plugin validate --strict "$REPO"; want 0 passed "validate the plugin" claude plugin validate --strict "$SRC"
else echo "FAIL  claude is not installed, nothing validated"; echo validate >>"$T/failed"; fi
want 0 "" "commands, options and paths in the texts exist" python3 "$REPO/tests/commands.py" check "$SRC"
for t in fleet firmware quad radio osd; do want 0 "OK" "unit tests of $t.py" env FPV_TEST_NETWORK=1 "$PY" "$HERE/test_$t.py" & done; wait

cp -R "$SRC" "$CLAUDE_PLUGIN_ROOT"; chmod -R a-w "$CLAUDE_PLUGIN_ROOT"; S="$CLAUDE_PLUGIN_ROOT/scripts"; W="$T/w"; F="$W/my fleet"
want 0 "" "make an invented fleet" "$PY" "$HERE/fixtures.py" make "$W"
[ -s "$F/fleet.json" ] || exit 1
day=$(date +%F)

echo "== the commands of each skill, as written"
# The commands run unchanged. Only python3 and uv are watched: the first is the system's Python, radio.py gets the invented mount table, and every exit code is noted.
cat >"$T/head.sh" <<'SH'
codes=
note() { codes="$codes$1 "; echo "[exit $1]"; }
python3() { local e=0; case "$1" in */radio.py) "$PY" "$HERE/fixtures.py" radio "$@" || e=$?;; *) "$PY" "$@" || e=$?;; esac; note $e; }
uv() { local e=0; command uv "$@" || e=$?; note $e; }
SH
skill() { # <name> <exit codes, as a pattern>
  { cat "$T/head.sh"; python3 "$REPO/tests/commands.py" script "$CLAUDE_PLUGIN_ROOT" "$1" || echo exit 9; echo 'echo "codes: $codes"; case "$codes" in '"$2"') ;; *) echo "expected '"$2"'"; exit 1;; esac'; } >"$T/$1.sh"; bash "$T/$1.sh"; }
cd "$W" || exit 2
FOLDER="$W/new fleet" FILE="$W/cli.txt" want 0 "" "skill setup-fleet" skill setup-fleet '0\ 0\ 0\ 0\ '
cd "$F" || exit 2
# list, check, compare, compare, save
FILE="$W/new diff.txt" NEW="$W/new diff.txt" OLD="$W/old.txt" want 0 "pitch_srate" "skill backup-quad" skill backup-quad '0\ 0\ 0\ 0\ 0\ '
want 0 "" "  the file was saved byte by byte" cmp "$W/new diff.txt" "$F/backups/quads/whoop/$day-after-new-rates-diff-all.txt"
OWN_FILES="$W/my files" BACKUP_OR_MODEL_FILE="$F/backups/radios/main/$day-storage" want 0 "BACKUP COMPLETE" "skill backup-radio" skill backup-radio '0\ 0\ 0\ 0\ 0\ 0\ '
want 0 "" "  the sound was saved with --also" cmp "$W/my radio card/SOUNDS/en/hello.wav" "$F/backups/radios/main/$day-2-storage/SOUNDS/en/hello.wav"
# status and look have something to read here; the answer of `seen` depends on how old its example date is
ID=goggles VERSION=1.4.2 want 0 "installed 1.4.2" "skill check-firmware" skill check-firmware '1\ 1\ [01]\ 0\ '
looked() { ! grep -E "FAILED|WEAK" "$T/logs/skill_check_firmware.txt" && grep -q '"stable": "20' "$F/firmware-state.json"; }
want 0 "" "  GitHub's release list was read" looked
want 0 "" "skill preview-osd" skill preview-osd '0\ 0\ '
want 0 "" "  there is a sheet of pictures" test -s "$F/osd-preview/sheet.png"

echo "== planted faults must be found"
for s in fleet firmware quad radio; do want 2 "" "$s.py: an unknown option" "$PY" "$S/$s.py" --nonsense; done
want 2 "" "osd.py: an unknown option" uv run -q --script "$S/osd.py" whoop --nonsense
want 2 "exists already" "a second init" "$PY" "$S/fleet.py" init "$F"
mkdir "$W/empty"; for s in "firmware status" "quad list" "radio status" "fleet show"; do set -- $s; (cd "$W/empty" && want 2 "No fleet.json" "$1.py without a fleet file" "$PY" "$S/$1.py" "$2"); done
mkdir "$W/bad"; sed 's/"quads"/"quats"/' "$F/fleet.json" >"$W/bad/fleet.json"
want 1 'unknown key "quats"' "a misspelled key in fleet.json" "$PY" "$S/fleet.py" check --fleet "$W/bad"
want 2 'unknown key "quats"' "  no other script works with that file" "$PY" "$S/quad.py" list --fleet "$W/bad"
want 1 "!" "a diff that was cut off" "$PY" "$S/quad.py" check "$W/cut.txt"
for x in "cut.txt:NOT SAVED:a cut diff is not saved" "stranger.txt:NOT SAVED:a diff of an unknown controller is not saved" "burnt.txt:RETIRED:a diff of a retired controller is not saved"; do
  IFS=: read -r a b c <<<"$x"; want 1 "$b" "$c" "$PY" "$S/quad.py" save "$W/$a" --why x; done
want 0 "" "  nothing new in the backups" bash -c '[ "$(ls "$1" | wc -l)" -eq 2 ]' _ "$F/backups/quads/whoop"
rad() { "$PY" "$HERE/fixtures.py" radio "$S/radio.py" "$@"; }
cp "$W/my radio card/MODELS/model1.yml" "$W/good.yml"
"$PY" - "$W/my radio card/MODELS/model1.yml" <<'P'
import re, sys
p = sys.argv[1]; d = open(p, 'rb').read(); n = re.sub(rb' -\r\n   destCh: 1\r\n.*?(?= -\r\n   destCh: 2)', b'', d, count=1, flags=re.S); assert n != d; open(p, 'wb').write(n)
P
want 1 "LOOK AT THIS" "a model that lost a mix" rad status
want 1 "" "  and the card is no longer equal to the backup" rad check
cp "$W/good.yml" "$W/my radio card/MODELS/model1.yml"; want 0 "" "  put back, it is clean again" rad status
printf x >>"$W/my radio card/SOUNDS/en/hello.wav"; want 1 "hello.wav" "a sound of another size" rad status
echo other >"$W/my files/IMAGES/plane.png"; want 1 "plane.png" "a picture that did not arrive" rad check --files "$W/my files" --only IMAGES/plane.png
mv "$W/my radio card" "$W/away"; want 1 "No storage" "no radio connected" rad find; want 1 "" "  no backup then" rad take x; mv "$W/away" "$W/my radio card"
mkdir "$W/gone"; sed 's#github:betaflight/betaflight#github:betaflight/no-such-repository-here#' "$F/fleet.json" >"$W/gone/fleet.json"
want 1 "FAILED" "a repository that does not answer" "$PY" "$S/firmware.py" look --fleet "$W/gone"
want 1 "REFUSED" "an OSD line that the quad would refuse" uv run -q --script "$S/osd.py" whoop --cells 1 --scene flight --paste "$W/refused.txt" --out "$W/osd"
mkdir "$W/notes"; echo mine >"$W/notes/report.txt"
want 2 "not from this script" "a folder with a report of somebody else" uv run -q --script "$S/osd.py" whoop --cells 1 --scene flight --out "$W/notes"
want 0 mine "  which is still there" cat "$W/notes/report.txt"
text() { rm -rf "$T/plugins"; mkdir "$T/plugins"; cp -R "$SRC" "$T/plugins/fpv-toolkit"; "$PY" -c 'import sys
p, a, b = sys.argv[1:]; s = open(p).read(); assert a in s, "not found: " + a; open(p, "w").write(s.replace(a, b, 1))' "$T/plugins/fpv-toolkit/$2" "$3" "$4" && want 1 "$5" "$1" python3 "$REPO/tests/commands.py" check "$T/plugins/fpv-toolkit"; }
text "a text with an option that does not exist" skills/backup-radio/SKILL.md '--same-radio' '--equal-radio' "--equal-radio is not an option"
text "a text with a script that does not exist" skills/backup-quad/SKILL.md 'scripts/quad.py' 'scripts/quads.py' "no script quads.py"
text "two skills with one example phrase" skills/backup-quad/SKILL.md '"back up my quad"' '"back up my radio"' "is also an example in"
text "the number of a real controller" references/quad-restore.md '# Restore' '# 112233445566778899001122 Restore' "real controller"
text "a path of one computer" scripts/quad.py '"""Save' '"""/Users/someone Save' "a path of one computer"

echo "== afterwards"
want 0 "" "the plugin folder is unchanged" diff -r "$SRC" "$CLAUDE_PLUGIN_ROOT"
want 0 "" "no __pycache__ anywhere" bash -c '! find "$@" -name __pycache__ | grep .' _ "$REPO/plugins" "$REPO/tests" "$CLAUDE_PLUGIN_ROOT"
if [ -s "$T/failed" ]; then KEEP=1; echo "FAILED: $(wc -l <"$T/failed" | tr -d ' ') of the checks above"; exit 1; fi; echo "all passed in $SECONDS s"
