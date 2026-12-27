#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow>=11.3,<13"]
# ///
"""Draw a quad's Betaflight OSD as pictures, before you paste CLI lines into the quad.
  uv run -q --script osd.py QUAD --cells 6                      the quad's newest saved `diff all`, from fleet.json
  uv run -q --script osd.py QUAD --cells 6 --paste lines.txt    the same, beside what the lines would make of it
  uv run -q --script osd.py --diff FILE --option USE_OSD_HD --option USE_SERIALRX_CRSF    without a fleet file
It downloads the Betaflight source named in the diff, builds the firmware's own OSD code for this computer, flies a made-up
flight and saves one picture per scene, a sheet with all of them, and a report. It never talks to a flight controller.
Needs macOS with the Xcode command line tools (clang, git), curl, and Pillow (uv brings it). Tested with Betaflight 2026.6 and
2026.12, STM32 boards only.
Cache: $FPV_DATA/osd, or ~/.cache/fpv-toolkit/osd.
Exit code: 0 nothing found, 1 something to read in the report, 2 wrong use, a missing tool, or a quad it cannot draw."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True  # the plugin folder is read only
import fleet  # noqa: E402
import quad as backups  # noqa: E402
from fleet import stop  # noqa: E402

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "harness"
WORK = Path(os.environ.get("FPV_DATA") or "~/.cache/fpv-toolkit").expanduser().resolve() / "osd"
FIRMWARE_URL = "https://github.com/betaflight/betaflight.git"
BOARD_URL = "https://raw.githubusercontent.com/betaflight/config/{rev}/configs/{path}/config.h"
OPTIONS_URL = "https://build.betaflight.com/api/options/{version}"
FONT_REV = "9cdacafff0dbd5a3860afd13e2ddccb37c05007c"  # betaflight-configurator, 2026-11-24
FONT_URL = "https://raw.githubusercontent.com/betaflight/betaflight-configurator/{rev}/resources/osd/2/{name}.mcm"
FONTS = "betaflight bold clarity default digital extra_large impact impact_mini large vision".split()
TESTED = ("2026.6.", "2026.12.")

# The firmware files that run unchanged. Everything they call outside this list is faked in harness.c.
REAL = """osd/osd osd/osd_elements osd/osd_warnings io/displayport_msp drivers/display cli/settings drivers/buf_writer
pg/pg pg/pilot pg/stats pg/vcd pg/displayport_profiles pg/rx pg/motor msp/msp_box build/debug io/serial sensors/sensors
common/maths common/printf common/typeconversion common/time common/vector common/filter common/bitarray common/strtol
common/crc common/streambuf fc/runtime_config fc/rc_modes fc/rc_adjustments fc/controlrate_profile fc/stats
sensors/battery config/feature rx/rc_stats pg/gps pg/gps_rescue_multirotor pg/alt_hold_multirotor pg/pos_hold_multirotor""".split()

# Permanent ids from msp/msp_box.c, as used by the `aux` command.
MODE_IDS = {"ARM": 0, "ANGLE": 1, "HORIZON": 2, "BEEPER": 13, "AIRMODE": 28, "CRASHFLIP": 35, "CHIRP": 55}
MUST_WORK = ("ARM", "CRASHFLIP")  # without these a scene shows something else than its title says

# Cells the goggles use for their own icons (row, first column, last column) on a 53x20 grid. Measured on DJI Goggles 2:
# https://github.com/betaflight/betaflight/pull/15828
ZONES = {"dji": [(5, 44, 49), (6, 44, 49), (16, 36, 49), (18, 35, 48)]}

GLYPH_W, GLYPH_H = 12, 18
BLANK = (0, 32)
# drivers/osd_symbols.h codes, for the text version only; any other icon prints as *
ICONS = {0x01: "r", 0x04: "t", 0x06: "v", 0x07: "h", 0x7B: "q", 0x9A: "a", 0x9C: "m",
         0x60: "v", 0x64: ">", 0x68: "^", 0x6C: "<"}

NO_OPTIONS = """the build options of this firmware are not known, and they decide which OSD elements exist.
Type `options` in the quad's CLI: it prints numbers. Give each as --option NUMBER, or put them (or the names, like USE_OSD_HD)
into "build_options" of the quad in fleet.json."""


def sh(*cmd, cwd=None, why=""):
    try:
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except OSError as e:
        stop(f"cannot run {cmd[0]}: {e.strerror}")
    if r.returncode:
        stop((why + "\n" if why else "") + f"`{' '.join(map(str, cmd))}` failed:\n{r.stderr.strip()[-1500:]}")
    return r.stdout


def download(url, path, why):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.{os.getpid()}.part")
        sh("curl", "-sSfL", "--max-time", "60", url, "-o", part, why=why)
        part.replace(path)
    return path


# ---- the saved config ------------------------------------------------------------------------------------------------

def read_file(path):
    try:
        return fleet.decode(Path(path).read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
    except OSError as e:
        stop(f"cannot read {path}: {e.strerror}")


def read_cli(text):
    """Clean the lines as the quad's CLI does while you type: plain ASCII only, nothing after a #, no outer spaces."""
    lines = ("".join(c for c in line if 32 <= ord(c) <= 126).split("#")[0].strip() for line in text.split("\n"))  # splitlines() would also split at characters that the quad drops
    return [line for line in lines if line]


def newest_diff(f, quad_id):
    """(the newest saved `diff all` of this quad, what to say about it). Which files count, and which is the newest, is decided in quad.py."""
    backups.FLEET, folder = f, f.quad_dir(quad_id)
    ok, odd, _ = backups.saved()
    mine, notes = {}, []
    for i in ok:
        owner = f.controller(i["mcu_id"])
        if backups.folder_of(i) == quad_id and not (owner and owner[2]):
            mine.setdefault(i["mcu_id"], []).append(i)
    if backups.closed(odd, quad_id):
        stop(f"cannot read the folder {folder}")
    if not mine:
        stop(f"no saved `diff all` (YYYY-MM-DD-...txt) in {folder}. Save one first (backup-quad), or name a file with --diff")
    newest = {m: backups.newest(files) for m, files in mine.items()}
    if len(newest) > 1:
        note = lambda m: (f.controller(m) or ("", "not in the fleet file"))[1]
        stop(f"the backups of {quad_id} are from {len(newest)} controllers, so I can't tell which one you mean. Name the file with --diff:\n"
             + "\n".join(f"  {i['path']}\n      controller {m} ({note(m)})" for m, files in newest.items() for i in files)
             + "\nIf one of these boards is no longer in use, put it under \"retired\" in fleet.json (setup-fleet)")
    files = next(iter(newest.values()))
    if len(files) > 1:
        stop("these have the same date and number, so I can't tell which is the newest. Name one with --diff:\n" + "\n".join(f"  {i['path']}" for i in files))
    if backups.future(files[0]):
        notes.append("the date of the saved file is in the future, so a newer one may have been passed over")
    for i in odd:
        if backups.folder_of(i) == quad_id and backups.order(i) >= backups.order(files[0]):
            notes.append(f"passed over, not usable and perhaps newer: {i['path'].name}: {backups.fault(i)}")
    return files[0]["path"], notes


def firmware_of(text):
    """{version, commit, board, maker, rev} from the head of a `diff all`."""
    heads = set(re.findall(r"^# Betaflight / \S+ \(\w+\) (\S+) .*?(?:\(([0-9a-f]{7,})\).*)?$", text, re.M))
    if not heads:
        stop("no '# Betaflight / ...' version line: the file must be the output of `diff all` from Betaflight")
    if len(heads) > 1:
        stop("this file holds the output of more than one firmware: " + ", ".join(sorted(v for v, _ in heads)))
    version, commit = heads.pop()
    get = lambda pattern: (re.search(pattern, text, re.M) or [None, ""])[1]
    board, maker = get(r"^board_name (\S+)"), get(r"^manufacturer_id (\S+)")
    if not board:
        stop("no board_name line: the file must be the output of `diff all`")
    for x in (version, board, maker):
        if not re.match(r"[\w.+-]*\Z", x) or ".." in x:
            stop(f"strange name in the head of the diff: {x}")
    return {"version": version, "commit": commit, "board": board, "maker": maker, "rev": get(r"^# config rev: ([0-9a-f]+)")}


# ---- build -----------------------------------------------------------------------------------------------------------

def check_tools():
    if sys.platform != "darwin":
        stop("this script works on macOS only: the harness was built and tested nowhere else")
    if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode:
        stop("the Xcode command line tools are missing. Install them with: xcode-select --install")


def get_source(version):
    src = WORK / f"bf-{version}"
    if not src.exists():
        print(f"fetching Betaflight {version} (about 15 MB, once)", file=sys.stderr)
        WORK.mkdir(parents=True, exist_ok=True)
        part = Path(tempfile.mkdtemp(prefix="part-", dir=WORK))
        try:
            sh("git", "clone", "-q", "--depth", "1", "--branch", version, "--filter=blob:none", "--sparse", FIRMWARE_URL, part,
               why=f"cannot get Betaflight {version}. Only released versions have a tag; a nightly or home-made build can't be drawn")
            sh("git", "sparse-checkout", "set", "src/main", "src/platform/common", "src/platform/SIMULATOR",
               "src/platform/STM32/target", cwd=part)
            if not src.exists():
                part.rename(src)
        finally:
            shutil.rmtree(part, ignore_errors=True)
    if not (src / "src/platform/SIMULATOR").is_dir():
        stop(f"Betaflight {version} keeps its files in other places than this script knows. It was tested with 2026.6 and 2026.12")
    return src


def options_for(version, src, given):
    """Names for the numbers that the CLI's `options` prints, plus what the cloud build adds by itself."""
    names = set()
    known = None
    for o in map(str, given):
        if o.isdigit():
            if known is None:
                path = download(OPTIONS_URL.format(version=version), WORK / f"options-{version}.json", "cannot get the list of build options")
                try:
                    known = {str(x["key"]): x["value"] for group in json.loads(path.read_text()).values() for x in group if x.get("key")}
                except (ValueError, KeyError, TypeError, AttributeError):
                    path.unlink()
                    stop("the list of build options from build.betaflight.com is not what I expected. Give the names, like USE_OSD_HD")
            if o not in known:
                stop(f"build option {o} is not in the list for Betaflight {version}")
            o = known[o]
        if o == "CLOUD_BUILD":
            continue  # always set
        if not re.match(r"USE_[A-Z0-9_]+\Z", o):
            stop(f'"{o}" is no build option: give a name like USE_OSD_HD, or a number from the CLI\'s `options`')
        if subprocess.run(["git", "grep", "-qw", o, "--", "src/main"], cwd=src).returncode:
            stop(f"Betaflight {version} knows no build option {o}")
        names.add(o)
    if not names:
        stop(NO_OPTIONS)
    if not names & {"USE_OSD", "USE_OSD_HD", "USE_OSD_SD"}:
        stop("this firmware was built without a Betaflight OSD: neither USE_OSD_HD (digital) nor USE_OSD_SD (analog) is in its build options")
    if "USE_WING" in names:
        stop("USE_WING builds are not supported: the harness only knows multirotors")
    for family in ("USE_SERIALRX", "USE_TELEMETRY"):
        if any(n.startswith(family + "_") for n in names):
            names.add(family)
    for link in ("CRSF", "GHST"):  # both bring their own telemetry
        if f"USE_SERIALRX_{link}" in names:
            names |= {"USE_TELEMETRY", f"USE_TELEMETRY_{link}"}
    return sorted(names)


def get_board(src, fw):
    """The board's config.h without its pins, and the list of serial ports its chip has."""
    # the diff names the config commit in short form; the firmware tag pins the same one in full
    pinned = sh("git", "ls-tree", "HEAD", "src/config", cwd=src).split()
    rev = fw["rev"] or (pinned[2] if len(pinned) > 2 else "master")
    if len(pinned) > 2 and pinned[2].startswith(rev):
        rev = pinned[2]
    path = f"{fw['maker']}/{fw['board']}" if fw["maker"] else fw["board"]
    full = download(BOARD_URL.format(rev=rev, path=path), WORK / f"board-{path.replace('/', '-')}-{rev[:7]}.h",
                    f"cannot get the description of board {path} from the betaflight/config project").read_text()
    keep = re.findall(r"^#define (?:USE_|DEFAULT_|\w+_UART\b|SERIALRX_PROVIDER).*", full, re.M)
    chip = re.search(r"#define FC_TARGET_MCU\s+(\w+)", full)
    target = src / f"src/platform/STM32/target/{chip[1] if chip else '?'}/target.h"
    if not target.exists():
        stop(f"{fw['board']} has a {chip[1] if chip else 'nameless'} chip: only STM32 boards are supported")
    ports = re.findall(r"^#define USE_(?:UART\d+|LPUART\d|VCP)\b", target.read_text(), re.M)
    return "#pragma once\n" + "\n".join(keep) + "\n", "#pragma once\n" + "\n".join(ports) + "\n"


def build(fw, src, options):
    config, ports = get_board(src, fw)
    ours = sorted(HARNESS.glob("*.[ch]"))
    key = hashlib.sha256("\0".join([fw["version"], config, ports, *options, *REAL, *(f.read_text() for f in ours)]).encode())
    done = WORK / f"build-{key.hexdigest()[:16]}"
    if (done / "osd").exists():
        return done / "osd"
    print(f"building the OSD of Betaflight {fw['version']} for {fw['board']}", file=sys.stderr)
    out = Path(tempfile.mkdtemp(prefix="part-", dir=WORK))
    try:
        (out / "config.h").write_text(config)
        (out / "chip_ports.h").write_text(ports)
        includes = [out, HARNESS, src / "src/main", src / "src/platform/SIMULATOR/include", src / "src/platform/SIMULATOR",
                    src / "src/platform/common"]
        flags = ["-std=gnu17", "-O1", "-w", "-DCLOUD_BUILD", "-DUSE_CONFIG", *(f"-D{o}" for o in options),
                 *(x for i in includes for x in ("-I", str(i)))]
        files = [src / "src/main" / f"{r}.c" for r in REAL] + [f for f in ours if f.suffix == ".c"]
        missing = [f.name for f in files if not f.exists()]
        if missing:
            stop(f"Betaflight {fw['version']} has no {', '.join(missing)}. This script was tested with 2026.6 and 2026.12")

        def compile_one(f):
            obj = out / (re.sub(r"\W", "_", "/".join(f.parts[-3:])) + ".o")
            r = subprocess.run(["clang", "-c", *flags, str(f), "-o", str(obj)], capture_output=True, text=True)
            return obj, f, r.returncode, r.stderr

        with ThreadPoolExecutor(8) as pool:
            objects = list(pool.map(compile_one, files))
        hint = "See osd-how-it-works.md in the plugin's references, 'A new firmware version'."
        for _, f, code, err in objects:
            if code:
                stop(f"{f.name} of Betaflight {fw['version']} does not compile in the harness:\n{err[:2000]}\n{hint}")
        r = subprocess.run(["clang", "-Wl,-dead_strip", *(str(o) for o, *_ in objects), "-o", str(out / "osd")], capture_output=True, text=True)
        if r.returncode:
            names = sorted(set(re.findall(r'^  "_(\S+)", referenced', r.stderr, re.M)))
            stop("this firmware can't be drawn: its build options bring in parts that the harness has no stand-in for.\n"
                 f"Missing: {', '.join(names) or r.stderr[-1500:]}\nBuild options: {', '.join(options)}\n{hint}")
        for o, *_ in objects:
            o.unlink()
        if not (done / "osd").exists():
            shutil.rmtree(done, ignore_errors=True)
            out.rename(done)
        return done / "osd"
    finally:
        shutil.rmtree(out, ignore_errors=True)


# ---- running scenes --------------------------------------------------------------------------------------------------

class Config:
    """A quad's saved config plus, optionally, pasted lines."""

    def __init__(self, exe, lines, rf_mode=0, cells=1, hold=None, setup=()):
        self.exe, self.lines, self.cells, self.hold, self.state = exe, lines, cells, hold or {}, {}
        self.head = [f"set rf_mode {rf_mode}", *setup]
        out = self.talk([*("cli " + l for l in lines), "layout"])
        self.answers = [d for d in out if "cli" in d]
        self.layout = next(d["layout"] for d in out if "layout" in d)
        self.aux = {}  # slot -> (mode, channel, from, to), as the CLI understood it
        for d in self.answers:
            m = re.match(r"aux (\d+) (\d+) (\d+) (\d+) (\d+)", d["cli"])
            if m:
                self.aux[int(m[1])] = tuple(int(x) for x in m.groups()[1:])

    def talk(self, commands):
        try:
            r = subprocess.run([str(self.exe)], input="\n".join(commands) + "\n", capture_output=True, text=True, errors="replace", timeout=120)
        except subprocess.TimeoutExpired:
            stop("the simulated quad hangs: no answer for two minutes")
        if r.returncode:
            stop(f"the simulated quad stopped (code {r.returncode}): {r.stderr.strip()}")
        return [json.loads(l) for l in r.stdout.splitlines()]

    def has(self, mode):
        return any(r[0] == MODE_IDS[mode] and r[3] > r[2] for r in self.aux.values())

    def switch(self, mode, on, aux):
        """Move the switch that this quad uses for a mode, touching as few other modes as possible."""
        ranges = [r for r in self.aux.values() if r[0] == MODE_IDS[mode] and r[3] > r[2]]
        if not ranges:
            return on == 0  # no switch for it on this quad
        channel = ranges[0][1]
        mine = [(r[2], r[3]) for r in ranges if r[1] == channel]
        others = [(r[2], r[3]) for r in self.aux.values() if r[1] == channel and r[0] != MODE_IDS[mode]]
        hit = lambda us, rs: sum(a <= us < b for a, b in rs)
        spots = (1000, 1500, 2000, 1200, 1350, 1650, 1800, *((a + b) // 2 for a, b in mine))
        fits = [us for us in spots if bool(hit(us, mine)) == bool(on)]
        if not fits:
            return False
        aux[channel + 1] = min(fits, key=lambda us: hit(us, others))
        return True

    def commands(self, steps, macros, aux, wanted, notes, last=True):
        """The harness commands for the steps. The switches held with --aux move just before the last `run`."""
        for n, step in enumerate(steps):
            if isinstance(step, str):
                yield from self.commands(macros[step], macros, aux, wanted, notes, last and n == len(steps) - 1)
                continue
            for kind, value in step.items():
                if kind == "set":
                    # the scenes are written for one cell; a bigger pack has more volts and flies a bigger quad
                    value = {k: round(v * self.cells, 4) if k in ("volts", "amps", "mah") else v for k, v in value.items()}
                    self.state.update(value)
                    yield from (f"set {k} {v}" for k, v in value.items())
                elif kind == "mode":
                    for mode, on in value.items():
                        if self.switch(mode, on, aux):
                            wanted[MODE_IDS[mode]] = on
                        else:
                            notes.add(("! " if mode in MUST_WORK else "") + f"this quad has no switch position for {mode} {'on' if on else 'off'}")
                elif kind == "aux":
                    aux.update({int(k): v for k, v in value.items()})
                elif kind == "stick":  # -1..1, right and forward positive
                    yield from (f"chan {('roll', 'pitch', 'yaw').index(k)} {1500 + 500 * v}" for k, v in value.items())
                elif kind == "thr":
                    yield f"thr {value}"
                elif kind == "run":
                    if last and n == len(steps) - 1:
                        aux.update(self.hold)
                    yield from (f"chan {3 + n} {us}" for n, us in aux.items())  # AUX1 is channel 4, counting from 0
                    yield f"run {value}"
                    yield from (f"expect {i} {on}" for i, on in wanted.items())
                    wanted.clear()
                else:
                    stop(f"unknown step {kind} in the scenes file")

    def play(self, scene, macros, only=None, sweep=()):
        """sweep: extra (roll, pitch) pairs to hold for a moment while the picture is watched."""
        self.state, notes = {}, set()
        steps = list(self.commands(scene["steps"], macros, {}, {}, notes))
        head = ["cli " + l for l in self.lines] + ([f"only {only}"] if only is not None else [])
        tilts = [c for roll, pitch in sweep for c in (f"set roll {roll}", f"set pitch {pitch}", "run 0.1", "grab 0.1")]
        out = self.talk([*head, *self.head, *steps, f"grab {scene.get('grab', 1.1)}", *tilts])
        notes.update("! " + d["note"] for d in out if "note" in d)
        return Screen([d for d in out if "frame" in d], dict(self.state), notes)


class Screen:
    """What the goggles hold after a scene: the fullest frame, and which of its cells blink."""

    def __init__(self, frames, state, notes):
        self.state, self.notes = state, notes
        if not frames:
            stop("the OSD sent no picture")
        pairs = [[[int(row[i:i + 4], 16) for i in range(0, len(row), 4)] for row in f["rows"]] for f in frames]
        grids = [[[v >> 8 for v in row] for row in g] for g in pairs]
        best = max(range(len(grids)), key=lambda i: sum(c not in BLANK for row in grids[i] for c in row))
        self.grid = grids[best]
        # text blinks by going blank, or, with displayport_msp_use_device_blink, by a mark (0x40) sent along with it
        self.blink = {(r, c) for g in grids for r, row in enumerate(g) for c, ch in enumerate(row)
                      if ch in BLANK and self.grid[r][c] not in BLANK}
        self.blink |= {(r, c) for r, row in enumerate(pairs[best]) for c, v in enumerate(row) if v & 0x40 and v >> 8 not in BLANK}
        self.used = {(r, c) for g in grids for r, row in enumerate(g) for c, ch in enumerate(row) if ch}
        self.ink = {(r, c) for g in grids for r, row in enumerate(g) for c, ch in enumerate(row) if ch not in BLANK}
        self.clipped = max(f["clipped"] for f in frames)
        seconds = (frames[-1]["frame"] - frames[0]["frame"]) / 1e6
        self.bytes_per_s = sum(f["bytes"] for f in frames[1:]) / seconds if seconds else 0

    def text(self):
        return ["".join(chr(c) if 32 <= c < 127 and c not in ICONS else " " if c == 0 else ICONS.get(c, "*") for c in row).rstrip()
                for row in self.grid]


# ---- pictures --------------------------------------------------------------------------------------------------------

def pillow():
    """Pillow is only needed for the pictures, so --help and the tests run without it."""
    global Image, ImageDraw, ImageFont, backdrop
    try:
        from PIL import Image, ImageDraw, ImageFont
        import backdrop
    except ImportError:
        stop(f"Pillow is missing. Run it with uv, which brings Pillow along: uv run -q --script \"{Path(__file__).resolve()}\" ...\n"
             "uv is at https://docs.astral.sh/uv/. Or install Pillow for this Python yourself.")


def load_font(name):
    path = download(FONT_URL.format(rev=FONT_REV, name=name), WORK / f"font-{name}-{FONT_REV[:7]}.mcm", f"cannot get the font {name}")
    bits = path.read_text().split()[1:]
    glyphs = []
    for g in range(256):
        img = Image.new("RGBA", (GLYPH_W, GLYPH_H))
        rows = "".join(bits[g * 64:g * 64 + 54])
        for i in range(GLYPH_W * GLYPH_H):
            pair = rows[2 * i:2 * i + 2]
            if pair in ("00", "10"):
                v = 255 if pair == "10" else 0
                img.putpixel((i % GLYPH_W, i // GLYPH_W), (v, v, v, 255))
        glyphs.append(img)
    return glyphs


def plain_backdrop(size, state):
    """A grey sky and floor, tilted like the quad."""
    w, h = size
    img = Image.new("RGB", size, (112, 128, 142))
    roll, pitch = math.radians(state.get("roll", 0)), state.get("pitch", 0)
    down = (math.sin(roll), math.cos(roll))
    along = (down[1], -down[0])
    far, per_degree = 3 * w, h / 90
    cx, cy = w / 2 - down[0] * pitch * per_degree, h / 2 - down[1] * pitch * per_degree
    a = (cx - along[0] * far, cy - along[1] * far)
    b = (cx + along[0] * far, cy + along[1] * far)
    ImageDraw.Draw(img).polygon([a, b, (b[0] + down[0] * far, b[1] + down[1] * far), (a[0] + down[0] * far, a[1] + down[1] * far)],
                                fill=(84, 88, 80))
    return img


def ui_font(size):
    path = "/System/Library/Fonts/Helvetica.ttc"
    return ImageFont.truetype(path, size) if Path(path).exists() else ImageFont.load_default(size)


def draw(screen, glyphs, scale, zones=(), plain=False):
    rows, cols = len(screen.grid), len(screen.grid[0])
    cw, ch = GLYPH_W * scale, GLYPH_H * scale
    # the OSD is as tall as the picture: 16:9 for digital, 4:3 for the 30 columns of analog video
    h = rows * ch
    w = max(cols * cw, round(h * (4 / 3 if cols <= 30 else 16 / 9)))
    left = (w - cols * cw) // 2
    img = (plain_backdrop if plain else backdrop.backdrop)((w, h), screen.state)
    if zones:
        shade = ImageDraw.Draw(img, "RGBA")
        for r, c0, c1 in zones:
            shade.rectangle([left + c0 * cw, r * ch, left + (c1 + 1) * cw - 1, (r + 1) * ch - 1], fill=(255, 176, 32, 90))
    big = {}
    for r, row in enumerate(screen.grid):
        for c, code in enumerate(row):
            if code not in BLANK:
                if code not in big:
                    big[code] = glyphs[code].resize((cw, ch), Image.NEAREST)
                img.paste(big[code], (left + c * cw, r * ch), big[code])
    return img


def sheet(title, warning, columns, rows, footer, glyphs, zones, plain=False):
    """columns: names. rows: [(scene title, [Screen, ...], [caption, ...])]"""
    scale, pad = 2, 28
    tiles = [[draw(s, glyphs, scale, zones, plain) for s in screens] for _, screens, _ in rows]
    tw, th = (max(t.size[i] for row in tiles for t in row) for i in (0, 1))
    big, mid, small = ui_font(44), ui_font(32), ui_font(24)
    width = max(pad + len(columns) * (tw + pad), 1000)
    foot, warn = textwrap.wrap(footer, int(width / 12.5)), textwrap.wrap(warning, int(width / 17))
    top = 110 + (40 * len(warn) + 10 if warn else 0)
    height = top + sum(th + 104 for _ in rows) + 34 * len(foot) + pad
    img = Image.new("RGB", (width, height), (24, 26, 29))
    d = ImageDraw.Draw(img)
    d.text((pad, 34), title, font=big, fill=(240, 240, 240))
    for i, line in enumerate(warn):
        d.text((pad, 98 + 40 * i), line, font=mid, fill=(255, 110, 96))
    y = top
    for (name, _, captions), row in zip(rows, tiles):
        for i, tile in enumerate(row):
            x = pad + i * (tw + pad)
            d.text((x, y), f"{name}: {columns[i]}" if len(columns) > 1 else name, font=mid, fill=(240, 240, 240))
            d.text((x, y + 40), captions[i], font=small, fill=(255, 196, 92))
            img.paste(tile, (x, y + 74))
        y += th + 104
    for i, line in enumerate(foot):
        d.text((pad, y + i * 34), line, font=small, fill=(170, 174, 180))
    return img


# ---- checks ----------------------------------------------------------------------------------------------------------

def runs(cells):
    """{(row, col)} -> 'row 16, columns 36-49' style text."""
    parts = []
    for r in sorted({r for r, _ in cells}):
        cs = sorted(c for rr, c in cells if rr == r)
        start = prev = cs[0]
        for c in [*cs[1:], None]:
            if c is None or c != prev + 1:
                parts.append(f"row {r}, column {start}" if start == prev else f"row {r}, columns {start}-{prev}")
                start = c
            prev = c
    return "; ".join(parts)


def blink_text(screen):
    words = []
    for r in sorted({r for r, _ in screen.blink}):
        last = None
        for c in sorted(c for rr, c in screen.blink if rr == r):
            code = screen.grid[r][c]
            unit = {0x06: "V", 0x9A: "A"}.get(code, "" if code in ICONS or not 32 < code < 127 else chr(code))
            if last is None or c > last + 2:
                words.append("")
            elif c == last + 2:
                words[-1] += " "
            words[-1] += unit
            last = c
    return [w.strip() for w in words if w.strip()]


def check_cells(config, scene, macros, seen, zones=()):
    """Draw each visible element alone, so overlaps and hidden text show up even when the final picture looks fine."""
    found, alone = [], {}
    full = config.play(scene, macros)
    own = config.play(scene, macros, only=-1).ink  # what Betaflight writes without any element, such as the pre-arm page of USE_RACE_PRO
    if own:
        found.append(f"Betaflight writes a text of its own here; whether it hides an element was not checked: {runs(own)}")
    for i, (name, *_, profiles) in enumerate(config.layout["elements"]):
        if profiles:
            # the horizon moves, so look at it at every tilt up to its stops
            sweep = [(r, p) for r in (-90, -30, -15, 0, 15, 30, 90) for p in (-60, -14, -7, 0, 7, 14, 60)] if name == "ah" else ()
            s = config.play(scene, macros, only=i, sweep=sweep)
            s.ink -= own
            if s.used:
                alone[name] = s
            if s.ink:
                seen.add(name)
            if s.clipped:
                found.append(f"{name}: {s.clipped} characters fall off the right or bottom edge (at the right edge, DJI goggles put them at the start of the next row; an analog OSD drops them)")
    names = sorted(alone)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            both = alone[a].ink & alone[b].ink
            if both:
                crosses = " at some tilt" if "ah" in (a, b) else ""
                found.append(f"{a} and {b} overlap{crosses}: {runs(both)}")
    for a in names:
        lost = {(r, c) for r, c in alone[a].ink - alone[a].blink if alone[a].grid[r][c] not in BLANK and full.grid[r][c] in BLANK} if a != "ah" else set()
        if lost:
            found.append(f"part of {a} is wiped out by another element's empty padding: {runs(lost)}")
    zone = {(r, c) for r, c0, c1 in zones for c in range(c0, c1 + 1)}
    for name in names:
        if alone[name].ink & zone:
            found.append(f"{name} sits where the goggles may draw their own icons: {runs(alone[name].ink & zone)} (measured on Goggles 2)")
    return found


def verdict(line, reply, commands, settings):
    """(state, answer): how the quad takes one CLI line. `batch` and `save` are judge_paste's job.
    'ok', 'bad' (the quad answers ERROR), 'misread' (no error, but something else than the line says), 'unchecked', 'absent' (not in this build)."""
    answer = " ".join(reply["cli"].replace("#", "").split())
    word = re.match(r"\w*", line)[0].lower()
    if word not in commands:
        return "bad", "UNKNOWN COMMAND"
    name = re.match(r"set\s+(\w+)", line, re.I)
    if "INVALID NAME" in answer and name and name[1].lower() in settings:
        return "unchecked", answer  # exists in Betaflight, but not in this build
    if "ERROR" in answer:
        return "bad", answer
    given, got = line.lower().split(), answer.split()
    if len(given) == 1 and word in ("aux", "adjrange", "feature", "profile", "rateprofile", "battery_profile"):
        return "misread", "nothing given: this line changes nothing"  # it only prints what is there
    if word == "set" and "=" not in line:  # cli.c cliSet(): prints every setting with this text in its name
        asked = line[3:].strip().lower()
        if asked not in ("", "*") and not any(asked in s for s in settings):
            return "bad", f"INVALID NAME: {asked}"
        return "misread", "no value: this line changes nothing"
    if word == "feature" and got and given[1].lstrip("-") != got[-1].lower():  # cli.c cliFeature() takes the first name that starts like this
        return "misread", f"the quad would read this as: feature {'-' * given[1].startswith('-')}{got[-1]}" if len(got) == 2 else "this line changes nothing"
    if re.match(r"feature\s+[^-]", line, re.I) and answer.startswith("Unavailable"):
        return "absent", answer  # no error for the quad, and no effect
    if not reply["handled"]:
        return "unchecked", answer
    took = re.match(r"(\w+) set to (.*)", answer)
    if took and not same_value(line.split("=", 1)[-1], took[2]):
        return "misread", f"the quad would read this as: set {took[1]} = {took[2]}"
    if re.match(r"(aux|adjrange|profile|rateprofile|battery_profile) ", answer):  # atoi() again: `profile x` is profile 0
        if given + ["0"] * (len(got) - len(given)) != got:  # the last ones may be left out, and are 0 then
            return "misread", f"the quad would read this as: {answer}"
    return "ok", answer


def same_value(given, got):
    """Did the quad take the value that was written? cli.c reads numbers with atoi(): "" and "x" are 0, "12x" is 12."""
    given, got = " ".join(given.split()).lower(), got.strip().lower()
    if given == got or not re.fullmatch(r"-?\d+(,-?\d+)*", got):
        return True  # a word that the quad did not know would have been an error
    numbers = [n.strip() for n in given.split(",")]
    return all(re.fullmatch(r"[+-]?\d+", n) for n in numbers) and [int(n) for n in numbers] == [int(n) for n in got.split(",")]


def cli_words(src):
    """The commands and the names of the settings that this firmware can have, whatever its build options."""
    main = src / "src/main"
    table, params = (main / "cli/settings.c").read_text(), (main / "fc/parameter_names.h").read_text()
    names = re.findall(r'^\s*\{\s*"(\w+)"', table, re.M) + re.findall(r'^#define PARAM_NAME_\w+\s+"(\w+)"', params, re.M)
    return re.findall(r'CLI_COMMAND_DEF\("([^"]+)"', (main / "cli/cli.c").read_text()), set(names)


def judge_paste(lines, answers, commands, settings):
    """Sort the pasted lines as the quad would: [(line, a state of verdict() or 'unreached', answer)], and what `save` does ('' if all is well)."""
    result, batch, broken, saved, refused, stored = [], False, False, False, False, False
    for line, reply in zip(lines, answers):
        if saved:
            result.append((line, "unreached", ""))
            continue
        word = re.match(r"\w*", line)[0].lower()
        if word == "batch":
            state = "ok" if re.match(r"batch\s+(start|end)", line, re.I) else "bad"
            answer = "" if state == "ok" else "Invalid option"
        elif word in ("save", "exit"):
            state, answer = "ok", ""
        else:
            state, answer = verdict(line, reply, commands, settings)
        # cli.c cliBatch() and tryPrepareSave(): an error inside a batch blocks the next `save`, once
        if state == "bad":
            broken = broken or batch
        elif word == "batch":
            batch, broken = bool(re.match(r"batch\s+start", line, re.I)), broken and batch
        elif word == "save":
            if batch and broken:
                refused, batch, broken = True, False, False
            else:
                saved = stored = True
        elif word == "exit":
            saved = refused = True
        result.append((line, state, answer))
    wrong = {s for _, s, _ in result} & {"bad", "misread"}
    if stored and "bad" in wrong:
        outcome = ("The first `save` is refused, but a later one WOULD save the other lines. Keep only one `save`" if refused else
                   "The quad WOULD save the other lines. Put `batch start` first, and no `batch end`: then one refused line stops the `save`")
    elif stored:
        outcome = "The quad WOULD save this paste, with the wrong lines in it" if wrong else ""
    elif refused:
        outcome = "The quad would NOT save this paste"
    else:
        outcome = "The paste has no `save`, so it is gone after a restart"
    return result, outcome


def judge_diff(lines, answers, commands, settings):
    """Lines of the saved file about the screen that this build does not take. Then the pictures lack something."""
    r = []
    for line, reply in zip(lines, answers):
        state, answer = verdict(line, reply, commands, settings)
        if state in ("bad", "misread") and answer != "UNKNOWN COMMAND":
            r.append(f"{line}  ->  {answer}")
        elif state == "absent":
            r.append(f"{line}  ->  not in this build: are the build options complete?")
        elif state == "unchecked" and "INVALID NAME" in answer and re.match(r"set (osd|vcd|displayport)_", line):
            r.append(f"{line}  ->  not in this build: are the build options complete?")
    return r


def layout_table(config):
    rows = ["element                  row  column  OSD profiles  value"]
    for name, x, y, profiles in config.layout["elements"]:
        if profiles:
            value = profiles << 11 | y << 5 | x & 31 | (x & 32) << 5
            rows.append(f"{name:<24} {y:>3}  {x:>6}  {' '.join(str(p + 1) if profiles >> p & 1 else '-' for p in range(3)):<12}  {value:>5}")
    return rows


def switch_table(config, src):
    """What each AUX channel of this quad does, so that --aux can be chosen without knowing its radio."""
    names = {int(i): n for n, i in re.findall(r'^\s*\{ \.boxId = \w+, \.boxName = "([^"]+)", \.permanentId = (\d+)', (src / "src/main/msp/msp_box.c").read_text(), re.M)}
    rows = [f"AUX{ch + 1:<3} {a}-{b}  {names.get(mode, f'mode {mode}')}" for mode, ch, a, b in config.aux.values() if b > a]
    for d in config.answers:
        m = re.match(r"adjrange \d+ \d+ (\d+) (\d+) (\d+) (\d+) (\d+)", d["cli"])
        if m and int(m[3]) > int(m[2]):
            rows.append(f"AUX{int(m[1]) + 1:<3} {m[2]}-{m[3]}  adjustment {m[4]}, set by AUX{int(m[5]) + 1}")
    return sorted(set(rows), key=lambda r: (int(re.match(r"AUX(\d+)", r)[1]), r))


# ---- main ------------------------------------------------------------------------------------------------------------

def read_scenes(extra):
    book = json.loads((HERE / "scenes.json").read_text())
    if extra:
        try:
            more = json.loads(read_file(extra))
            for part in ("macros", "scenes"):
                book[part].update(more.get(part, {}))
            for name, s in book["scenes"].items():
                if not re.match(r"[\w-]+\Z", name) or not s["title"] or not isinstance(s["steps"], list):
                    raise ValueError(f'scene "{name}" needs a plain name, a "title" and a list of "steps"')
                if any(isinstance(x, str) and x not in book["macros"] for x in s["steps"]):
                    raise ValueError(f'scene "{name}" uses a macro that does not exist')
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            stop(f"mistake in {extra}: {e}")
    return book


def aux_value(text):
    m = re.match(r"(?:AUX)?(\d+)=(\d+)\Z", text, re.I)
    if not m or not 1 <= int(m[1]) <= 14 or not 750 <= int(m[2]) <= 2250:
        raise argparse.ArgumentTypeError(f'"{text}" is not N=MICROSECONDS, like 5=1500 for AUX5 in the middle')
    return int(m[1]), int(m[2])


def grid_size(text):
    m = re.match(r"(\d+)x(\d+)\Z", text)
    if not m or not 30 <= int(m[1]) <= 63 or not 13 <= int(m[2]) <= 31:
        raise argparse.ArgumentTypeError(f'"{text}" is not COLUMNSxROWS, from 30x13 to 63x31')
    return int(m[1]), int(m[2])


def cell_count(text):
    if not text.isdigit() or not 1 <= int(text) <= 14:
        raise argparse.ArgumentTypeError("the number of battery cells is 1 to 14")
    return int(text)


def arguments(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("quad", nargs="?", help="quad id in fleet.json; may be left out if there is only one")
    ap.add_argument("--fleet", help="fleet.json or its folder")
    ap.add_argument("--diff", type=Path, help="another `diff all`. Without QUAD and --fleet no fleet file is needed")
    ap.add_argument("--option", action="append", default=[], help="a build option of the firmware, name or number; repeat. Replaces build_options of the fleet file")
    ap.add_argument("--rf-mode", type=int, help="the number that ELRS shows before the link quality; default: rf_mode of the fleet file, or 0")
    ap.add_argument("--cells", type=cell_count, help="battery cells in series: the made-up volts, amps and mAh are multiplied by it")
    ap.add_argument("--paste", help="file with the CLI lines you plan to paste, or - for standard input")
    ap.add_argument("--scene", action="append", help="repeat for more, or `all`")
    ap.add_argument("--scenes", help="a file with more scenes, in the form of the plugin's scenes.json")
    ap.add_argument("--aux", action="append", type=aux_value, default=[], metavar="N=US", help="hold AUX channel N at this value at the end of every scene, for example 5=1500; repeat")
    ap.add_argument("--zones", choices=ZONES, help="check and shade the cells where these goggles draw their own icons (53x20 grid only)")
    ap.add_argument("--grid", type=grid_size, help="columns x rows of digital goggles, like 50x18; a `diff all` does not name it. Default: 53x20, as in Betaflight")
    ap.add_argument("--camera", choices=("pal", "ntsc"), help="analog video on AUTO: the camera decides between 16 rows (pal) and 13 (ntsc)")
    ap.add_argument("--font", choices=FONTS, default="betaflight", metavar="NAME", help="Betaflight app font: " + ", ".join(FONTS))
    ap.add_argument("--plain", action="store_true", help="a grey background instead of the meadow")
    ap.add_argument("--out", type=Path, help="folder for the pictures; pictures and the report of the same names from an earlier run are replaced. Default: a new temporary folder")
    return ap.parse_args(argv)


def main(argv=None):
    args = arguments(argv)
    book = read_scenes(args.scenes)
    names = args.scene or book["default"]
    if "all" in names:
        names = list(book["scenes"])
    unknown = [n for n in names if n not in book["scenes"]]
    if unknown:
        stop(f"no scene {', '.join(unknown)}. There: {', '.join(book['scenes'])}")

    problems = {}  # text -> scenes
    problem = lambda text, scene="": problems.setdefault(text, []).append(scene)

    if args.quad or args.fleet or not args.diff:
        f = fleet.load(args.fleet)
        quad_id, quad = f.quad(args.quad)
        diff_path, notes = (args.diff, []) if args.diff else newest_diff(f, quad_id)
        for n in notes:
            problem(n)
    else:
        f, quad_id, quad, diff_path = None, None, {}, args.diff
    diff_text = read_file(diff_path)
    info = backups.parse(diff_path, diff_text.encode())
    for p in backups.problems(info):  # a damaged file still draws, but without what is missing
        problem(f"the saved file: {p}")
    mcu, owner = info.get("mcu_id", ""), None
    if f and fleet.MCU.match(mcu):
        owner = f.controller(mcu)
        if owner and owner[2]:
            problem("this diff is from a RETIRED controller of the fleet file")
        elif owner and owner[0] != quad_id:
            problem(f"this diff is from the controller of quad {owner[0]}, not {quad_id}")
        elif not owner and quad.get("controllers"):
            problem(f"the controller of this diff is not in the fleet file for quad {quad_id}")
    # the saved file's own batch and save lines are about restoring it, not about this run
    diff_lines = [l for l in read_cli(diff_text) if not re.match(r"(batch|save)\b", l)]
    paste_lines = read_cli(sys.stdin.read() if args.paste == "-" else read_file(args.paste)) if args.paste else []
    if args.paste and not paste_lines:
        stop("the paste has no CLI lines in it")
    for line in paste_lines:
        if re.match(r"defaults\b", line, re.I):
            stop(f"the paste has the line `{line}`. It makes the quad forget ALL settings" + ("" if "nosave" in line.lower() else ", and without `nosave` it saves that and restarts at once")
                 + ". That does not belong in a block of OSD lines. To see a whole `diff all`, give it with --diff")
    fw = firmware_of(diff_text)
    version = fw["version"]
    given = args.option or quad.get("build_options", [])
    if not given:
        stop(NO_OPTIONS)
    rf_mode = args.rf_mode if args.rf_mode is not None else quad.get("rf_mode") or 0
    forced = [int(n) for n in re.findall(r"^set force_battery_cell_count = (\d+)", "\n".join(diff_lines), re.M) if int(n)]
    cells = args.cells or (forced[-1] if forced else 1)
    if not args.cells and not forced:
        problem("the number of battery cells is not known, so this is a 1-cell pack; numbers of a bigger pack are wider. Give --cells")

    pillow()
    check_tools()
    src = get_source(version)
    if not version.startswith(TESTED):
        problem(f"Betaflight {version} was never tested with this script, only 2026.6 and 2026.12")
    head = sh("git", "rev-parse", "HEAD", cwd=src).strip()
    if fw["commit"] and not head.startswith(fw["commit"]):
        problem(f"the quad's firmware was built from commit {fw['commit']}, the release {version} is {head[:9]}: the pictures show the release")
    options = options_for(version, src, given)
    exe = build(fw, src, options)
    glyphs = load_font(args.font)
    commands, settings = cli_words(src)

    title = f"{quad.get('name') or fw['board']}, Betaflight {version}"
    setup = (["camera pal"] if args.camera == "pal" else []) + (["canvas {} {}".format(*args.grid)] if args.grid else [])
    make = lambda lines: Config(exe, lines, rf_mode, cells, dict(args.aux), setup)
    configs, warning = [("now", make(diff_lines))], ""
    report = [f"{title}, {fw['board']}", f"config: {diff_path.name}" + (f" (controller: {owner[1]})" if owner else ""),  # no folder and no mcu_id: the report may be shared
              f"made-up battery: {cells} cell" + "s" * (cells > 1) + (f"; held: {', '.join(f'AUX{n} at {us}' for n, us in args.aux)}" if args.aux else ""),
              "in the text screens small letters and * are icons: v volts, a amps, h mAh, m minutes, t throttle, r RSSI, q link quality; a lone ^ v < > is the turtle arrow"]
    for line in judge_diff(diff_lines, configs[0][1].answers, commands, settings):
        problem(f"a line of the saved file was not taken: {line}")
    if paste_lines:
        tried = make(diff_lines + paste_lines)
        judged, outcome = judge_paste(paste_lines, tried.answers[len(diff_lines):], commands, settings)
        count = lambda state: sum(s == state for _, s, _ in judged)
        report.append(f"paste: {count('ok')} of {len(judged)} lines accepted")
        report += [f"  REFUSED  {line}  ->  {answer}" for line, s, answer in judged if s == "bad"]
        report += [f"  WRONG, but the quad gives no error  {line}  ->  {answer}" for line, s, answer in judged if s == "misread"]
        report += [f"  no effect, this firmware was built without it: {line}" for line, s, _ in judged if s == "absent"]
        report += [f"  not checked here: {line}" for line, s, _ in judged if s == "unchecked"]
        report += [f"  never reached, the quad restarts first: {line}" for line, s, _ in judged if s == "unreached"]
        if outcome:
            report.append(f"  {outcome}.")
        if count("bad") or count("misread"):
            warning = f"{count('bad')} line(s) refused, {count('misread')} read as something else. {outcome}. See the report."
        if len(judged) > count("ok") or outcome:
            problem("the paste is not clean, see the top of the report")
        applied = [line for line, s, _ in judged if s != "unreached"]
        configs.append(("with the paste", make(diff_lines + applied)))
        before, after = ({n for n, *_, p in c.layout["elements"] if p} for _, c in configs)
        if before - after:
            report.append(f"  switched off by the paste: {', '.join(sorted(before - after))}")
        if after - before:
            report.append(f"  switched on by the paste: {', '.join(sorted(after - before))}")
    for which, c in configs:
        if not c.layout["osd"]:
            stop(f"the OSD feature is off in this config ({which}), so the goggles would show nothing from Betaflight")
    label, last = configs[-1]
    hd, sd = ("USE_OSD_HD" in options, "USE_OSD_SD" in options)  # io/displayport_msp.c: a build with one of them forces it
    analog = sd and not hd or sd == hd and last.layout["video"] != 3  # drivers/osd.h VIDEO_SYSTEM_HD
    if analog and last.layout["video"] == 0 and not args.camera:
        problem("the video system is AUTO, so the camera decides how many rows there are. This is 13 rows (NTSC); look at --camera pal too")
    if not analog and args.camera:
        stop("--camera is for analog video; this quad has a digital OSD")
    if analog and args.grid:
        stop("--grid is for digital goggles; analog video always has 30 columns")
    if not analog and not args.grid:
        report.append("grid: 53x20, Betaflight's default. The saved file does not name the grid; if your goggles use another, give --grid")

    if len(names) > 1:
        for name in [n for n in names if book["scenes"][n].get("needs") and not last.has(book["scenes"][n]["needs"])]:
            names = [n for n in names if n != name]
            report.append(f"left out: {name}, because this quad has no switch for {book['scenes'][name]['needs']}")
    out = args.out.expanduser().resolve() if args.out else Path(tempfile.mkdtemp(prefix="fpv-osd-"))
    try:
        out.mkdir(parents=True, exist_ok=True)
        mine = [out / "sheet.png", out / "report.txt", *(out / f"{n}-{l}.png" for n in book["scenes"] for l in ("now", "with-the-paste"))]
        made = (out / "report.txt").read_text(encoding="utf-8", errors="replace").split("\n") if (out / "report.txt").is_file() else []
        if any(x.exists() for x in mine) and not (len(made) > 1 and made[1].startswith("config: ")):
            stop(f"{out} holds files of the same names that are not from this script. Name another folder")
        for old in mine:
            if old.exists():
                old.unlink()  # so a picture from an earlier run can't be sent by mistake
        (out / "report.txt").write_text("\n".join([*report[:2], "NOT FINISHED"]) + "\n", encoding="utf-8")  # also marks the folder as ours
    except OSError as e:
        stop(f"cannot write to {out}: {e.strerror}")

    if last.layout["peak_fft"]:
        report.append("the stats page has PEAK FFT switched on; the pictures leave that row out (computer builds of Betaflight don't have it)")

    rows, seen, unchecked, zones = [], set(), [], ()
    for name in names:
        scene = book["scenes"][name]
        screens = [c.play(scene, book["macros"]) for _, c in configs]
        grid = len(screens[-1].grid[0]), len(screens[-1].grid)
        if args.zones:
            if grid != (53, 20):
                stop(f"--zones is known for a 53x20 grid only; this one is {grid[0]}x{grid[1]}")
            zones = ZONES[args.zones]
        captions = []
        report.append(f"\n== {scene['title']} ({name}), {grid[0]} columns x {grid[1]} rows")
        for (which, _), screen in zip(configs, screens):
            blinking = blink_text(screen)
            captions.append("blinking: " + ", ".join(blinking) if blinking else "")
            draw(screen, glyphs, 3, zones, args.plain).save(out / f"{name}-{which.replace(' ', '-')}.png")
            load = screen.bytes_per_s / 115.2
            report.append(f"-- {which}" + ("" if analog else f": {load:.0f} % of a 115200-baud port") + (f", {captions[-1]}" if blinking else ""))
            report += [f"{r:>4} |{t}" for r, t in enumerate(screen.text()) if t.strip()]
            for n in sorted(screen.notes):
                if n.startswith("! "):
                    problem(n[2:], name)
                else:
                    report.append(f"   note: {n}")
            if load > 80 and not analog:
                problem(f"the OSD alone fills {load:.0f} % of a 115200-baud port", name)
        if len({r for r, _ in screens[-1].ink}) == len(screens[-1].grid) and not scene.get("check", True):
            problem("every row of the screen is used; rows that did not fit are missing", name)
        rows.append((scene["title"], screens, captions))
        if scene.get("check", True):
            for p in check_cells(last, scene, book["macros"], seen, zones):
                problem(p, name)
        else:
            unchecked.append(name)

    off = [n for n, x, y, p in last.layout["elements"] if p and (x >= grid[0] or y >= grid[1])]
    if off:
        problem(f"set outside the {grid[0]}x{grid[1]} grid, so the quad moves them to the edge when it starts: {', '.join(off)}")
    unseen = [n for n, *_, p in last.layout["elements"] if p and n not in seen]
    report.append(f"\n== checks, {label}")
    if len(unchecked) == len(names):
        report.append("  overlaps were NOT checked: these scenes are not made of elements")
    else:
        if unseen:
            text = f"switched on, but not seen in these scenes: {', '.join(unseen)}"
            if any(n.startswith("sys_") for n in unseen):
                text += " (the goggles draw the sys_ elements themselves, so they never show here)"
            if all(n.startswith("sys_") for n in unseen):
                report.append("  " + text)
            else:
                problem(text + ". Another scene may show them, or the build option they need is missing (GPS elements need USE_GPS)")
        if unchecked:
            report.append(f"  overlaps don't apply to: {', '.join(unchecked)}")
        if not args.zones and not analog:
            report.append("  the goggles' own icons were not checked (for DJI goggles: --zones dji)")
    report += [f"  {p}" + (f"  [{', '.join(dict.fromkeys(filter(None, n)))}]" if any(n) else "") for p, n in problems.items()]
    if not problems and len(unchecked) < len(names):
        report.append("  nothing found")
    report += [f"\n== elements, {label} (rows and columns count from 0)", *("  " + r for r in layout_table(last))]
    report += [f"\n== switches, {label} (hold one with --aux)", *("  " + r for r in switch_table(last, src))]

    footer = (f"Text and positions come from the real Betaflight code and a saved config ({diff_path.name}). The flight "
              "and the landscape are made up. The letters are Betaflight's font" + ("." if analog else "; the goggles may draw the same characters in their own."))
    sheet(title, warning, [n for n, _ in configs], rows, footer, glyphs, zones, args.plain).save(out / "sheet.png")
    (out / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))
    print(f"\npictures: {out}/sheet.png and full-size PNGs, <scene>-now.png" + (" and <scene>-with-the-paste.png" if paste_lines else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
