---
name: explain-crash
description: >-
  Finds out from a Betaflight blackbox log why a quad crashed, fell, flipped, flew away or disarmed in the air: builds a timeline of the last seconds and weighs radio loss, power loss,
  a stopped motor or ESC, a frozen gyro, oscillation, a collision and pilot input against each other. Says what the log proves, what it only suggests, and what it cannot show, and what to check
  before the next flight. Use it for "why did it crash", "it fell out of the sky", "was it a failsafe or a desync", "a motor stopped in flight", "it flipped on takeoff", "it disarmed by itself", "flyaway".
  Not for a general look at a flight that went well (read-log), nor for shaking or hot motors without a crash (tune-filters).
argument-hint: "[blackbox log] [what the pilot saw]"
---

# Explain a crash

You read a log file. Nothing here talks to the quad or changes a setting.

## The rules that matter most

1. **Never name one cause as certain.** The log shows what the flight controller measured, not why. Say "fits best", give the evidence for and against, and say what is missing. "The log cannot tell" is a good answer.
2. **Only what came before the first abnormal moment can be a cause.** After an impact gyro, motors and even the radio go wild. That is the result.
3. **A field that was not logged is "cannot tell", never "was fine".** The script lists what is missing: repeat that to the user.
4. **Propellers off** for every check on the bench. No flight until the checks below are done, also if the log looks harmless.
5. **Never erase or change the log.** Keep a copy before the flash of the quad is erased.
6. No tuning advice from a crash log. A changed PID does not repair a loose wire.

## Commands

Shell variables do not survive between Bash calls, so start every call with this line. If permission rules refuse variables, write the full path instead.

```bash
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

```bash
python3 "$S/bbl.py" list "<file>"                               # every log in the file: length, how it ended, damage
python3 "$S/crash.py" "<file>" --log 1                          # first abnormal moment, timeline, causes
python3 "$S/crash.py" "<file>" --log 1 --seconds 6              # a longer timeline, up to 30 seconds
python3 "$S/crash.py" "<file>" --log 1 --at 3.0 --seconds 2     # another moment of the same log, for example a knock that it survived
```

`crash.py`: exit code 0 no crash found and nothing to read, 1 something to read, 2 wrong use or unreadable. Read the whole output, also the lines with `!`.

- **One file often holds many logs, one for each arming.** Without `--log` the longest is taken, and the crash is often in a short one. Look at all that `list` shows, above all the last ones. A log that is a crash flip (turtle mode) says so: the crash is in the log before it.
- The script calls the end a touch-down if the throttle was cut first, the knock came later and the quad did not tip over. If the user says it was a crash, believe the user and use `--at`.
- "Disarmed with the motors still at 30%" is no crash sign: ordinary flights end like that too. It only means that the log cannot show what came next.

## 1. Ask the pilot

Ask before you explain, in one message, and only what is not known yet:

- What did you see and hear, in which order? Did the video go black, freeze, or stay good until the ground? Did the motors stop, scream or stutter?
- Were you flying a trick, near a branch, a wall or another quad?
- Did you disarm, or did it disarm? Which switches did you touch? Which switch is set to FAILSAFE, GPS RESCUE or crash flip?
- Did the radio or the goggles warn of signal or battery? How old is the pack, how long had you flown?
- What was changed since the last good flight: propellers, motor, soldering, firmware, settings?
- Where was it found, was the battery still plugged in, did it still beep?

## 2. Read the log

1. `list`, choose the log, then `crash.py`.
2. Check the first abnormal moment in the timeline yourself: which column moved first? Compare what the sticks asked, the setpoint and the gyro. If the gyro follows the setpoint until a sudden jump, the quad was under control until then.
3. Read `${CLAUDE_PLUGIN_ROOT}/references/crash-signs.md` for each cause that is not ruled out. It says what each sign proves and what looks the same.
4. Put the pilot's answers beside the causes. A black picture together with a log that stops supports power loss. A good picture to the ground speaks against it.

**Traps, all from the firmware source:**

- A lost radio link with the default failsafe procedure (DROP) **never shows a failsafe phase**. It shows as "no receiver signal" for about 1.5 s, then the disarm.
- Disarm reason `failsafe` alone is no proof of radio loss: a failsafe switch and a GPS rescue that gave up write the same.
- A motor speed that stands still may be a dead ESC: the controller keeps the last good value. A steady value for some hundredths of a second is normal.
- Disarm reason `landing` can come in the air, most easily with altitude hold. Ask where the quad was.
- A log without an end was cut by a full flash, by a power loss, or by a controller that hung. The script looks at what stands behind the last frame. On an SD card, that says little. **"The flash was full" is an all-clear, so give it only when the script says FITS WELL** or `flash_info` shows a full memory. Otherwise check battery, plug and solder joints as after a power loss.
- **Fly-away:** the log shows whether the quad followed the sticks, whether the radio was there and which modes were on. It does not show where the quad went, and the script never prints a position.

## 3. Before the next flight

Propellers off, and the battery unplugged except where a check needs power. Before it is plugged in again: look for cut wires and bare metal that touches. Give only the checks that belong to causes that are not ruled out, then the last line for everybody.

| Cause | Check |
|---|---|
| Radio link | antenna and its plug, receiver wires, power of the receiver. With the quad on the bench: switch the radio off and see that failsafe comes. Read the telemetry log of the radio if it keeps one: link quality is not in the blackbox |
| Failsafe switch | Modes tab: which channel and range. Failsafe tab: what the switch does |
| Power | battery plug and leads, solder joints of the battery cable, capacitor. Pull gently at each wire. Look at the pack: dented, swollen or torn means waste, never charge it. Only a sound one: charge it under your eyes and look at each cell |
| Motor, ESC | turn each motor by hand: rough, tight, hair or wire inside, loose bell, bent shaft. Pull gently at the three wires. Then run each motor alone in the Motors tab and compare sound, speed and heat |
| Propeller | broken, loose, right type for the direction of the motor |
| Frozen gyro | firmware version first: use check-firmware. Then foam and screws of the flight controller |
| Oscillation | all screws, arms, mounts, motor bells, then tune-filters with the log of an earlier flight |
| Flip at take-off | motor order and direction in the Motors tab, propellers, board alignment: tilt the quad by hand and see that the 3D model in the Setup tab moves the same way |
| Everybody | after any crash: all four motors, propellers, arms, battery (a dented pack is waste: do not charge or fly it), camera and antennas. First flight low, short, over grass. Then land, disarm, and feel the motors |

If a settings change is really needed, it goes through the rules of backup-quad: a saved `diff all` first, one change, a short hover, and the lines to undo it.

## Report

1. One sentence: what happened first, and how sure that is.
2. The timeline in a few lines, in seconds before the end.
3. Causes that fit, with evidence for and against. Causes that are ruled out, and by what.
4. What the log cannot show, and what the pilot's answers changed.
5. The checks before the next flight. If nothing stands out, say so and give the checks for all causes that remain.

Do not repeat the name of the craft, the number of the controller or a place in public. `crash.py` leaves them out, but the name of the file often holds the craft name, and `list` prints that.

**What was tested:** ordinary flights, hard landings, knocks and small crashes in real logs of one 75 mm whoop design (Betaflight 2026.6.2 and 2026.12.2), and ordinary flights of other quads in six public logs (2025.12 beta).
**No real log of a failsafe, a power loss, a desync in flight, a lost propeller or a frozen gyro was available.** Those signs come from the firmware source and from bug reports, and were tested with invented logs only. So were logs of 4.5, with high resolution, and with six motors. Tell the user when a result rests on one of them.
