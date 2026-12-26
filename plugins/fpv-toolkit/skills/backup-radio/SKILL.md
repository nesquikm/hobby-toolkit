---
name: backup-radio
description: >-
  Backs up, checks and restores the storage of an EdgeTX radio (models, radio settings, sounds, pictures, scripts), finds models that were silently damaged, copies files to the radio's card safely, and
  rebuilds an SD card. Use it for "back up my radio", "save my models", "the radio is connected", "what changed on the radio", "copy this to the card", "undo the last change on the radio",
  "restore the model", "my mixes are gone", "the SD card is broken", "prepare a new SD card", and before and after anything is written to the radio's storage. Not for Betaflight settings of a
  quad (backup-quad), not for new EdgeTX or ELRS versions (check-firmware), not for making the fleet file (setup-fleet).
argument-hint: "[what to do] [radio id]"
---

# Back up a radio

`radio.py` reads the radio's storage (SD card or internal memory) and **never writes to it**. You do the writing, by the order below.

1. **Nothing is written to the radio without the user's explicit OK**, a fresh backup first and a check afterwards.
2. **Exit code 0** means: only normal bookkeeping changed and nothing is gone. **Anything else: read the list TO EXPLAIN and each line with LOOK AT THIS or NOT**, and ask the user about every line that was not planned. A wanted edit is listed too: the script cannot know.
3. If it says `BACKUP FAILED` or `STOP`, or ends in an error, there is no new backup: write nothing to the radio.
4. If it asks which radio this is, ask the user. Add `--same-radio` only on their answer, never on your own judgement: the backups of two radios would get mixed.
   `take` also asks when the stick calibration changed: was the radio calibrated again, or is it a second radio with the same models? A second radio gets its own entry in `fleet.json` (setup-fleet).
5. **Keep the fleet folder private.** Models and `radio.yml` can hold the owner registration ID, receiver IDs, an ELRS bind phrase or UID, names and other personal settings.

Tested with one EdgeTX colour radio (TX16S MK3) on macOS. Other radios, black-and-white radios, Linux and Windows are **not tested**: say so when it matters.

## Commands

Shell variables do not survive between Bash calls, so start every call with the first line. Run it in the fleet folder, or add `--fleet "<folder>"`.

```bash
S="${CLAUDE_PLUGIN_ROOT}/scripts"
python3 "$S/radio.py" find                                     # is a radio connected, and where
python3 "$S/radio.py" status                                   # what changed since the newest backup, health of models and radio.yml
python3 "$S/radio.py" take "before new sounds" --also SOUNDS/en/hello.wav
python3 "$S/radio.py" check                                    # card against the newest backup, byte by byte; a flight alone is no finding
python3 "$S/radio.py" check --files "<own files>" --only IMAGES/plane.png
python3 "$S/radio.py" models "<backup or model file>"          # damage in saved models, no radio needed
```

- With several radios in `fleet.json` add `--radio <id>`. No `fleet.json` yet, or no radio in it: use the skill `fpv-toolkit:setup-fleet` first.
- `take` always saves `MODELS/`, `RADIO/`, `flights-history.csv` and `edgetx.sdcard.version`, if they are there. **Sounds, pictures, scripts and themes are only listed** in `inventory.txt`, by name and size: name with `--also` what else to save.
- `check <backup>` compares with an older one. `--files` is a folder with the user's own files, laid out as on the card (`IMAGES/...`); `--only` limits it to the files you just copied.
- The user connects the radio by USB and chooses "USB Storage" on it. The script looks for EdgeTX files in the volumes that are really mounted: for the first seconds the folder in `/Volumes` can be a plain folder on the Mac's own disk.
- Windows: the script cannot search there. Give it the drive: `--card E:\` or `"volume"` in `fleet.json`.
- OpenTX and old binary storages (`.bin`) are not supported; the script says so. Copy the whole card by hand and use Companion.

## The first backup

There is nothing to compare it with, and without an earlier copy only about half of all damage is found. So every model is listed in `models-to-confirm.txt`.
Ask the user to look at each model on the radio: are the mixes, inputs, switches and names as they should be (channel monitor, propellers off)? Only then confirm it, as below.
Ask which global variable, if any, counts flights, and put it into `flight_counters` in `fleet.json`. Otherwise every flight looks like a change.

## Confirming a changed model

`take` also saves models that changed, because a copy of a damaged card is worth having. But it names them in `models-to-confirm.txt`, and later comparisons use the last good copy instead.
When the user says the change was wanted, or it is exactly what you two planned and nothing else is in the difference, put `CONFIRMED YYYY-MM-DD: ` with the day's date in front of that line, in exactly this form. Do not delete the line. Never confirm on your own judgement.

## The order, every time something is written to the radio

Commands are for macOS; Linux below.

1. `status`. **Read every changed line** before you write. `labels.yml` (hashes, last opened) and `radio.yml` (checksum, on-time) change at every power-on; flight counters and button states are normal too.
2. `take "before ..."`, with `--also` for each file you are about to replace. Show the user what will be written and get the OK.
3. Copy single files with `cp -X`. Then delete the `._name` files **you** made (macOS writes them even with `cp -X`), and run `sync`.
4. **Unmount and mount again**, or you compare with the computer's memory instead of the card. Look up the device in `find` or `mount`, it changes: `diskutil unmount <device>`, then `diskutil mount <device>`.
   Spotlight often blocks it: try again every 9 seconds, up to 8 times. If it never unmounts, say that the copy is not verified.
5. `check --files ... --only ...` for the user's own files; `cmp` with the source for anything else, such as a restored model. `check` also lists what you have just changed on purpose: only that may be there.
6. `take "<what was installed>"`, so that the newest backup is the present state. If the script says that a backup is dated in the future, this is not so until that folder has its real date.
7. **Eject last**: `diskutil eject <whole disk>`. After that only replugging brings the storage back. The user leaves USB mode on the radio only after this.
8. Finish the README of the backup (TODO line): what was written, what changed, the exact undo command, and what the user still has to look at on the radio.

**On Linux** (not tested): use plain `cp`, there are no `._` files; `udisksctl unmount -b <device>` and `udisksctl mount -b <device>` for step 4, `udisksctl power-off -b <whole disk>` for step 7.

## Restore

1. **Read the README of the backup and run `models` on it.** The newest backup is not always good: it can hold the damaged copy. Where it says "NOT compared", compare by hand with an older copy.
2. `take` the present state. Show the user the difference between now and the backup, and get an OK.
3. Copy **only the file that is needed**, and go on with step 3 of the order above.
4. The user checks the model in the channel monitor, **propellers off**: does every stick move the right channel in the right direction, do the arm and mode switches work?

- `radio.yml` has a checksum. Restore it unchanged; after an edit by hand the radio can call it damaged and replace it. Better change settings on the radio.
- Never put a `models.yml` of an old backup on the card: colour radios with EdgeTX 2.8 or later then move every model it does not name to `MODELS/UNUSED`.
- Do not copy `radio.yml` to another radio: it holds the stick calibration.
- If the user makes models with a script or from their own source files, bring those to the same state too, or the next run brings the undone change back.

## Why models are compared so strictly

Model files have no checksum. A radio once lost 512 bytes while it loaded a model, saved the model without its roll and pitch mixes, and said nothing.
In a test with 512-byte pieces of real models cut, zeroed, repeated, swapped or replaced, comparing with an earlier good copy found every damage, except a changed flight counter or button state. Not tested: a real restore, and real read errors of a card.

EdgeTX 2.8 and later load only `MODELS/model<number>.yml` (black-and-white radios: `model00.yml` to `model59.yml`). Other names, and models in `DELETED/`, `UNUSED/` or other folders, are saved but not checked, and the script says so.

## A card that cannot be read, or a new card

Read `${CLAUDE_PLUGIN_ROOT}/references/radio-card.md` first. **Write nothing to a card that cannot be read completely, and do not repair it.**

## Git

If the fleet folder is a git repository, commit or push only when the user wants it. Before you advise a push, check `git remote -v` and that the repository is private: these files must not become public.
