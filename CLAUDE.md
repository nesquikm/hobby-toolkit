# CLAUDE.md

A Claude Code plugin marketplace with two plugins:

- `model3d-toolkit`: skills, scripts and a template for photorealistic, dimension-exact browser 3D models
- `fpv-toolkit`: skills and scripts for FPV quads and radios: backups (Betaflight, EdgeTX), firmware tracking, a preview of the OSD

## Layout

```
.claude-plugin/marketplace.json           lists the plugins. No version there: each plugin.json holds the only one
docs/images/                              pictures of the README
README.md                                 one part per plugin. The README.md inside a plugin is short and points here
tests/                                    not shipped
  commands.py                             for every plugin: do names, options and paths in the texts exist? Also turns a SKILL.md into a script for the smoke tests
  model3d-toolkit/smoke.sh                the whole test of that plugin: runs every command of every SKILL.md as written, then planted faults. Several minutes
    geometry.mjs                          are plates and shells closed, with their holes open?
    fixtures.py, fixtures/                a photo with a known camera, a small STEP file
  fpv-toolkit/smoke.sh                    the same for the other plugin, with its unit tests. One or two minutes
    test_<script>.py                      unit tests of one script, with invented data
    fixtures.py                           an invented fleet folder and radio storage, and radio.py with an invented mount table
plugins/<plugin>/                         everything that is installed
  .claude-plugin/plugin.json              only this file goes in .claude-plugin/
  skills/<name>/SKILL.md                  model3d: create-model, measure-from-photos, match-photo, check-model, share-model
                                          fpv: setup-fleet, backup-quad, backup-radio, check-firmware, preview-osd
  references/*.md                         read by the skills when needed
  scripts/                                run from the plugin on the user's folder
plugins/model3d-toolkit/template/         copied by new-model.mjs into the user's project
plugins/fpv-toolkit/scripts/fleet.py      reads fleet.json for all other scripts of that plugin
plugins/fpv-toolkit/scripts/harness/      C code for the OSD preview. GPL-3.0 or later, not MIT
```

## Commands

```bash
claude plugin validate --strict .
claude plugin validate --strict ./plugins/<plugin>
python3 tests/commands.py check plugins/<plugin>       # seconds; run it after every change of a text
tests/<plugin>/smoke.sh                                # --keep leaves the pictures and logs
python3 tests/fpv-toolkit/test_quad.py                 # one script; also fleet, firmware, radio, osd
FPV_TEST_NETWORK=1 python3 tests/fpv-toolkit/test_osd.py      # with the tests that download and build Betaflight, or ask GitHub (test_firmware.py). Set FPV_DATA to keep the downloads
claude --plugin-dir ./plugins/<plugin>                 # try it in a session; /reload-plugins after an edit
```

Set `PYTHONDONTWRITEBYTECODE=1` when you run Python by hand, so that no `__pycache__` gets into a plugin.

## Rules for both plugins

- **Nothing in a plugin may refer to a path outside its own folder:** a plugin installed from GitHub is a copy in a cache. The two plugins share no files.
- **The plugin folder is read only at run time.** Downloads go to `${CLAUDE_PLUGIN_DATA}` (scripts get it as `M3D_DATA` or `FPV_DATA`), results to the user's project, scratch to a temporary folder.
- **`${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PLUGIN_DATA}` are replaced only in SKILL.md,** not in reference files and not in the environment of Bash commands. Full commands belong in a SKILL.md; references name scripts by file name only.
  Quote the paths: they may contain spaces.
- **SKILL.md:** the most important rules at the top. Description: main use first, no angle brackets. The descriptions of one plugin must not compete: when you widen one, read the other four. Limits are in `tests/commands.py`:
  model3d 500 lines and 1536 characters of description, fpv 200 lines and 1000 characters.
- **Commands in a SKILL.md stand in `bash` blocks, and a value that the user gives is a placeholder** like `<own files>`. The smoke test runs those blocks unchanged, with `$OWN_FILES` in that place.
- **Text and code change together.** A new flag or hook also changes the SKILL.md and reference that name it. Never describe a check that does not exist, or a number that nobody measured.
- **No personal data anywhere in this repository,** and no brands, logos, third-party meshes or photos in the plugins and tests. The one exception is the pictures in `docs/images/`, which the owner chose to show; they carry no metadata. All examples and fixtures are invented. Never write a list of real private words into the repository to search for them.
- Scripts: usage at the top and on `--help`, exit 0 ok, 1 finding, 2 wrong use; unknown flags stop the script.
- A script that could not read something never prints a clean result.
- A check is only trusted when a planted fault makes it fail. Test both the fault and the clean case.
- Say what was tested where. "Not tested" is a good sentence.
- Plain, short English.

## Rules for model3d-toolkit

- **three.js stays at 0.170.0:** `photo.js` patches its shader text and stops with an error if that text moves. Moving to another version is a task of its own, with a new look at every material.
- **The viewer must run under a strict content policy:** three.js only from the CDN in the import map, no `eval`, no `fetch` of `data:`, no `.glb`, no need for localStorage.
- **The sample object is original.**
- Pinned versions of all packages. Close every browser a script opens.
- A script that opens or packs a model calls `fresh()` from `lib.mjs` first: results from an outdated `viewer/data` look right and are wrong.

## Rules for fpv-toolkit

- **No script writes to a radio's card or talks to a flight controller.** Writing is a procedure in the SKILL.md: the user's clear OK, a fresh backup first, a check afterwards, propellers off.
- **Never weaken a safety rule** (`batch start` and `save`, `aux` lines that fail silently, `acc_calibration`, `mcu_id`, board alignment, retired controllers) to make a text shorter.
- **A controller is recognised by its `mcu_id`**, never by a craft name.
- **Facts about firmware come from its source,** with the version named. Not from memory.
- **Backups are never overwritten,** and stored byte by byte.
- `fleet.json`: the keys and their checks are in `fleet.py`. A new key also changes the example in setup-fleet. The names of backup files and folders are read by `quad.py`, `radio.py` and `osd.py`: change them together.
- Python 3.9, standard library only. The one exception is Pillow for `osd.py`, through `uv`. Every script that imports `fleet` sets `sys.dont_write_bytecode` first.
- **Tests never look at real hardware or mounted volumes.** `--card FOLDER`, or an invented mount table, stands for the radio.
- **Licence:** code or values from Betaflight only in `scripts/harness/` (GPL-3.0 or later). Its source, fonts and programs are downloaded or built on the user's computer, never stored here.

## Release

Each plugin has its own version.

1. Raise `version` in `plugins/<plugin>/.claude-plugin/plugin.json`. Without that, installed copies do not update.
2. Add a section to `CHANGELOG.md`, with the plugin's name.
3. Run both validations and the smoke test of that plugin.
4. Search the repository for private data. Commits are public too: use a GitHub noreply address and commit with `TZ=UTC git commit` (git stores your time zone). Look at `git log --format='%ae %ce %ai %ci'` before a push.
