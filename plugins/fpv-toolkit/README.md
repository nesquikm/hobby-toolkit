# FPV Toolkit

Skills that let Claude Code look after FPV quads with Betaflight and radios with EdgeTX. Everything works on files: no script writes to a quad or to a radio.

- `setup-fleet`: makes `fleet.json`, the list of your quads, flight controllers, radios and firmware
- `backup-quad`: saves, checks, compares and restores Betaflight settings (`diff all`)
- `backup-radio`: saves and checks the storage of an EdgeTX radio, and finds models that were silently damaged
- `check-firmware`: what is installed, what is new, and whether to wait, update or skip
- `preview-osd`: draws the Betaflight OSD as pictures before you paste new settings

Install in a Claude Code session:

```
/plugin install fpv-toolkit --marketplace nesquikm/hobby-toolkit
```

Start with: "Set up my fleet, I have a whoop, a 5 inch and one radio."

Needs Python 3.9 or newer. `preview-osd` also needs macOS with the Xcode command line tools, `uv`, and internet for the first run.
Tested with Betaflight 2026.6 and 2026.12 and one EdgeTX colour radio, on macOS only.

**Keep your backups private.** They can hold the ELRS bind phrase or UID, your names and registration number, and your home position.
**Propellers off** for everything on the bench. You are responsible for what you load on a quad or a radio, and for the check before the flight.

Full description, limits and installation: https://github.com/nesquikm/hobby-toolkit

MIT license, except `scripts/harness/`: GPL-3.0 or later, because it contains parts adapted from Betaflight. Not made or approved by the Betaflight, EdgeTX or ExpressLRS projects.
