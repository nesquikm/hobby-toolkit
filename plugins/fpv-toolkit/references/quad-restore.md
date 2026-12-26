# Restore a quad, move settings to another board, change the firmware

For the skill backup-quad. Claude prepares files and checks output; the user does every step on the quad. Facts about Betaflight were read in its source at the versions named here. For another version, read them again there.

## What is stored where

| Where | What | Does flashing Betaflight touch it? | How to save it |
|---|---|---|---|
| flight controller | everything in the Betaflight App: ports, modes, tune, rates, OSD, battery | yes | `diff all`, and `dump all` for looking things up |
| ESCs | motor direction, startup power, PWM frequency, beacon | no | screenshots of all ESCs in their configurator |
| ELRS receiver (UART receivers) | firmware, bind phrase or UID, model match | no | screenshot of its Wi-Fi page. It can show the UID: private |
| digital video unit, goggles | channel, bitrate, camera | no | screenshots of the menus |

The build options (which OSD, which receiver type) belong to the **firmware**, not to the settings. No `diff all` brings them back.

## Before every restore

1. `list`, and the row marked RESTORE in the README of the quad's folder. They must name the same file; if not, find out why first. The firmware line must fit: a `2026.12` file on `2026.12`.
2. `check` that file. The `mcu_id` must be that of the board on the bench, and not a retired one.
3. A fresh `diff all` of what is on the quad **now**, even if it is "broken". Save it. If the CLI gives nothing any more, say so and let the user decide.
4. Propellers off. Tell the user in one sentence what will be overwritten, and wait for a clear yes.

## Load

1. New CLI connection. Load the file with the CLI's load-from-file button, or paste all of it. It starts with `batch start` and `defaults nosave` and ends with `save`.
2. Read the answers. **Compare every `aux` answer with its line in the file:** a wrong one gives no error, and can be an ARM switch. If one differs, the quad may have saved it already: propellers stay off, correct the line in a copy and load that. Any `###ERROR`: the `save` refuses and the quad does not restart. Type `exit`, correct the line in a **copy**, load the whole copy again. No second `save`, no `batch end`.
3. **It must restart by itself.** No restart, nothing saved.
4. New CLI connection, `diff all`, `check`, then `compare` with the file that was loaded. Every difference needs an explanation.
5. Bench check, **without propellers**, each point confirmed by the user:
   - the 3D model in the App follows the quad on all three axes (nose down is nose down), and level is level
   - each motor: right position, right direction, RPM shown if bidirectional DShot is on
   - receiver: channels move the right way; every mode switch does what it should, ARM above all
   - failsafe: radio off, the motors stop
   - OSD visible in the goggles, battery voltage right
6. Power off completely, USB and battery, before the first flight. Then a short hover.
7. Save the new `diff all`, add the README row.

## To another board, or another quad

- Work on a copy: `YYYY-MM-DD-restore-onto-<version>.txt`. Files with `restore-onto` in the name are prepared copies; the script never counts them as backups.
- Remove the lines `acc_calibration` and `mcu_id`. The calibration belongs to one board. The CLI ignores `mcu_id`, but it makes the copy look like a backup of the other board.
- Another board **type**: do not load the file as a whole. `resource`, `timer`, `dma`, `serial`, `board_name`, `manufacturer_id`, `align_board_...`, current and voltage scales belong to the old type. Take over rates, modes, OSD and, on the same frame, the tune, in blocks.
  If the other board runs an **older** version, look at the `aux` lines first: see "Look at every `aux` line" below.
- Another gyro on "the same" board can sit turned by 90 degrees. The 3D model check above decides.
- Afterwards calibrate the accelerometer on a level table (in the App of December 2026: the button is on the **Sensors** tab), then a new `diff all`.
- A board that is replaced: in `fleet.json` move its `mcu_id` from `controllers` to `retired`, with the reason, and add the new one (setup-fleet). Its old files stay where they are.

## Another Betaflight version

**What survives a flash.** With "full chip erase" nothing. Without it, all settings are still lost if the version of the stored data changed in any one group. That was so from 2025.12 to 2026.6 and from 2026.6 to 2026.12.
So plan every change of version as: save, erase, flash, restore.

1. **Save, each in its own file:** `version`, `options`, `status`, `diff all`, `dump all`. Also the blackbox log, if it is wanted.
2. **Look for changed defaults.** A setting at the old default is not in the `diff all` and silently takes the new one. Compare the defaults in the source of both versions. The `dump all` shows the old values.
   Known from 2025.12.5 to 2026.6.2: `d_max_gain` 37 to 0, `d_max_advance` 20 to 35, `ledstrip_visual_beeper` OFF to ON.
   Put the old values that matter into a copy named `YYYY-MM-DD-restore-onto-<version>.txt`, inside the right profile. Never edit the backup.
3. **Look for new names and ranges.** Every `set` name in the file must exist in the new source. Known: battery settings move into `battery_profile 0` in 2026.6; `serial` is translated in 2026.12 into names like `osd_uart`, `vtx_uart`, `msp_2_uart`,
   with a `# WARNING`, which is no error. The compare then shows the old and the new name.
   **Look at every `aux` line.** Its second and its last number are modes: each must exist as `permanentId` in `msp_box.c` of the target version. An unknown mode gives **no error**. After `defaults nosave` the slot is empty,
   so the line becomes mode 0 = **ARM**, on that channel and range, and `save` succeeds (`cliAux` in cli.c, 4.5.2 and 2026.12.2). Take such lines out of the copy.
   New modes: 55 CHIRP is in 2025.12.5 but not in 4.5.2; 56 AUTOPILOT and 57 WP CAPTURE are in 2026.6.2 but not in 2025.12.5; 58 LAUNCH is in 2026.12.2 but not in 2026.6.2.
4. **Flash the right target with the same build options,** OSD (Digital or analog) and receiver type above all, with full chip erase.
   Without the digital OSD option the restore looks fine and the goggles show nothing.
5. On the empty quad: `version`, `options`, `status`. Is the gyro found, are the options there? If not, build again; do not restore.
6. Load the prepared copy from the CLI as above. Do not use a restore button that appears after flashing: it loads the old backup without your additions, and in the App of October 2026 it did not stop at errors.
7. `compare` the new `diff all` with the file that was loaded. Expected are only the version, renamed settings and the lines you added.

**The way back:** the old version with the old build options, and the **unchanged** old `diff all`. **Never load a file from a newer version on an older one:** its `aux` lines can turn into ARM switches without any error (step 3). Keep that file marked "for going back" in the README.

**One change at a time.** Betaflight, ESC firmware and receiver firmware on different days, with a flight in between. Otherwise nobody knows what caused a new problem.

## Traps on the bench

- After a session in an ESC configurator the motors may stay dead until the quad is restarted (fixed in 2026.6).
- On some boards the lost-model beacon stays silent for the rest of a power-on that once had USB (fixed in 2026.6). Switch off completely after every USB session.
- The Betaflight App 2026.6.2 could turn the final `save` of a paste into `ave`. Then the quad does not restart and nothing is saved. App 2026.12.2 has this fixed.
