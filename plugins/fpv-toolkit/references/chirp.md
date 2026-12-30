# Chirp: what is measured, and what the numbers mean

For the skill tune-pids; the script is `chirp.py`. Facts about the firmware were read in the source of Betaflight 2025.12.5, 2026.6.2 and 2026.12.2 on 2026-12-29; "measured" means in logs.

## The sweep

With the mode CHIRP on, the firmware adds a sine to the setpoint of one axis. It runs from 0.2 to 600 Hz in 20 seconds, always the same time for each doubling: 1 Hz after 4 s, 10 Hz after 10 s, 100 Hz after 15.5 s.
The slow part moves the quad a lot, the fast part is only a buzz.

| Setting (in the PID profile) | Default | Meaning |
|---|---|---|
| `chirp_amplitude_roll`, `_pitch`, `_yaw` | 230, 230, 180 | size in deg/s, before a filter that makes the fast part about ten times smaller |
| `chirp_frequency_start_deci_hz`, `chirp_frequency_end_deci_hz` | 2, 6000 | tenths of a hertz |
| `chirp_time_seconds` | 20 | length |
| `chirp_lag_freq_hz`, `chirp_lead_freq_hz` | 3, 30 | that filter. Never 0 |
| `chirp_repeat` (2026.12 only) | 1 | repeats on the same axis while the switch stays on. Not in the header of the log |

- **Rocking, measured in the first 6 seconds:** Acro 39 to 49 degrees to one side and 28 to 40 to the other, in all eight cases that were looked at; in Angle on 2026.12.2 between 17 and 44, more when the pilot steered against it.
- **Angle mode:** 2025.12 and 2026.6 add the sine to the turn rate in every mode. 2026.12 makes it a target angle for roll and pitch in Angle: gentler, and with a shorter band that can be used.
- **Order:** the axis moves on when the switch goes off, also after a sweep that was broken off, also when disarmed. After yaw comes roll. A power cycle starts at roll; on 2026.12 also a change of PID profile or of a gain.
- **A change during a sweep:** a new PID profile starts the sweep again from the bottom; on 2026.12 a new gain sends the rest of it to roll. In 2025.12 and 2026.6 it just goes on with the new gain. The script rejects all three: it sees the jump, or the note about the adjustment in the log.
- After a change of PID profile the firmware keeps the chirp filter and frequencies of the profile before ([#16075](https://github.com/betaflight/betaflight/issues/16075), open on 2026-12-29), so the header can be wrong. The script takes the law of the sweep from the logged phase.
- Failsafe and GPS rescue stop it. If the switch is still on when they end, a new sweep starts.

## In the log

`debug_mode` CHIRP has the number 97 in 2025.12 and 96 in 2026.6 and 2026.12. `debug[0]` is the phase. From 2026.6 on `debug[1]` is the axis and `debug[2]` the frequency; 2025.12 has neither, so the script takes the axis whose setpoint moves most.
`debug[1]` stays on the axis after the sweep is over, so it does not show where the sweep ends.

## What the script calculates

At every frequency it takes the moment when the sweep was there and fits a sine and a cosine with the logged phase to setpoint, gyro and each PID term. What is left over near that frequency is the noise, and the comparison is the coherence.

    quad           = gyro / (P + I + D + F)               motors, props, frame, delay, gyro filters
    whole loop L   = quad x ((P + I) / (setpoint - gyro) - D / gyro)
    reserve        : crossover where L falls through 1, phase margin there, Ms = the largest 1 / |1 + L|

This needs no model of the filters: TPA, D-max and filters are in it as they were in flight. Other gains are calculated by scaling the P, I and D parts. The trusted band starts at 4 Hz and ends at the first of these:

- coherence below 0.95;
- 90 % of `dyn_notch_min_hz`, if the dynamic notch is on. Measured on two quads: the sweep disappears from the filtered gyro just above that frequency, while the unfiltered gyro still shows it. The likely reason is that the notch follows the sweep;
- 40 % of the log rate, or the end of the sweep.

Good Acro logs reached 90 Hz, a whoop in Angle 33 to 48 Hz.

## When it refuses

| Message | Reason | What to do |
|---|---|---|
| it stopped at ... Hz | switch off too early | let it run at least past 100 Hz |
| a knock, a stick was thrown | more than 200 deg/s in 10 ms, more than half of the stick in 0.1 s | fly again, calmer |
| note: a knock below 4 Hz | it lies before the part that is used, so the sweep still counts | look for damage before the next flight |
| a motor is at its limit, the PID sum is at its limit | the loop is not the normal one then | smaller amplitude, look at battery and weight |
| a setting was changed in flight | part of the sweep was flown with other gains | leave knobs and switches alone during a sweep |
| the D term, the debug fields were not logged | without them the loop, or the sweep, cannot be seen | `blackbox_disable_pids`, `blackbox_disable_debug` to OFF |
| only one good sweep | nothing to compare with | fly the axis again |
| the sweeps differ: TOO MUCH | more than 15 % or 10 degrees apart | wind, throttle, battery; fly again |
| P in the frames and in the header differ | more than 7 %: other profile, change in flight, TPA on P | find out which gains were flown |
| the worst place is outside the trusted band | Ms could be larger than shown | Acro instead of Angle, less wind |
| different gains or filters | several logs in one file | `--log N` |

These limits are choices. In the public logs they let through every calm, complete sweep, stopped two that were flown with much stick, and once called two sweeps of a good tune too different (16 %). They stop the planted faults of the tests.

## What the numbers mean

- **Phase margin:** how much later the loop may become before it swings by itself. **Ms:** 1 = a disturbance passes as it is, 2 = doubled at the worst frequency. Ms covers gain and delay together, so it is the better single number.
- Textbooks call a margin of 30 to 60 degrees and Ms 1.25 to 2 reasonable ([Astrom and Murray, Feedback Systems](https://www.cds.caltech.edu/~murray/books/AM08/pdf/am08-complete_22Feb09.pdf), section 9.3).
- Measured with the whole loop:

| Quads | Margin | Ms |
|---|---|---|
| three public Acro quads, five flights, roll and pitch | 38 to 47 | 1.8 to 2.3 |
| one of them with P and I 20 % and D 70 % lower | 30 to 33 | 1.9 to 2.1 |
| two public quads in Angle, roll and pitch | 38 to 51 | 1.5 to 2.1 |
| a 75 mm whoop in Angle, roll and pitch | 40 to 45 | 1.75 to 1.9 |
| yaw of all | 64 to 78 | 1.3 to 1.5 |

- **D:** calculated for one of the public quads, pitch: D x 0.3 gave Ms 2.6, x 0.7 gave 1.9, unchanged 2.1, x 1.3 gave 2.5. There is a best place, and nobody knows it without calculating.
- **I-term relax** holds the I term back during the sweep. With the whole I term the margin can be a few degrees smaller; the script says so when it is 2 or more.
- If `d_max` is above D, and `d_max_gain` or `d_max_advance` is not 0, D rises with fast motion. The result then holds for motions like those of the sweep, and a changed D has less effect than calculated (simulated: 1 to 1.5 degrees for a step of 15 %).
- **I-term relax** (on by default) holds I back during a sweep. A second sweep with more I would show the same high margin again. So the table and `--try` calculate with the whole I term of the header.

## The App's number beside this one

The App divides gyro by setpoint, T, and calls T / (1 - T) the open loop. That is the loop cut at the error, with D closed inside. It answers "how much more P and I until it swings". The whole loop, cut at the motors, answers "how much more delay, thrust or prop until it swings". Without D both are the same.
So 72 there and 42 here can be the same quad, and a target for one must not be used for the other. The script shows the App's cut for the same sweeps. The App itself averages in another way and can differ by some degrees.
What the App proposes beyond P and I (feedforward, D-term filter) is not measured by a sweep at all.

## A normal flight: `follow`

It averages the spectra of setpoint and gyro over the flight, divides once, and turns that into the answer to a step: `t50`, peak, steady value. Windows with closed throttle, a motor at its limit, impacts or hardly any stick are left out.
Feedforward is taken out with the logged F term, because it makes an overshoot that has nothing to do with P and D.

- "Fairly sure" needs 30 s of stick movement, a connection up to 15 Hz, a steady value of 0.9 to 1.1 and four parts of the flight that agree. Below 15 s or 8 Hz there is no answer.
- Sticks move below about 10 Hz, the reserve is decided at 15 to 45 Hz: **a loop with little reserve can look fine here.** Never call a tune safe from it.
- In Angle and Horizon the setpoint contains the gyro. In a simulation with wind that bent the curve badly. Use it only to compare flights in the same mode.
- Slow flying makes a quad look slow. Compare flights with a similar style only.
