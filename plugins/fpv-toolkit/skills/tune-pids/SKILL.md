---
name: tune-pids
description: >-
  Plans and analyses a Betaflight chirp flight, where the firmware shakes one axis from slow to fast, and turns it into frequency response, stability margin and careful PID steps.
  Checks the build option, the switch and the logging first, rejects bad sweeps, and explains or questions the result of the App's Autotune tab. With a normal log it shows only how well the quad
  follows the sticks. Use it for "tune my PIDs", "chirp", "autotune", "is this autotune result safe", "phase margin", "bounce back after flips", "propwash", "it feels sluggish",
  "raise the master multiplier". Not for noise, hot motors or filters (tune-filters), not for a crash (explain-crash), nor for saving settings (backup-quad).
argument-hint: "[blackbox log] [what you want to know or change]"
---

# Tune the PIDs

You read logs and calculate. No script here writes to a quad. The user flies and types the settings.

## The rules that prevent a crash

1. **Tell the user before every first chirp flight: the first seconds of a sweep are a big, slow rocking.** The quad leans **up to 40 to 50 degrees in Acro**, 20 to 45 in Angle, and the user's own stick movement comes on top. It looks like a fault and is none.
   So: height, much free room on all sides, nobody near, little wind, steady throttle, only gentle corrections. **Switch off stops it at once.** A pilot who was not told can crash on the first sweep.
2. **CHIRP switch off before arming.** The firmware does not check that the quad flies: armed with the switch on, it shakes on the ground.
3. **Filters first.** Hot motors, a buzz, a new oscillation with unchanged settings: stop here, use tune-filters. A mechanical fault cannot be cured with PID numbers.
4. **Never press Apply in the App's Autotune blindly.** Read its numbers, calculate them here with `--try`, and type a small step by hand.
5. **One change per flight, 10 % for a gain, 15 % at most.** A backup before (backup-quad), a short hover after, land, feel all motors, then a normal flight.
6. **"More D is safer" and "less D is safer" are both wrong.** The best D depends on the quad. Let the script calculate it, and remember that more D also heats the motors, which a sweep does not show.
7. "Leave it as it is" and "cannot tell" are normal answers. Never copy gains to another quad, or the result of one axis to sliders that change all axes.

## Commands

They need [uv](https://docs.astral.sh/uv/), which brings numpy. A long log takes about ten seconds.

```bash
uv run -q --script "${CLAUDE_PLUGIN_ROOT}/scripts/chirp.py" sweeps "<file>"      # every sweep: axis, band, what disturbed it
```

```bash
uv run -q --script "${CLAUDE_PLUGIN_ROOT}/scripts/chirp.py" analyse "<file>"     # reserve of each axis, and what small changes would do
```

```bash
uv run -q --script "${CLAUDE_PLUGIN_ROOT}/scripts/chirp.py" analyse "<file>" --axis pitch --try p_pitch=42 i_pitch=75     # these gains, calculated
```

```bash
uv run -q --script "${CLAUDE_PLUGIN_ROOT}/scripts/chirp.py" follow "<normal flight>"     # a flight without chirp
```

`--log N` picks one log of a file that holds several. Exit code 0 nothing to read, 1 something to read, 2 wrong use, an unreadable file, or no numpy. Explain every line with `!`, `note`, `CANNOT TELL` and `RESULT`.
Read `${CLAUDE_PLUGIN_ROOT}/references/chirp.md` before you explain margins, judge an Autotune result, or when a sweep was rejected.

## Which way to go

| The user has | Do |
|---|---|
| a chirp log | `sweeps`, then `analyse` |
| an Autotune result | the P, I and D that the App proposes go into `--try`, one axis at a time |
| a normal log and a complaint | `follow`. It says how the quad follows the sticks, **not** how much reserve the loop has, and gives no gains. Then offer a chirp flight |
| only a feeling ("sluggish", "propwash") | ask for motors, props, screws and filters first, then a log |
| Betaflight 4.5 or older | there is no chirp. Say so. Do not guess gains from a normal log |

In a normal log of Angle or Horizon mode the curve is bent, because the setpoint already contains the quad's answer: only for comparing two flights in the same mode.

## Before a chirp flight

Go through this list with the user. Do not skip a line.

1. **The quad is sound:** it has flown normally, motors are cool after a normal flight, no oscillation, filters are settled.
2. **The build has chirp:** Betaflight 2025.12 or newer, built with the option `CHIRP` (`USE_CHIRP`, off by default). If the mode CHIRP is missing in the App's Modes tab, the option is missing. Flashing is a job of its own: backup-quad first.
   `chirp_lag_freq_hz` and `chirp_lead_freq_hz` must not be 0: that breaks the roll setpoint even with the switch off ([#16074](https://github.com/betaflight/betaflight/issues/16074), open on 2026-12-29).
3. **Backup:** a fresh `diff all`, saved with backup-quad. Write down the present values of the three settings below: they are the undo lines.
4. **Logging lines**, given by the rules of backup-quad (`batch start` ... `save`, names checked for that version):

   ```
   set debug_mode = CHIRP
   set blackbox_high_resolution = ON
   set blackbox_sample_rate = 1/2
   ```

   The log needs 1000 to 2000 frames a second: with an 8 kHz PID loop use `1/4`. Setpoint, gyro, PID terms, motors, sticks and debug must not be switched off (`blackbox_disable_...`).
5. **Room for the log:** empty the flash only after the old logs are saved. One whoop filled 16 MB in 220 seconds; two sweeps of three axes are 120 seconds plus the pauses.
6. **The switch:** CHIRP on a switch that stays where it is, set in the Modes tab. Propellers off: check there that only CHIRP moves with it.

## The flight

1. Say rule 1 again. Then arm with the switch off, climb, hover calmly.
2. **Acro gives the best signal.** In Angle it works too, but a shorter part can be used. Never change flight mode, PID profile or a gain during a sweep.
3. Switch on, hold throttle steady, let it run for the full 20 seconds, switch off. **The next switch-on is the next axis:** roll, pitch, yaw, then roll again. Also after a sweep that was broken off.
4. The first time: land after each axis and feel the motors. Too hot to hold: stop.
5. Two good sweeps for each axis. One is never enough.
6. Motors at the limit: use a smaller `chirp_amplitude_...`, never one above the default. A lower `chirp_frequency_end_deci_hz` (2000 = 200 Hz) is gentler and loses nothing that can be used.
7. Afterwards set `debug_mode` and the other two back to the noted values.

## Reading the result

- **Ms** is the main number: how much the loop enlarges a disturbance at its worst frequency. **Phase margin** is the second.
- The script says `good reserve` (margin 42 or more and Ms 1.8 or less), `usual`, or `LITTLE RESERVE` (margin under 35 or Ms over 2.3, in the middle of the sweeps). Three public Acro quads lie at 38 to 47 degrees and Ms 1.8 to 2.3, so `usual` is no fault.
  These limits are a choice made from a few quads, not a law.
- Good sweeps of one flight mostly differ by up to 4 degrees and 0.15 in Ms (once 0.3). Smaller differences are called `no clear difference`: do not sell them as an improvement.
- **Only the trusted band counts.** It ends at noise, or below `dyn_notch_min_hz`, where the dynamic notch follows the sweep. It is no measurement of noise: never take filter advice from it.
- `STOP` after the comparison of P: the log does not belong to the gains of its header. No result, find out why.
- A sweep says nothing about feedforward, and nothing about another throttle, battery or propeller.

## The App's Autotune

Good for: seeing the response as a picture, and a second opinion on how far P and I can go. State of 2026-12-29, look again before you repeat it:

- Its margin leaves D inside a closed inner loop. On the public Acro quads it shows about 72 degrees where the whole loop has 38 to 47. That is another cut of the loop, not wrong mathematics, but its targets push P and I up:
  [#5798](https://github.com/betaflight/betaflight-app/issues/5798), open, a developer is working on it.
- It lowers the D-term filter from the place where the sweep fades out, which is no noise measurement, and one axis changes the sliders of all: [#5258](https://github.com/betaflight/betaflight-app/issues/5258), open, with a report of a flyaway.
- A slider at 0 is read as 100, so feedforward that was off can come back: [#5812](https://github.com/betaflight/betaflight-app/issues/5812), open.
- Its Apply could write zero filter values ([#5757](https://github.com/betaflight/betaflight-app/issues/5757)): fixed in App 2026.12.1. Do not use it in 2026.6.

So: no Apply. If somebody already pressed it: do not fly. Fresh `diff all`, compare with the last backup, go back if unsure.

## Changing gains

1. Only if there is a reason: `LITTLE RESERVE`, or a real complaint. With `usual` or better and a quad that flies well, say: leave it.
2. Choose one step of 10 %, 15 % at most, for one axis. With little reserve go down with P and I first, unless the table shows a better way. Calculate it with `--try`. `TOO LITTLE RESERVE`, `less reserve` or `cannot tell` means: not this one.
   P and I together by the same share keep their balance. More D only with cool motors and after tune-filters.
3. **Raw values or sliders?** Read `simplified_pids_mode` in the newest `diff all`.
   - A step for one axis needs raw values: `set p_pitch = ...`. While the sliders are on, the next slider change overwrites them. `set simplified_pids_mode = OFF` keeps them; say that the user then works without sliders.
   - Whoever wants to keep the sliders: `set simplified_...` alone changes no gain. It needs `simplified_tuning apply`, which works on **all** PID profiles and also on filters. It moves more than one axis: calculate each with `--try`.
4. PIDs belong to a PID profile: put `profile N` of the profile that was flown before the lines, and go back to the stored one at the end. Check that the gains in the log's header are those of the newest `diff all`.
   The script compares only P with the frames. A changed I or D would not be noticed.
5. Give the lines and the **undo lines** together, by the rules of backup-quad. Fresh `diff all` after the restart.
6. Hover 10 to 30 seconds close to the ground, land, feel the motors. Then a normal flight, then a new chirp: the prediction must be proven. If it feels worse, undo; do not add a second change on top.

## What was tested where

- Public chirp logs of 2025.12 beta (six flights in Acro, five in Angle) and 2026.6 alpha (one, Angle), and one 75 mm whoop in Angle with 2026.12.2. For most of them the margins were compared with a second, independent calculation: within 3 degrees.
- One prediction was proven by a later flight: P and I 20 % lower with D 70 % lower, on one quad. **No other advice from here was flight tested.**
- `follow` ran on public logs and on logs of the same whoop design (2026.6.2 and 2026.12.2) in which the answer was mostly "cannot tell", which is normal for calm flying. Its curve was checked only on invented flights.
- Chirp logs of a released 2026.6, and a change of axis, gain or profile in the middle of a sweep: only invented logs.

## Report

Say which quad and firmware, how many good sweeps, up to which frequency they can be trusted, the numbers of each axis with their spread, what they mean, what you suggest (or that nothing should change), how sure you are, and what is only calculated. Leave out names and numbers of controllers in a public place.
