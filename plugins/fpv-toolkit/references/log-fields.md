# What is in a Betaflight blackbox log

For read-log, explain-crash, tune-filters and tune-pids. Read from the source of Betaflight 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2 (December 2026). Real logs were available only for 2025.12 beta, 2026.6.2 and 2026.12.2.
`bbl.py` does the decoding. Its class `Log` gives columns in real units with `get(name)`; `bbl.py csv` writes the **raw** numbers, so use this table for them.

## Contents
Fields and units - When a field is missing - Time and rate - Modes, events, end of the log - Header - What changed between versions - Traps

## Fields and units

High resolution (header `blackbox_high_resolution:1`) multiplies the raw numbers of gyro, setpoint 0-2 and rcCommand by 10. Below that is "x HR".

| field | raw unit | what it is |
|---|---|---|
| `time` | microseconds | starts again from 0 after 71.6 minutes with power |
| `loopIteration` | number of the PID loop | |
| `gyroUnfilt[0-2]` | deg/s x HR | roll, pitch, yaw **before** the software filters, but after the low-pass inside the gyro chip |
| `gyroADC[0-2]` | deg/s x HR | after all gyro filters: what the PID loop sees. The two names are easy to mix up |
| `setpoint[0-2]` | deg/s x HR | the target of the PID loop, after smoothing, in Angle mode after the levelling. A chirp is inside |
| `setpoint[3]` | throttle x 1000 | throttle of the mixer, never x HR |
| `rcCommand[0-3]` | see "What changed" | the sticks. For tuning use `setpoint` |
| `axisP, axisI, axisD, axisF [0-2]` | PID units, 1000 = the whole range of a motor | P and D after TPA. Never x HR |
| `motor[0-3]` | output units | range in the header: `motorOutput:low,high`. With DShot and dynamic idle 48,2047; without dynamic idle the low number already contains the idle speed |
| `eRPM[0-3]` | electrical rpm / 100 | rpm = raw x 200 / `motor_poles`; rotation in Hz = raw x 200 / (60 x `motor_poles`) |
| `vbatLatest` | 0.01 V | not smoothed: single low values are no sag |
| `amperageLatest` | 0.01 A | as good as the calibration of the sensor |
| `accSmooth[0-2]` | raw | g = raw / header `acc_1G` |
| `imuQuaternion[0-2]` | x 32767 | x, y, z of the attitude, from 2025.12 |
| `debug[0-7]` | depends on `debug_mode` | |
| `rssi` | 0-1023 | |

Motors 1-4 on a normal X quad (index 0-3): rear right, front right, rear left, front left. The mixer is not in the log.

## When a field is missing

The list of fields is made once, at the start of the log. **Missing means "cannot tell", never zero.**

| missing | because |
|---|---|
| `axisD` of an axis | its D is 0. Normal for yaw |
| `eRPM` | no bidirectional DShot |
| `vbatLatest` | no voltage meter |
| `amperageLatest` | no current meter, or a virtual one. It does not depend on the voltage meter |
| `debug` | `debug_mode = NONE` |
| `rssi`, `accSmooth`, GPS, baro, mag | not fitted or not set up |
| any group | a `blackbox_disable_...` setting is ON |

A field that is there but never changes has no working sensor behind it.
**Not in the log at all:** motor and ESC temperature (one debug mode shows the ESC's own value), voltage of single cells, link quality as such, weight, propellers, anything of the video system.

## Time and rate

- Frames per second = measured from `time`, over an unbroken piece: (frames - 1) / (last - first). **Not** the header, which can be 2 % off, and not the middle of the time steps: on a 3.2 kHz loop at 1/4 that gives 800 where 815 is right.
- The loop writes a full frame every 32 ms and starts counting anew there. If the full-frame interval (`I interval`) cannot be divided by `P interval`, the last step is shorter: 3.2 kHz at 1/4 has 25 steps of 4 loops and one of 2. Treated as even samples, a pure tone then gets false neighbours, about 31 Hz on each side. `Log.even` says which case it is.
- Values are picked, not averaged. Vibration above half the rate is not gone: it shows up at a false, lower frequency.
- `Log.parts` are the unbroken pieces. A pause, a gap or damage ends one. Never calculate a difference, an average or a spectrum across two of them.

## Modes, events, end of the log

Slow frames come on every change and about every 8 s: `flightModeFlags`, `stateFlags`, `failsafePhase`, `rxSignalReceived`, `rxFlightChannelsValid`.
- `flightModeFlags` are **switch positions**, not proof that a mode works, and the bits move between versions. In all four: 0 ARM, 1 ANGLE, 2 HORIZON. Bit 6 is CHIRP from 2025.12, but FAILSAFE in 4.5. Air Mode: 20 (4.5), 23 (2025.12), 24 (2026.6, 2026.12). Air Mode can also be on by its feature: bit 22 of the header `features`, with no switch flag at all.
- `failsafePhase`: 0 idle, 1 signal loss seen, 2 landing, 3 landed, 4 monitoring, 5 recovered, 6 GPS rescue, 7 autopilot (2026.6 on). With the default procedure DROP the log closes before a phase other than 0 is written.

Events: beep, flight mode, change of a setting in flight, pause ended, disarm with a reason, end. Disarm reasons: 0 arming disabled, 1 failsafe (or a failsafe switch), 2 throttle timeout, 3 sticks, 4 switch, 5 crash protection, 6 runaway takeoff, 7 GPS rescue (4.5 and 2025.12), 8 serial command (2026.12), 9 landing detected, 10 crash flip (2025.12 on), 11 launch abort (2026.12), 255 system.

A clean log ends with a disarm and an end mark. No end mark: memory full, power lost, or the controller stopped. The log alone often cannot say which. With `blackbox_mode = ALWAYS` a disarm does not close the log.
There is no checksum. After damage a few wrong numbers can look right, so do not build a finding on one single frame.

## Header

Settings **at the start of the log**. A change in flight (an event) or another profile makes them old.
`looptime` is the gyro loop in microseconds; PID loop = `looptime` x `pid_process_denom`. `rollPID:P,I,D` and the same for pitch and yaw; `ff_weight` = F of roll, pitch, yaw. Filters: `gyro_lpf1_...`, `gyro_lpf2_...`, `dterm_lpf...`, `dyn_notch_...`, `rpm_filter_...`. `vbatref` = voltage at the start x 100.
`motor_poles` is a setting, not a measurement: the default is 14, many small motors have 12, and a wrong value moves every rpm by the same factor.
`DeviceUID` is the `mcu_id` of fleet.json, from 2025.12 on. Private, like craft name, pilot name, start date and GPS.
Not in the header: motor layout, craft weight, number of cells (only a guess from the voltage), `iterm_limit` of 4.5, `chirp_repeat`.

## What changed between versions

| from | change |
|---|---|
| 4.5 to 2025.12 | **D changes its meaning.** 4.5: D is the highest value and `d_min` the resting one (only if it is above 0 and below D). From 2025.12: D is the resting value and `d_max` the highest (no effect if not above D). The same numbers under the old names give another quad |
| | `iterm_windup`: 4.5: percent of motor range where I begins to grow more slowly, down to no growth at 100. Newer: percent of `pidsum_limit` that I may reach |
| | new names: `simplified_dmax_gain` to `simplified_d_max_gain`, `dshot_idle_value` to `motor_idle`, `gyro_to_use` to `gyro_enabled_bitmask` |
| | debug modes 7 to 28 of 4.5 move down by one; GYRO_SCALED is gone. FFT_FREQ has another layout |
| 2025.12 to 2026.6 | debug mode CHIRP 97 becomes 96. RPM_FILTER logs zeros in 2026.6.2: use `eRPM` |
| 2026.6 to 2026.12 | `debug_mode_name` gives the name in the header. `rcCommand` has another scale, with `rc_command_scale:1000` in the header: roll, pitch, yaw -1 to 1 and throttle 0 to 1, x 1000. Before: -500 to 500, and 1000 to 2000 |

Never read a number of `debug_mode` or a bit of the flags without the version.

## Traps

- **A speed that stays exactly the same is not proof of a dead sensor.** The telemetry is coarse, so a steady motor repeats values for a few hundredths of a second. But if the ESC stops answering, the last value stays: a failed motor can show a healthy, flat speed. Suspicious is a flat speed while the command changes a lot.
- One missing telemetry value is no stopped motor. A speed that is 0 in the whole log is missing telemetry, not a measurement.
- **Motors at the top:** with another motor at the bottom of its range, the quad has no authority left. With the others in between, the mixer only took away thrust.
  The real limits move: dynamic idle lifts the bottom by up to `dyn_idle_max_increase` (in 0.1 %, default 150), and `vbat_sag_compensation` lowers the top while the battery is full.
- Without Air Mode the mixer weakens all corrections below half throttle. Flights with and without it cannot be compared.
- Angle mode: `setpoint` contains the levelling, and so a part of the gyro. Numbers from target to gyro are then only good for before and after on the same quad.
- One file holds many logs, each with its own header. Later downloads repeat earlier logs if the memory was not erased.
- The program `blackbox_decode` gives a wrong `loopIteration` when the header says, for example, `P interval:4`. Its `time` is right.
- An SD card file after a power loss can end in old data. Do not read past a jump in time.
