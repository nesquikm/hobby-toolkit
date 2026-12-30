---
name: read-log
description: >-
  Reads a Betaflight blackbox log (.bbl, .bfl) and says in plain words what is in it: which quad, firmware and settings, how many flights, how long, battery, current, motors, vibration,
  and whether the log is good enough to judge anything. Compares two flights to show whether a change helped, and says how to set up logging.
  Use it when the user gives a flight log without a special question, and for "read this log", "how was this flight", "is my quad healthy", "is one motor weaker", "is my battery worn out",
  "did the new props help", "compare these two logs", "which logging rate do I need", "why is my log empty".
  Not for the cause of a crash or a fall (explain-crash), not for noise and filter settings (tune-filters), not for PID values or chirp logs (tune-pids),
  and not for comparing settings files (backup-quad).
argument-hint: "[log file] [second log file] [what was changed between them]"
---

# Read a flight log

The scripts only read files. Nothing here writes to a quad, and this skill gives **no settings advice** except the lines for logging.

## Rules

1. **"Cannot tell" is a normal result.** A field that was not logged is not zero, and a clean report does not prove a healthy quad. Say what is missing.
2. **Never delete a log, and never tell the user to erase the memory before the copy was read** with `bbl.py list` here. An erased log cannot be made again.
3. **One flight after a change proves nothing.** A fault can come and go. Say "changed", not "cured", until the new state was flown again, or the old state once more.
4. **First ask if it is a flight.** Bench runs without propellers look very clean. The report says so when it can; a quad held in the hand can look like a short flight.
5. **Mechanics before settings.** New shaking with unchanged settings is a part that is loose, bent or worn until the opposite is shown. The log cannot show motor heat: ask the user to feel the motors.
6. **Private data:** a log can hold craft name, pilot name, the number of the controller and the GPS track. The scripts leave them out, but they print the file name, which often holds the craft name. Do not print them, and do not upload a log anywhere without a clear yes.

## Commands

Shell variables do not survive between Bash calls, so start every call with this line. If permission rules refuse variables, write the full path instead.

```bash
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

```bash
python3 "$S/bbl.py" list "<file>"                      # every log inside: length, firmware, how it ended, damage
python3 "$S/flight.py" report "<file>"                 # all logs in short, the longest one in full
python3 "$S/flight.py" compare "<old>" "<new>"         # settings that differ, the numbers side by side, a verdict
python3 "$S/bbl.py" header "<file>"                    # all settings stored in the log
```

One file often holds many logs: choose with `--log 3` (`report`, `header`), or `--old-log 1 --new-log 3` (`compare`; both may come from the same file). `flight.py` takes `--fleet "folder"` if the current folder is not in the fleet folder; it works without a fleet file.
Exit code 0 nothing stands out, 1 something to read, 2 wrong use or unreadable. Explain every line with `!`. A log of 16 MB takes about 10 to 20 seconds, a comparison of two such logs about twice that.

Names, units, versions and traps of the fields: `${CLAUDE_PLUGIN_ROOT}/references/log-fields.md`. Read it before you calculate anything yourself from `bbl.py csv` (raw numbers as a table).

## Read a report

Give the user the few things that matter in their words, then what the log cannot say.

- **Which quad:** by the number of the controller, from Betaflight 2025.12 on. Betaflight 4.5 does not log it: ask. The settings are those **at the start of the log**; the report warns if they were changed in flight.
- **Battery:** the voltage under load also depends on how hard the user flew. The resistance is a rough number for pack, plug and wires together. It says "worn out" only against an **earlier log of the same pack** on the same quad at a similar temperature. The sensors may be wrong: compare mAh with the charger.
- **Motors in steady hover:** one motor with more command at the **same** speed is weak itself: propeller, bearing, motor, ESC. More command **and** more speed is a corner that carries more: centre of gravity, a bent arm. A few percent are normal.
- **A motor at the top of its range:** with another one at the bottom the quad had no authority left. Without that, only thrust was missing. With `vbat_sag_compensation` the script cannot see every such moment and says so.
- **Tracking error:** in percent only where the user really moved the stick. It is no measure of the PID values. For that use tune-pids.
- **Shaking after the filters** counts more than before them: one 75 mm quad flew perfectly with strong motor vibration before the filters. The limits for `!` come from that one design. For any other quad an earlier good flight is the measure.
- **I term at its limit:** not a question of the I value. Look for a bent arm, a weak motor, or motors at their limit.

## Compare two flights

1. Ask what was changed, and if anything else was: propellers, battery, a crash, a repair. More than one change means no single cause.
2. Run `compare`. The header shows settings that nobody mentioned; name them.
3. **`TOO DIFFERENT TO COMPARE`** lists why: battery, motor speed, length, Angle or Air Mode, firmware. Do not read a success out of the numbers then. Ask for two flights in the same style with equally full packs.
   After new propellers another motor speed is normal. Then several flights with each kind are needed.
4. **`CHANGED`** means: the six pieces of one flight and the six of the other do not overlap. About 18 numbers are looked at, so one alone can be chance: of two pairs of real flights without any change, one pair had one such number. Several that fit together are a sign.
5. **`NOT CHANGED`** is an answer too: this pair of flights does not show it. Read the lines **`NOT COMPARED`** below it: with two logging rates nothing is said about vibration.
6. `THE SAME LOG TWICE`: the memory was not erased between two downloads. Choose the logs by number.

**4.5 and newer:** `d_min` became `d_max`, and D changed its meaning. The script compares what they do. Never copy these numbers by name.

## Set up logging

These lines are the same in Betaflight 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2. They follow the rules of the backup-quad skill: a fresh backup first, the user pastes them, a check after the restart.

```
batch start
set blackbox_device = <SPIFLASH or SDCARD>
set blackbox_mode = NORMAL
set blackbox_sample_rate = <from the table>
set debug_mode = NONE
save
```

**Fill in both `<...>` before the user gets the lines.** The device is the one in the backup. The rate comes from the table below: too fast only fills the memory. The loop time in microseconds is `looptime` x `pid_process_denom` in the header of an older log.
`SPIFLASH` is memory on the board, `SDCARD` a card. The undo lines are the old values from the backup. A `set blackbox_disable_...` that is ON in the backup takes fields away: gyro, unfiltered gyro, setpoint, PID terms, motors and rpm should all be logged. Bidirectional DShot must work for motor speeds.

`blackbox_sample_rate` divides the speed of the PID loop. The log shows vibration only up to **half** of its own rate, and faster vibration appears at a false, lower frequency.

| wanted | rate of the log | example with a 3.2 kHz loop | with 8 kHz |
|---|---|---|---|
| a general report, two flights compared | 800 to 1000 | 1/4 | 1/8 |
| tune-filters, tune-pids | 1600 to 2000 | 1/2 | 1/4 |

**How long the memory lasts:** measured with all fields, 800 per second fill about 30 kB each second, 1600 about 73, 2000 about 92 (the last two with a debug mode on). So 16 MB hold about 9, 3.7 and 2.9 minutes. The report prints this for the user's own log. The CLI command `flash_info` shows `FlashFS size` and `usedSize`.

Best flight for a report: 2 to 3 minutes, first 20 s of calm hover, then normal flying with some climbs. No flight for a log if something is loose or the motors were hot.

## The log is empty or cut

| what you see | look at |
|---|---|
| no log at all | `blackbox_device` is NONE, or this build has no blackbox, or the memory was already full before arming. Logging starts at arming, not at power-on |
| logs only sometimes, or gaps inside | the mode BLACKBOX sits on a switch (an `aux` line): the log pauses while it is off |
| "this is no blackbox log" and empty flash | the memory was erased, or nothing was recorded since |
| "no end mark" | the memory was full, the power was lost, or the controller stopped. Full memory: `usedSize` equals the size, or all copied files together are as big as the chip. Otherwise, if the quad was in the air: explain-crash |
| damaged places | a bad copy or a memory that was too slow. Copy again; for SD cards try a lower rate |
| every download starts with old logs | the memory was not erased. Harmless, but it fills up |

Copying: the Blackbox tab of the Betaflight App, or the CLI command `msc`, which shows the memory as a USB drive. **Propellers off.** Then run `bbl.py list` on the copy, and only then offer to erase.

## Which skill comes next

| the report says | next |
|---|---|
| more shaking than usual, hot motors, jello | tune-filters |
| the quad fell, disarmed by itself (reason failsafe can also be a switch), a motor reports no rotation, the log stops in the air | explain-crash |
| chirp sweeps in the log, or questions about PID values, and no open vibration problem | tune-pids |
| settings differ and nobody knows why | backup-quad |

Do not start their work here: name the finding and go on with that skill.

## Tested

With real logs of one 75 mm design, Betaflight 2026.6.2 and 2026.12.2, and two public logs of a 4S and a 6S quad with a 2025.12 beta. Only with invented logs: 4.5, high resolution, boards without a current sensor, weak or stopped motors, motor telemetry that fails, `vbat_sag_compensation`, crash flip. 2025.12.5 itself: only its source was read. The limits for `!` were set on the same real logs. No GPS, servo, wing or 3D-mode log was available. Not for INAV, EmuFlight or Rotorflight: the scripts refuse them.
