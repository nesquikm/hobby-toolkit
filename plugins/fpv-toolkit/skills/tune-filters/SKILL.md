---
name: tune-filters
description: >-
  Finds vibration in Betaflight blackbox logs and says where it comes from: motors and propellers (moves with motor speed), the frame or a loose part (stays at one frequency),
  or an oscillation of the whole quad. Mechanical causes come first, then small, reversible changes of RPM filter, dynamic notch and low-pass filters, calculated before they are typed.
  Use it for "my motors get hot", "it buzzes", "jello in the video", "find the resonance", "what is this peak at 140 Hz", "which filter settings", "can I filter less", "set the dynamic notch",
  "is one propeller bad". Not for P, I, D or feedforward values (tune-pids), not for the cause of a crash (explain-crash), nor for a general flight report (read-log).
argument-hint: "[blackbox log] [what you see, hear or feel]"
---

# Find vibration, then set the filters

You read logs and calculate. No script here writes to a quad. The user looks at the hardware, flies and types the settings.

## The rules that prevent burnt motors and a crash

1. **Hardware first.** A filter hides a bent propeller or a loose mount from the controller. It repairs nothing.
2. **A new line on unchanged settings is a hardware fault until something else is shown.** Do not answer it with settings.
3. **Never fly without a low-pass on D.** Motors can burn, and the quad can fly away when it is armed. The least is two PT1, or one of second order, and not wider open than in the official presets.
4. **Never copy filter values to a quad without a working RPM filter** from one that has it. `dshot_bidir = ON` is not enough: the log must contain motor speeds.
5. **One group of filters per flight, small steps.** Backup before (backup-quad), a hover of 10 to 30 seconds close to the ground, land, feel all four motors, listen for grinding. Too hot to hold: undo.
6. **One good flight after a change proves nothing.** Loose parts come and go. Fly several times, or go back once and see the fault return.
7. **Filters and PID values never in one step.**

## Commands

They need [uv](https://docs.astral.sh/uv/), which brings numpy. A full 16 MB log takes about ten seconds.

```bash
N="${CLAUDE_PLUGIN_ROOT}/scripts/noise.py"
uv run -q --script "$N" sources "<file>"                             # where does the vibration come from
```

```bash
N="${CLAUDE_PLUGIN_ROOT}/scripts/noise.py"
uv run -q --script "$N" filters "<file>"                             # what the filters in the log do, what they can reach, dangerous settings
uv run -q --script "$N" filters "<file>" --set "<name>=<value>"      # the same, beside what a change would do. Repeat --set for more values
```

```bash
N="${CLAUDE_PLUGIN_ROOT}/scripts/noise.py"
uv run -q --script "$N" compare "<old>" "<new>"                      # before and after a change
```

A file can hold many logs: without `--log N` the longest one is taken (`--log-old` and `--log-new` for `compare`).
The skill read-log lists the logs of a file with their numbers.
Exit code 0 nothing found, 1 something to read, 2 wrong use, an unreadable file, or no numpy. Explain every line with `!`. "Cannot tell", "undecided" and "not enough data" are normal answers: pass them on, do not guess past them.

Read `${CLAUDE_PLUGIN_ROOT}/references/filters.md` before you explain a line, propose a value, or work with a firmware other than the one of the last answer.

## 1. Which log

- Good: a normal flight of 1 to 3 minutes with calm hover and **slow throttle ramps**, without a chirp. In a steady hover nobody can tell a motor from a frame: the speeds must change.
- 800 frames a second show up to 400 Hz. That finds oscillations and bad propellers of small quads. For filter work and for 2x and 3x of the motor speed ask for 1600 to 2000 or more. read-log has the logging lines.
- Faster vibration is **folded down** and appears at a wrong, lower frequency. The script checks harmonics for that; it cannot see what turns too steadily.
- No log, only hot motors or a buzz? Do step 3 without one, then ask for a log. Do not send settings.

## 2. What the script says

Run `sources` first, always. Then:

| Result | Meaning | Next |
|---|---|---|
| WRONG motor_poles | the RPM filter works at wrong frequencies | count the magnets in the bell, correct this alone, fly again. Other findings can wait |
| motor N STANDS OUT | propeller, shaft or bell of that motor | step 3, or a new propeller. Or swap it, **only with a motor that turns the same way** (the diagonal one on most quads; a wrong one flips the quad at take-off): if the line moves along, it is the propeller |
| SUSTAINED OSCILLATION | the whole quad shakes at one frequency | step 3 **now**, no more long flights. Soft or loose part and control loop look the same in one log, and it is often both |
| FIXED LINE | stays while the motors change speed: a part that rings | step 3, then the dynamic notch |
| MOTOR HARMONIC, folded | 2x or 3x of a motor, seen at the wrong place | no frame resonance. The RPM filter takes care of it |
| UNDECIDED | the log cannot tell | a better flight (step 1) |
| weak line | was always there, harmless today | write down its frequency. **A frequency that falls from log to log means a mount gets softer** |
| bursts | short ringing, with times | take-off and a knock ring once. Coming back in the middle of the flight is a fault |
| broad shaking 20 to 100 Hz | prop wash, wind, hard sticks | no filter cures that. tune-pids |
| bench spin | not a flight | proves nothing, also not that the quad is healthy |
| none found | nothing in the range that was searched | pass on that range: nothing under 30 Hz, and not where the motors turn. An oscillation at motor speed stays unseen |

Motor numbers are those of the App. The place ("rear right") is that of the default motor order: check it if the quad has another one.
A big 1x alone is no fault: quads with a strong motor line fly well when the RPM filter works. Look at the gyro **after** the filters and at one motor against the others.

## 3. Mechanical check, propellers off for all of it

Ask for these one by one, and for photos if the user is not sure:

1. Propellers: nicks, bent blades, cracks at the hub, right type and direction. New ones cost less than a search.
2. Motors: hair or thread on the shaft, play, a bell that scrapes. Turn each by hand and compare the four.
3. Every screw of motors, arms and stack. Motor screws must not touch the winding.
4. Soft mounts: rubber of the stack, of the camera or the canopy. **Worn rubber looks normal.** Is each piece in its seat? Are all of them the same age?
5. Does anything touch the flight controller or press on the frame: wires, lipo lead, antenna, receiver?
6. Cracks in the frame, also under the motors.

Change **one** thing, fly the same flight, `compare`. If the line moves or dies, that part took part in it. If two things were changed at once, say that nobody knows which one helped.

## 4. Filters, in this order

Only when step 3 is done and flights still show a reason. "Leave it" is a good answer: defaults with a working RPM filter fit most quads.

1. **RPM filter.** Works at all? Right `motor_poles`? Then leave three harmonics on, unless a fast log shows that one is missing; its weight can then go to 0.
2. **Dynamic notch.** For lines that stay. `filters` says if a notch can settle there. One or two notches with a working RPM filter. The range must begin **more than one search step** below the line (the script prints the step).
   - Do not chase a line below 100 Hz with a notch: it costs delay where the quad is controlled. Repair it.
   - Raising `dyn_notch_min_hz` or narrowing the range means that a propeller bent tomorrow is not caught. Say so.
3. **Gyro low-pass.** `gyro_lpf1` off is normal with a working RPM filter. `gyro_lpf2` stays on when the PID loop is slower than the gyro.
4. **D low-pass**, last and most carefully: the biggest delay, and the protection of the motors. At most 10 % per step.

"Can I filter less?": only if `sources` is clean, the motors stay cool, and `filters --set` shows what is gained. A tenth of a millisecond is not felt. More filtering means more delay, which can itself bring oscillation.

Calculate each step with `--set` before you propose it. Tell the user delay and noise, before and after, in one sentence, and name the worst case with the dynamic notches when it changes. **"Far too much delay" or "WRONG for this quad" is a no:** do not give these lines.

## 5. The lines

By the rules of backup-quad: a fresh `diff all` saved first, names and ranges checked for that firmware, `batch start` ... `save`, then a new `diff all` as proof.

- **The slider trap:** while `simplified_gyro_filter` or `simplified_dterm_filter` is ON, the next use of the sliders overwrites typed low-pass values. Give `set simplified_gyro_filter = OFF` (or `set simplified_dterm_filter = OFF`) together with them, and say that this slider is then off.
  Typing only `set simplified_gyro_filter_multiplier = ...` changes nothing until `simplified_tuning apply`, which also rewrites the PID values of every profile whose PID sliders are on. Avoid it.
- **D filters belong to the PID profile:** put `profile N` of the profile that was flown before them, and go back to the stored one at the end. Gyro, RPM and dynamic notch settings are the same for all profiles.
- `gyro_lpf1` and `dterm_lpf1` are off only if the static value **and** `..._dyn_min_hz` are 0. With a `dyn_min` above 0 the static value does nothing, with one exception: before 2026.6 a BIQUAD `dterm_lpf1` is off when its static value is at or above half the PID rate (the script says so).
- The cutoff of a static notch is its lower edge in Hz, not a width.
- **Always give the undo lines too:** the same names with the old values from the saved `diff all`, with the old slider state. A name that is not in the `diff all` stood at its default.
- After `dshot_bidir = ON` an ESC that sends no speed keeps the quad from arming, and the firmware can switch it off again: read it back after the save.

## 6. Afterwards

Short hover, land, feel the motors, then the same flight as before with the same propellers and a full battery. `compare` old and new. It warns about a different motor speed or another controller. A bad motor or a wrong `motor_poles` shows only in `sources`: when it says so, run that too.
Better on paper and worse in the air: undo. Write down what was changed, the date and both log names.

## What was tested where

- Real logs came only from one 75 mm whoop design, almost all with Betaflight 2026.6.2 and 2026.12.2: 12 of its 13 flights with a known oscillation were named, the 13th (under 4 seconds) was called undecided, and no healthy flight was called faulty.
  **The limits were set on these same logs.** On a 5 inch or 7 inch quad treat them as a first guess and compare with that quad's own good log.
- Three public logs of other quads at 2000 frames a second: nothing false was reported. No known fault was among them.
- All other cases (fixed line without oscillation, folded harmonics, wrong `motor_poles`, a missing field, a gap): invented logs.
- Only quads with four motors.
- Filter numbers: formulas from the source of 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2, delay compared with real logs (0.03 to 0.5 ms more in reality, because nobody knows where the dynamic notches stood). **No filter advice from here was flight tested.**

## Report

Say what was found, how sure it is and why, which hardware to look at first, what you suggest (or that nothing should change), the lines with their undo, and what the next flight must show. Leave out names and numbers of controllers in a public place.
