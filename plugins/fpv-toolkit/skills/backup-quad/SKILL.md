---
name: backup-quad
description: >-
  Saves, checks, compares and restores the Betaflight settings of FPV quads as files (CLI `diff all`, `dump all`). Use it when the user pastes Betaflight CLI output, and for
  "save this diff", "back up my quad", "what changed", "are my two quads set up the same", "which file do I restore", "did the save work", "copy these settings to the other quad",
  "put my old settings on the new flight controller", "what do I save before I flash Betaflight", and before and after any block of CLI lines is given to the user.
  Not for the storage of an EdgeTX radio (backup-radio), for which firmware is new or worth it (check-firmware), for pictures of the OSD (preview-osd), for flight logs (read-log) or for making the list of quads (setup-fleet).
argument-hint: "[file with diff all] [what was changed]"
---

# Back up a quad

The user runs the CLI in the Betaflight App and gives you the output. You never connect to a flight controller, and no script here writes to one.

## The rules that prevent a crash

1. **Propellers off** for everything on the bench, until the last check is done.
2. **A quad is recognised by its `mcu_id`, never by its craft name.** Compare all 24 digits: two boards from one batch can have the same ending.
3. **Never copy `acc_calibration` or `mcu_id` to another board.**
4. **The `align_board_...` lines must come back exactly.** With a wrong board alignment the quad flips at the first arming.
5. **Never repair a damaged paste.** Ask for a new one.
6. **Never restore without** the user's clear yes, a fresh backup of what is on the quad now, and a check afterwards. A file of a RETIRED controller is never restored.

## Commands

Shell variables do not survive between Bash calls, so start every call with this line. If permission rules refuse variables, write the full path instead.

```bash
Q="${CLAUDE_PLUGIN_ROOT}/scripts/quad.py"
```

```bash
python3 "$Q" list                                      # newest saved `diff all` of each controller
python3 "$Q" check "<file>"                            # which quad, which firmware, is something cut off
python3 "$Q" compare "<new>"                           # what changed since the newest earlier file of the same controller
python3 "$Q" compare "<old>" "<new>"                   # what changed between these two
python3 "$Q" save "<file>" --why "after new rates"     # store it in the folder of the right quad; add --quad <id> if the user said which quad it is
```

Add `--fleet "<folder>"` if the current folder is not in the fleet folder. No `fleet.json` yet: use the setup-fleet skill first. Exit code 0 ok, 1 something to read, 2 wrong use, unreadable, or no fleet file. Explain every line with `!`, also after exit code 0: `compare` only mentions two different controllers or firmware versions.

- `check` sees a cut at the start, at the end, or one that took a heading with it. It **cannot see a line lost inside a section, or a name or number that lost its end**. `compare` sees that, but only if the older file has the line. Always run both.
- **A line `defaults` without ` nosave` is a damaged line that erases the quad** and restarts it. `check` calls it DANGEROUS: never load that file.
- `compare` works inside the right profile and ignores order and blanks. `(not listed)` means: at the default **of that firmware**.
- `save` stores the bytes unchanged as `backups/quads/<id>/YYYY-MM-DD-after-new-rates-diff-all.txt`, the next one of the same day as `YYYY-MM-DD-2-...`. It never overwrites. It refuses damaged text, unknown or retired controllers, and a `--quad` that does not fit the `mcu_id`.
- Order comes from date and number in the name. If hand-made names give a tie, git history decides if there is any; otherwise the script says so, and you name both files.

Tested with real output of Betaflight 2026.6 and 2026.12. For 4.3, 4.4, 4.5 and 2025.12 only the source was read: **not tested on hardware**, and the script says so. For other versions look twice.

## The user gives you a `diff all`

1. Best is the CLI tab's button to save the output to a file: a long chat paste can lose lines. If it was pasted, write it to a scratch file **exactly as it is**, only the `diff all` part, from the **last** `# version` line to `save` (the command `version` prints such a line too).
   UTF-16 text is refused: save it as UTF-8.
2. **First look for `###ERROR` in the whole paste.** If there is one, or if the settings block and the `diff all` come from one session without a restart in between, the diff proves nothing. Ask for a new one after a restart.
3. `check`, then `compare`. Every changed line must be one that was planned, **and every planned line must be there**. Say so if not.
   For the first `diff all` of a new quad nothing older can show a lost line: ask for a second one and compare the two.
4. `save`. If it refuses, tell the user why; do not work around it. For an unknown controller ask whose it is, then let setup-fleet add it.
5. Add a row to `README.md` in that folder (make it if missing): file, firmware, where it came from, what changed. Write **RESTORE** at the file to load for that controller and firmware, and take the word off the row it replaces.
6. The same change on two quads: `compare` their newest files. Between quads with the same parts only `acc_calibration` should differ.

`stored rateprofile` is only the profile that was active at the last save; a switch on the radio may pick another. A changed `stored profile` or `stored battery_profile` means the quad starts with other settings: ask if that was wanted.
Pasted output of `version`, `status`, `options` or `dump all` goes in files of its own, with names that do not end in `-diff-all.txt`.

**Private data:** a `diff all` can hold craft and pilot name, home position data and `expresslrs_uid` (with it others can bind to the receiver). Keep the fleet folder private.
Commit or push only if the user wants it, and look first whether the `git remote` is a private repository.

## Before you give the user lines to paste

- Read the newest file (`list`) and its firmware. Check every setting name and its range in the Betaflight source **of that version**, not from memory. For `osd_` lines use preview-osd first.
- Start with `batch start`, end with `save`. Then a line that answers `###ERROR` makes the `save` refuse. Put `profile N` or `rateprofile N` before `set` lines that belong to a profile, and go back to the stored one at the end.
- **A wrong `aux` line gives no error.** With values missing it can silently empty that mode slot. An impossible value is skipped, and the rest is active: in an empty slot an impossible channel becomes AUX1, an unknown mode becomes **ARM** (`cliAux` in cli.c, same in 4.4.3, 4.5.2 and 2026.12.2).
  So with `aux` lines the user pastes everything **except** `save`, you check that each answer `aux ...` equals the line that was sent, and only then they type `save`. If one differs: `exit`, correct it, paste the whole block again.
- A `feature` that is not in this build may only answer `Unavailable ...`, without `###ERROR`. Read the answers.
- **A good `save` restarts the quad. No restart means nothing was saved, although `diff all` still shows the new lines** until the quad restarts or loses all power, USB and battery (tested with 2026.12.2).
- After `###ERROR`: **no second `save` and no `batch end`**, both would let the good half be saved. Type `exit` (restarts and drops everything), correct the line, paste the **whole** block again.
- Then ask for a fresh `diff all`, **after the restart, in a new CLI connection**. That output is the proof, not "done".

## Restore, copy to another quad, new board, new firmware

Read `${CLAUDE_PLUGIN_ROOT}/references/quad-restore.md` before the first step of any of these. In short:

- **Same board, same firmware:** fresh backup, the user's yes, load the RESTORE file, restart, new `diff all`, `compare` with the file that was loaded, bench check without propellers.
- **Other board:** make a copy without the `acc_calibration` and `mcu_id` lines, load that, then calibrate the accelerometer on a level table.
- **Other firmware:** a setting that stood at the old default is **not in the `diff all`** and silently takes the new default. Compare the defaults of both versions first.
  **On an older version an `aux` line with a mode that it does not know becomes an ARM switch, without an error.** Take those lines out first.

**`diff all` is not the whole quad.** ESC settings, the ELRS receiver and a digital video unit keep their own: save screenshots of their pages. `dump all` is for looking things up, never for pasting back.

## Report

Say which quad and controller, which file was saved, what changed, what is still not proven, and which bench checks the user has not confirmed. Do not repeat private values in a public place.
