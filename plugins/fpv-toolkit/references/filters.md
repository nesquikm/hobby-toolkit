# Vibration and filters

For the skill tune-filters. How `noise.py` decides, what the signs are worth, and what each filter setting does. Facts about Betaflight were read in the source of 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2. For another version, read them again there.

## Contents

1. How `sources` works, and its limits
2. Which source has which sign
3. Mistakes that were made with real logs
4. The filter chain
5. The settings
6. Differences between versions
7. Dangerous changes
8. Values in the official presets

## 1. How `sources` works

- **Fields.** `gyroUnfilt` is the gyro before all filters of Betaflight, but after the low-pass inside the gyro chip. `gyroADC` is after all gyro filters. `eRPM` exists only with bidirectional DShot. Rotation in Hz = logged eRPM x 100 / 60 / (`motor_poles` / 2).
- **Rate.** Measured from the time stamps. The header can be 2 % off, and so can the median step. With a 3.2 kHz loop at `1/4` the steps are uneven. The script puts every sample at the loop in which it was taken, so no line moves or shrinks.
  Weak copies (about a tenth, close to the highest visible frequency up to a fifth) can stay some steps of the logging pattern away from a strong line or from its mirror image: they are called "probably not real".
- **Folding.** The log keeps every n-th value without a filter. A vibration above half the log rate appears at |f - rate|. A folded harmonic can move up or down when the motor gets faster.
- **Windows** of 1 s (0.5 s in a short log), half overlapping, only while the motors turn at flying speed, never across a gap or a chirp. In flights over 12 s the first 3 s and the last second are left out.
- **Motors.** The angle of each motor is added up from its speed, and all motors are fitted at once. So two motors 5 Hz apart are told apart. It needs moments in which all four differ by 2 to 3 Hz.
- **Lines.** In each window the place where each motor turns is taken out. What still stands out of the average is a line. Then: does it move like 2, 3 or 4 x a motor, directly or folded? Does it stay while the motors change? Do the motor speeds and the accelerometer swing with it?
  Nothing below 30 Hz is searched, and an oscillation in the range in which the motors turn is hidden by them. The script prints both limits.

**Limits, all of them start values.** They were set on logs of one 75 mm whoop design with 12 pole motors:

| Decision | Limit | What the logs showed |
|---|---|---|
| height of a line | dB above the median between 0.6 and 1.5 x its frequency, motors taken out | |
| sustained oscillation | 25 dB, 3 deg/s rms, in 25 % of the windows, coherence 0.90 with the motor speeds and 0.95 with the accelerometer | faults 34 to 51 dB and 6 to 42 deg/s; healthy flights at most 17 dB and 1.4 deg/s below 200 Hz (one line of 22 dB in a tenth of the windows) |
| a line worth a `!` | 15 dB and 3 deg/s rms | no healthy flight had both |
| one motor stands out | 2.5 x the second, 10 deg/s, the same motor at two window lengths | the one known bad motor: 4.8 x and 2.6 x. Healthy flights at most 2.5 x and 2.2 x: a thin margin. Two very quiet public logs reached 2.9 x and 2.7 x with 1 to 3 deg/s, which the size limit stops. One flight with a strong oscillation reached 2.8 x and 2.9 x, so during an oscillation this is only mentioned. One log of a quad held in the hand was flagged too, and nobody knows if rightly |
| log too slow | under 100 Hz visible: no answer. Under 200 Hz: a warning | not taken from logs |
| no flight | gyro under 20 deg/s and the accelerometer nearly still | bench spins 3 to 18 deg/s, one flight more than 200 |
| wrong `motor_poles` | the motor line is 6 dB or more at another ratio and missing at 1.00 | a wrong number written into 24 flights was found in 23, in the other the speed was too steady. Half or double the magnets is not recognised |

Height decides, not coherence: healthy flights reach 0.97 with the motor speeds, because the controller answers every movement.

**What one log cannot show:** which part is loose; whether a soft part or the control loop came first. In a sustained oscillation the phases of P, D and the motors always fit together, whatever the cause. "D is the biggest term" describes the tune, not the reason. Only a change of one thing helps:
a line that moves or dies after a mount was changed had that mount in it; a line that shrinks strongly with 20 % less D stood at the limit of the loop; one that stays the same comes from outside.

## 2. Signs

| Fault | Sign in the log | Trust |
|---|---|---|
| wrong `motor_poles` | motor line at 0.857 or 1.167 x the speed (12 and 14 mixed up) | high |
| nicked, bent, unbalanced propeller; hair; bent shaft | 1x of one motor several times the others | medium: they all look the same |
| loose part, soft mount, camera, canopy, stack | fixed line, mostly on one axis; frequency falls as rubber wears | high that something moves, low on which part |
| wire that touches or pulls on the flight controller | the same picture | low, needs a test with the wire moved |
| loose arm | 2x grows | low, from bench tests of others; needs a fast log |
| loose motor | broad noise under 70 Hz at idle, strong 1x and 2x at speed | low, from the same tests |
| bad bearing | broad noise, no clean line | low: turn it by hand |
| prop wash | broad 20 to 100 Hz in descents and after throttle cuts | medium |

**There is no trustworthy table of resonances by frame size.** Published ranges contradict each other. Compute 1x from the log, and compare each quad with its own good flight.

## 3. Easy mistakes

- Taking one clean flight after a change for a proof. A fault can pause and come back.
- Changing several parts at once. Then nobody can say which one was guilty.
- Trusting a look at the rubber. Wear cannot be seen; a line whose frequency falls from log to log can.
- Taking what makes a fault stronger for its reason. A cable that pulls at the board can do that to an oscillation with another cause.
- Planning a notch below 100 Hz for a loose part. Repairing the part costs no delay.
- Taking a bench run for a clean flight.

## 4. The filter chain

Gyro chip low-pass -> `gyroUnfilt` -> gyro low-pass 2 (at the gyro rate) -> RPM notches -> static notches -> gyro low-pass 1 -> dynamic notches -> `gyroADC` -> P, I and D.
D only: D notch -> D low-pass 1 -> D low-pass 2 -> difference. So D has the delay of both parts.

Delay at 50 Hz, 8 kHz loop, calculated:

| Filter | ms |
|---|---|
| PT1 at 500 Hz / 250 Hz | 0.32 / 0.63 |
| D low-passes, defaults, half throttle | about 2.2 |
| D low-passes, defaults, no throttle | 2.9 |
| 12 RPM notches, Q 500, motors at 200 Hz | 1.2 |
| one notch at 100 Hz, Q 300 / Q 500 | 0.70 / 0.42 |
| one notch at 200 Hz, Q 500 | 0.17 |

**RPM filter:** a notch at 1, 2 and 3 x each motor, on every axis. Off below `rpm_filter_min_hz`, full depth `rpm_filter_fade_range_hz` above it. With a fade range of 0 the notches of slow motors stay parked at `min_hz` at full depth.
**Dynamic notch:** looks for the biggest peaks in steps of `bin` Hz (18.5 Hz with an 8 kHz loop and `max_hz` 600). It finds nothing right above `min_hz`: up to one step is lost, how much depends on rounding, and the script prints where it begins. A notch without a peak stays at its last place and still costs delay.
It is off with a PID loop slower than 2 kHz, without any message.

## 5. The settings

| CLI name | Range | Default | Remark |
|---|---|---|---|
| `dshot_bidir` | OFF, ON | OFF on most boards | needed for the RPM filter |
| `motor_poles` | 4 to 255 | 14 | magnets in the bell. Small motors often have 12 |
| `rpm_filter_harmonics` | 0 to 3 | 3 | 0 = off |
| `rpm_filter_weights` | three numbers, 0 to 100 | 100,100,100 | depth of 1x, 2x, 3x |
| `rpm_filter_q` | 250 to 3000 | 500 | 5.00. Higher = narrower, less delay |
| `rpm_filter_min_hz` | 30 to 200 | 100 | lower for big, slow propellers |
| `rpm_filter_fade_range_hz` | 0 to 1000 | 50 | |
| `dyn_notch_count` | 0 to 5, from 2025.12 to 7 | 3 | per axis |
| `dyn_notch_q` | 1 to 1000 | 300 | |
| `dyn_notch_min_hz` | 20 to 250 | 100 | |
| `dyn_notch_max_hz` | 200 to 1000 | 600 | lower = finer steps, slower |
| `gyro_lpf1_static_hz` | 0 to 1000 | 250 | only counts if `gyro_lpf1_dyn_min_hz` is 0 |
| `gyro_lpf1_dyn_min_hz`, `gyro_lpf1_dyn_max_hz` | 0 to 1000 | 250, 500 | follows the throttle |
| `gyro_lpf2_static_hz` | 0 to 1000 | 500 | |
| `gyro_notch1_hz`, `gyro_notch1_cutoff` | 0 to 1000 | 0 | and `gyro_notch2_...`. Only for a line that never moves |
| `dterm_lpf1_static_hz` | 0 to 1000 | 75 | per PID profile, like all `dterm_` |
| `dterm_lpf1_dyn_min_hz`, `dterm_lpf1_dyn_max_hz` | 0 to 1000 | 75, 150 | |
| `dterm_lpf2_static_hz` | 0 to 1000 | 150 | |
| `simplified_gyro_filter`, `simplified_dterm_filter` | OFF, ON | ON | the sliders |

Types (`gyro_lpf1_type` and so on): PT1, BIQUAD, PT2, PT3. `yaw_lowpass_hz` filters only P of yaw. The gyro chip's `gyro_hardware_lpf` stays at NORMAL.
A static notch with a cutoff at or above its centre is off. A `dyn_min` above its `dyn_max` is set to 0, and the static value counts.

## 6. Differences between versions

- **4.5:** a gyro PT2 or PT3 (low-pass 2, and low-pass 1 when static) really cuts at 0.64 or 0.51 of its number. Corrected in 2025.12, so the same number filters less after an update.
- **Before 2026.6:** a BIQUAD as `dterm_lpf2` at or above half the PID rate switches `dterm_lpf1` off.
- **2026.6:** the dynamic notch is off at a PID loop of exactly 2 kHz. Some `max_hz` values make the search steps wider (12.3 instead of 11.1 Hz with an 8 kHz loop and `max_hz` 400). Both corrected in 2026.12.
- **Before 2026.12:** a very low `dyn_notch_min_hz` (first search step, about 25 Hz with the defaults) can freeze the notches.

## 7. Dangerous changes

| Change | Verdict |
|---|---|
| no D low-pass | never |
| only one PT1 on D | no |
| D low-passes wider open than the first preset below | no. The script adds up what they let through from 100 to 800 Hz |
| gyro low-pass 1 off, RPM filter works | normal |
| gyro low-pass 1 off, no RPM filter | no |
| gyro low-pass 2 off, PID loop slower than the gyro | no: noise folds down inside the quad |
| both gyro low-passes off | only if several logs show a clean quad |
| no dynamic notch | only if nothing rings, and a bent propeller is then on its own |
| `dyn_notch_min_hz` under 80 | follows real movement; more delay |
| Q above 750 | misses lines that move. Official pages name limits from 750 to 1000 |
| values outside the presets below | needs a reason |

## 8. Values in the official presets

Betaflight 2026.12 presets, read on 2026-12-29. They are sorted by how clean the quad is, not by size.

| Preset | Gyro low-pass | RPM Q | Dynamic notch, count / Q | D low-pass 1, low-pass 2 |
|---|---|---|---|---|
| RPM, very clean | 1 off, 2 at 1000 | 750 | 1 / 500 | 82 to 165, 165 |
| RPM, clean | 1 off, 2 at 875 | 650 | 1 / 300 | 78 to 157, 157 |
| RPM, normal | 1 off, 2 at 500 | 500 | 2 / 450 | 75 to 150, 150 |
| RPM, noisy (7 inch and more) | 1 off, 2 at 250 | 450 | 2 / 400 | 63 to 127, 127 |
| RPM, very noisy (10 inch and more) | 1 off, 2 at 125 | 350 | 2 / 350 | 60 to 120, 120 |
| no RPM, clean | 1 at 250 to 500, 2 at 500 | - | 4 / 350 | 67 to 135, 135 |
| no RPM, normal | 1 at 150 to 300, 2 at 300 | - | 5 / 350 | 60 to 120, 120 |
| no RPM, very noisy | 1 at 125 to 250, 2 at 250 | - | 5 / 300, from 80 Hz | 45 to 90, 90 |

Sources: [firmware presets](https://github.com/betaflight/firmware-presets), [4.3 tuning notes](https://betaflight.com/docs/wiki/tuning/4-3-Tuning-Notes), [RPM filter](https://betaflight.com/docs/wiki/guides/current/DSHOT-RPM-Filtering).
