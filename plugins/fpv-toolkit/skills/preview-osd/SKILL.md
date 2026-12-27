---
name: preview-osd
description: >-
  Draws a quad's Betaflight OSD as pictures on a Mac, in flight and after the flight, by running the real Betaflight OSD code with the quad's saved `diff all`, and
  shows today's screen beside what new CLI lines would make of it. Finds overlaps, text off the screen and lines the quad would refuse. Use it for "render the OSD",
  "what will my OSD look like", "show the post-flight / stats screen", "preview these osd_ settings before I paste them", "does this element overlap something",
  "move the battery voltage on the OSD", "design an OSD layout", and always before you give the user a block of `set osd_` lines. Works for digital goggles and analog video.
  Not for saving, comparing or restoring settings (backup-quad), not for the radio's own screen (backup-radio), and not for firmware updates (check-firmware).
argument-hint: "[quad id] [what to change on the OSD]"
---

# Preview the OSD

Shows what the goggles will show, before anybody plugs a quad in. The text, the positions, the blinking and the answers to `set` lines come from
Betaflight's own code, in the version named in the saved `diff all`. Only the sensors, the radio, the GPS and the clock are faked.

**Rules**

1. **Run it before you give the user any OSD lines to paste**, and send the picture together with the lines.
2. **Look at `sheet.png` yourself first.** The report finds overlaps, but not a crooked column.
3. The script reads files only. It never talks to the quad, and neither do you: the user pastes the lines. Propellers off, and a fresh backup first (backup-quad).
4. The numbers in the pictures are made up. Never quote them as flight data.
5. The pictures and `report.txt` can show the craft and pilot name. Say so before the user shares one. The flight's GPS position is invented, not the user's.

## Run it

```bash
FPV_DATA="${CLAUDE_PLUGIN_DATA}" uv run -q --script "${CLAUDE_PLUGIN_ROOT}/scripts/osd.py" whoop --cells 1 --paste lines.txt --out osd-preview
```

`whoop` is the quad's id in `fleet.json`; the script takes the newest `diff all` in its backup folder, the same one as `quad.py list`.
If the folder has files of two controllers in use ("in the quad" and "spare"), it stops and lists them: ask which board is meant, and name its file with `--diff`. Without a fleet file, name the file and the build options:

```bash
FPV_DATA="${CLAUDE_PLUGIN_DATA}" uv run -q --script "${CLAUDE_PLUGIN_ROOT}/scripts/osd.py" --diff my-diff-all.txt --option USE_OSD_HD --option USE_SERIALRX_CRSF --cells 6
```

| Option | Meaning |
|---|---|
| `--cells N` | **always give it**: battery cells in series. More cells make wider numbers, and wider numbers overlap |
| `--paste FILE` | the CLI lines to try; `-` reads standard input. Without it you get today's screens only |
| `--scene NAME` | repeat for more, or `all`. Default: `flight`, `low-battery`, `turtle`, `post-flight`. Also: `before-arming`, `armed`, `long-flight` (past 4 minutes, for timer alarms), `hard-turn` |
| `--aux 5=1500` | hold AUX5 in the middle at the end of every scene, to see another OSD or rate profile. The end of the report lists what each AUX channel does on this quad |
| `--zones dji` | check and shade the cells where DJI goggles draw their own icons. Only for DJI goggles |
| `--grid 50x18` | the grid of digital goggles that don't use 53x20. The saved file does not name it, so ask which goggles the user has and look the grid up |
| `--camera pal` | analog video on AUTO: 16 rows for a PAL camera, 13 for `ntsc` |
| `--option X` | a build option, name or number. Replaces `build_options` of the fleet file |
| `--plain` | a grey background instead of the meadow, if the user wants it |
| `--diff FILE`, `--fleet PATH`, `--rf-mode N`, `--scenes FILE`, `--font NAME`, `--out DIR` | another file, the fleet file or folder, the ELRS mode number before the link quality, your own scenes, another font, where the pictures go (default: a new temporary folder) |

**Build options** decide which elements exist (GPS elements need `USE_GPS`). Ask the user to type `options` in the CLI. It prints numbers: pass each as `--option 16417`,
or save them once as `build_options` in `fleet.json` (setup-fleet). Never guess them: a wrong list draws a wrong screen.

It needs macOS with the Xcode command line tools (`xcode-select --install`), [uv](https://docs.astral.sh/uv/), and internet for the first run, which downloads about 15 MB of
Betaflight source and builds it. Later runs need neither, unless the firmware version, board or options change.

You get `sheet.png` (all scenes, now beside after), one PNG for each side of each scene, and `report.txt`, which is also printed.
Exit code 0 = nothing found, 1 = something to read in the report, 2 = it could not draw. Code 2 is not a result: tell the user what is missing.

## Write the lines

- **Position** = OSD profiles + row × 32 + column. Profiles: 2048 for the first, 4096 second, 8192 third, 14336 all three. Rows and columns count from 0.
  For column 32 and up, take 32 off the column and add 1024.
  Row 17, column 3, all profiles: 14336 + 544 + 3 = **14883**. Row 12, column 40: 14336 + 384 + 8 + 1024 = **15752**.
  The table at the end of the report shows where every element is now.
- **Timer** (`osd_tim1`, `osd_tim2`) = source + 16 × precision + 256 × alarm minutes. 1025 = armed time, seconds, alarm at 4 minutes.
- Start with `batch start` and end with `save`. One bad line then saves nothing, instead of half the block.

## Read the report

1. **`REFUSED`** means the quad would refuse that line. With `batch start` at the top, `save` then saves nothing. Without it, the other lines ARE saved.
   **"WRONG, but the quad gives no error"** is worse: a position without a number is read as 0 (hidden), an `aux` line with an unknown mode as ARM, and `profile` without a clear number is another profile or none. `batch start` does not stop these. Never hand them over.
   On the real quad, don't type `save` a second time and don't type `batch end`: the error is forgotten, and the next `save` keeps the half that worked.
   **"not checked here"** means that this tool leaves that setting out, so the quad may still take it or refuse it.
   **"never reached"** means that the line stands after `save`, which restarts the quad.
   A block with `defaults` in it is not drawn at all: it would erase every setting.
2. **"the saved file: ..."** means that it is damaged or not a complete `diff all`: something is missing in the pictures. Get a new one (backup-quad).
   **"a line of the saved file was not taken"** usually means that the build options are incomplete. Fix that first; the pictures lack something.
3. **Overlaps** are found by drawing each element alone, so text hidden under other text shows up too. They are found only in the scenes you drew, and not on the
   stats page. "Not seen in these scenes" means that an element was never drawn, so nothing is known about it.
4. **"blinking"** above a picture lists what flashes. The picture shows the moment when everything is lit.
5. **`% of a 115200-baud port`** is the OSD's own traffic. The goggles' questions to the quad come on top.

After the user pasted the lines: ask for a new `diff all`, save it (backup-quad), and run the preview again without `--paste`.

## What the pictures can't prove

Say so when it matters:

- **The letters.** Digital goggles may draw the same characters in their own font. Positions are right, shapes can differ.
- **The goggles' own icons** were measured on DJI Goggles 2 only ([PR 15828](https://github.com/betaflight/betaflight/pull/15828)). Other goggles are not checked.
- **The landscape** behind the text is invented, the same meadow every time; only its tilt comes from the scene. It ignores the camera tilt, so on a real picture the horizon line sits elsewhere.
- **The horizon's angle.** Betaflight draws it about 1.4 times steeper than the real one. That is the firmware. Compare only which way it leans.
- **Elements with no fake behind them** show zeros or dashes: ESC temperature and VTX, for example. GPS, altitude and distance are made up.
- **Warnings that block arming** never appear, because here the arm switch always arms. GPS Rescue is always ready once there is a fix.
- **Colour.** Goggles may colour a warning. Here everything is white.
- **PEAK FFT** on the stats page is missing from every computer build of Betaflight. The report says so if it is on.
- **Chirp progress** is always shown as `CHIR`, and the short `* * * *` flash of the beeper isn't shown.

**Tested:** Betaflight 2026.6 and 2026.12, STM32 boards, digital 53x20, analog PAL and NTSC, GPS builds, on macOS. The analog
and GPS pictures were checked against the firmware code only, never against real goggles. Not supported, and refused with a message: wings, flight plan and pitot builds, boards without an STM32 chip,
nightly builds, Linux and Windows, Betaflight before 2026.6 (4.5.2 and 2025.12.5 were tried).

A new scene, a new Betaflight version or a build error: `${CLAUDE_PLUGIN_ROOT}/references/osd-how-it-works.md`.
To free the disk space, delete the `osd` folder in the plugin's data folder; the next run downloads everything again.
