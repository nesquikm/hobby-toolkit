---
name: setup-fleet
description: >-
  Makes and maintains fleet.json, the small file that tells the fpv-toolkit which quads, flight controllers, radios and firmware you have and where their backups are. Use it first, when no fleet.json
  exists yet, and for "set up my fleet", "add my new quad", "add my radio", "put the new flight controller in the list", "this board is dead, never restore it", "which quad is this mcu_id", "watch the firmware of my
  ESCs too", "is my fleet file correct". It reads the facts out of pasted Betaflight CLI output. Not for saving or comparing settings (backup-quad, backup-radio), nor for asking what is new or noting an
  update (check-firmware).
argument-hint: "[folder, or pasted CLI output of version, status and diff all]"
---

# Set up the fleet file

**Nothing goes into the file that the user or a device output did not say.** Unknown stays out, or `null`. Do not guess a version from the date of purchase, a build option from the kind of quad, or a
controller from the craft name. If you conclude something, ask before you write it.

**The folder must be private.** Later it holds backups, and they can contain the ELRS bind phrase or UID, the owner's registration number, craft and pilot names, GPS or home position, and Wi-Fi passwords.

## Commands

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" init "<folder>"                  # new fleet.json and backup folders; never overwrites
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" cli "<file>" --fleet "<folder>"  # facts in a saved CLI output; writes nothing
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" check --fleet "<folder>"         # mistakes in the file
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" show --fleet "<folder>"          # what the file says
```

Without `--fleet` the scripts look at `$FPV_FLEET`, then for `fleet.json` in the current folder and the folders above it. Exit code 0 ok, 1 something to read, 2 wrong use or no usable file.
Leave `--fleet` out of the `cli` command as long as there is no fleet file. The script needs Python 3.9 or newer and nothing else.

## A new fleet

1. **Is there one already?** Run `show`. If it finds a file, add to it instead of making a second one.
2. **Which folder?** Ask, or propose a new folder of its own. Look before you make it: `git -C "<nearest existing folder>" rev-parse --show-toplevel`.
   - Not in a git repository: fine.
   - In one: `git remote -v`, and for GitHub `gh repo view OWNER/REPO --json visibility`. Cannot find out? Then treat it as public and say so.
   - **In a public repository, or one that others can read: advise a folder outside it.** If the user still wants it there, `fleet.json`, `backups/`, `firmware-state.json` and `firmware-log.md` go into
     `.gitignore` **before** the first backup. Prove it with `git check-ignore -v <file>`, and `git ls-files` must not list them: `.gitignore` does nothing for a file that is already tracked, and
     what was once pushed stays in the history.
   - A private repository is a good second copy, but commit or push only if the user asks for it.
   - Cloud-synced folder: tell the user that the backups go there too.
3. `init`, then ask only this: **which quads and radios, and how do you want to call them?** One question, not a form. Everything else comes from the devices or can wait.
4. For each quad ask for CLI output (next section). For a radio the name is enough; backup-radio finds its storage.
5. Write the entries, run `check`, then show the user the result of `show` in a few lines and name what is still unknown.
6. Offer the first backup (backup-quad, backup-radio) and the first look for releases (check-firmware).

## Facts from a quad

Ask the user to **take the propellers off**, connect USB, open the CLI tab of the Betaflight app, type these three and paste or save everything:

```
version
status
diff all
```

These only read. Save the paste to a scratch file outside any repository and run `cli` on it. Keep the paste: backup-quad stores its `diff all` part as a file of its own, and `version` and `status` go into a second file.

| Fact | Where it is | Goes to |
|---|---|---|
| `mcu_id`, 24 hex digits | `diff all` | the key in `controllers`. The text after it is the user's own note: "in the quad", "spare" |
| firmware version | `version` | a `firmware` row: `installed`, with `read` = date and "CLI version" |
| board name | `version` or `diff all` | tell the user; it can go in `notes` |
| build key, 32 hex digits | `status`, line `BUILD KEY` | the way to the build options |

- **A quad is recognised by `mcu_id` only.** Two quads of one model often have the same craft name. Compare all 24 digits, since two boards can share their last ones.
- **The output must come from the user's own board.** A `diff all` that a maker or another pilot published holds *their* `mcu_id`.
- `cli` reports two different values: the paste is of two boards, or from before and after an update. Ask, do not choose.
- Nothing found: the output may be cut off, or it is no Betaflight. INAV and others are not supported.

**Build options** are part of the firmware, not of the settings. A later build without them loses functions, whatever the `diff all` says. For a cloud build, open the address that `cli` prints and copy the
list `request.options` (names like `USE_OSD_HD`) to `build_options`. It is a public page of the Betaflight project; it receives the build key and nothing else.
No key, or the page does not answer: ask for the output of `options`. Betaflight 2026.6 and 2026.12 print numbers there, not names; put them in as texts: `["16417", "4097"]`. preview-osd reads both forms.
Neither works: leave `build_options` out and say so.

## The file

```json
{
  "version": 1,
  "backups": "backups",
  "quads": {
    "whoop": {
      "name": "75 mm whoop",
      "controllers": {"0123456789abcdef01234567": "in the quad"},
      "retired": {"89abcdef0123456789abcdef": "burnt, never restore"},
      "build_options": ["USE_OSD_HD"]
    }
  },
  "radios": {"main": {"name": "TX16S", "volume": null}},
  "firmware": [
    {"id": "whoop-betaflight", "device": "whoop", "name": "Betaflight", "track": "github:betaflight/betaflight", "installed": "2026.6.2", "read": "2026-12-01 CLI version", "hold": null}
  ]
}
```

- Everything except `version` is optional. The ids (`whoop`, `main`) become folder names: small letters, digits, `-`, `_`. Do not change one after the first backup without moving its folder.
- Quad, only when known: `rf_mode` (the number of the ELRS packet rate, used by preview-osd), `notes`.
- Radio, only when the user says so: `volume` (a fixed path; `null` = find it), `flight_counters` (`GV1` to `GV15`, global variables that count flights; many radios have only 9), `models` (file to name, like `"model1.yml": "Whoop"`), `notes`.
- Edit the file directly, keep the rest as it is, and run `check` after every edit. For a new firmware version on a device use `firmware.py installed` (check-firmware): it keeps the old value in the log.

## Firmware rows

One row per device **and** firmware: three quads with Betaflight are three rows, because one is always updated later than the others. `installed: null` is honest and useful; it means "read it off".

| Firmware | `track` |
|---|---|
| Betaflight | `github:betaflight/betaflight` |
| EdgeTX, its SD card pack, its sounds | `github:EdgeTX/edgetx`, `github:EdgeTX/edgetx-sdcard`, `github:EdgeTX/edgetx-sdcard-sounds` |
| ExpressLRS, radio module and receiver | `github:ExpressLRS/ExpressLRS` |
| Bluejay (ESC) | `github:bird-sanctuary/bluejay` |
| AM32 (ESC) | `github:am32-firmware/AM32` |
| anything else: video system, goggles, charger | `github:owner/repo` if the maker publishes there, else `url:` with the maker's download or release-notes page |

Ask which ESC firmware it is; do not derive it from the board. A device whose maker publishes no firmware needs no row. The app that flashes a firmware is another product with its own releases: do not track it as if it were the firmware.

## Changes later

- **New flight controller:** add its `mcu_id` under `controllers`. The old board is a "spare" there, or goes to `retired` with the reason. Never delete it: its backups stay, and the entry says that they must not be restored.
- **Board moved to another quad:** move the entry. One `mcu_id` can be in the file only once.
- **Device sold:** ask whether its backups may go too. Delete nothing by yourself.

Tested with output of Betaflight 2026.6 and 2026.12 on macOS. Older Betaflight 4.x, Linux and Windows are not tested.
