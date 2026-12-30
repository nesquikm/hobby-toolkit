# Signs of a crash in a blackbox log

For the skill explain-crash. "Source" means: read in the Betaflight source of 4.5.2, 2025.12.5, 2026.6.2 and 2026.12.2. "Measured" means: real logs of one 75 mm whoop design and six public flights of other quads.
All limits below are start values for "worth a look". They were not tested on real failures of the kinds they are made for.

## The order of things

`crash.py` looks for the first moment when the quad leaves its setpoint (more than 300 deg/s off for 0.05 s or longer), or gets a knock (the accelerometer changes by 4 g within 10 ms), and does not fly on for a whole second afterwards.
A quad follows late, above all in a flip with the throttle down. So everything that was asked in the last 0.08 s counts as followed.
From there it goes back to where the difference began (100 deg/s). A sign counts as a cause only if it begins before that, or at the same time. If it was over long before (0.3 s for radio and gyro, 1 s for a motor), or came afterwards, it is listed, but as weak or at most possible.

- Ordinary flights without a knock were more than 300 deg/s off for up to 0.02 s (measured).
- With 800 frames a second two things that are less than about 10 ms apart have no safe order.
- The script never calculates across a gap in the log.

## Signs, one by one

| Sign | Supports | Looks the same |
|---|---|---|
| no receiver signal before the event | lost radio link | a receiver that lost its power or a wire |
| signal there, flight channels not valid | failsafe switch | one bad channel for more than 0.3 s |
| log stops, empty memory behind it | power loss | a controller that hung |
| log stops, data up to the last byte of the file | full flash, if the file is as big as the chip | a power loss with a flash that is written in whole pages; a copy of the file that was cut |
| all motors stand still at once, or the quad falls freely at normal command | power for the ESCs, ESC board, motor signal | a dive with the motors off (then the command is low) |
| one motor far too slow for its command | desync, dead ESC, broken wire, jam | a branch in the propeller |
| one motor far too fast for its command | lost or broken propeller | loose propeller |
| motor speed stands still while the command moves | ESC telemetry stopped, maybe the motor too | a bad signal wire |
| one motor alone at full command, no speed logged | no thrust at that corner | a knock at that corner |
| the same three gyro values again and again | gyro or its bus stopped | a quad at rest on the ground |
| fast shaking that grows | control loop or loose part | a propeller that breaks up |
| sudden jump while everything was normal | contact with something | a motor failure without logged speed |
| the quad turns against its own correction at take-off | wrong propeller, motor order, direction, board alignment | a leg caught in grass, a motor that does not start |

## Radio and failsafe (source)

1. After 0.15 s without a packet (0.1 s in 4.5) the receiver flags in the log go to 0. For 0.3 s the last stick values are held, then the fallback values come: normally sticks centred, throttle low.
2. After `failsafe_delay` (1.5 s by default) the procedure starts. After 10 s with the throttle low (`failsafe_throttle_low_delay`) it disarms at once, without that wait: a long glide can do this. The default is DROP: it disarms in the same moment, and the log closes. **So the failsafe phase in the log stays 0.** It shows only with landing or GPS rescue.
3. The flags are written when they change, so a log that shows good flags to its end had a good link to its end, as far as the controller could see.
4. Disarm reason 1 (failsafe) is also written after a failsafe switch, at once if it is set to kill or stage 2, and when GPS rescue gives up.
5. During a real signal loss the arm switch keeps its last position (`rxfail` of that channel is `h`, hold, by default), so it cannot disarm. Reason 4 (switch) then means that the link was there, or that the failsafe switch was on. If `rxfail` gives the arm channel a fixed "off" value, a real loss can write reason 4 too. The receiver flags decide.

Link quality is not in the log. RSSI is there only if it is set up.

## Disarm reasons

0 arming was disabled (for example a configurator), 1 failsafe, 2 throttle timeout with motor stop, 3 sticks, 4 switch, 5 crash protection, 6 runaway takeoff, 7 GPS rescue (4.5 and 2025.12 only), 8 serial command (2026.12 only), 9 landing, 10 crash flip, 11 launch abort (planes).
4.5 knows only 0 to 8.

- **5** (`crash_recovery` set to disarm; in 4.5 and 2025.12 GPS rescue writes it too) reacts to a sudden jolt and a large error while the motors are at their limit. Usually that is a hit that has already happened. A failed motor can do it too.
- **6** needs a strong correction (60 %) while the quad turns, for 75 ms. It switches itself off after some stable flight.
- **7** comes when GPS rescue feels a jolt and takes it for the ground, **8** over MAVLink. From 2026.6 on a GPS rescue ends with 9 or 1.
- **9** needs `landing_disarm_threshold` above 0 (0 = off is the default), a jolt, centred sticks and the throttle at zero. **With altitude hold (and from 2026.6 GPS rescue) the sticks and the throttle do not count** (2026.12: only near the landing height), so a gust or a twig can disarm the quad in the air. An autopilot landing has other rules. It cannot know whether that was the ground: there is an open report of a disarm in the air (Betaflight issue 15960).

## The log stops without an end

- **Flash:** a full flash stops the log at the last byte of the memory. After a power loss empty memory (0xFF) follows on most boards. **But NAND flash (128 MB and more) is written in whole pages of 2048 bytes, so after a power loss the file can also end with data** (read in the source, not tested). So data up to the last byte proves a full flash only if the file is as big as the chip, or `usedSize` equals the size in `flash_info`. A computer that sees the memory as a drive (`msc`) splits it into one file for each log: add them up.
- **SD card:** after a power loss the file can end with old data of other flights. That is not part of this flight.
- The last moments before a power loss are never written. A voltage that looks normal at the end does not rule out a plug that came loose.
- Some F722 boards with 2026.6.2 hang in flight or lose the gyro (Betaflight issues 15815 and 15854).

## Motors

- Motor numbers and corners: 1 rear right, 2 front right, 3 rear left, 4 front left. This is the standard order; a quad with another mixer or remapped motors differs. Ask if in doubt.
- The script learns from the same flight which speed belongs to which command, and allows for the 30 to 50 ms that a motor needs to follow. It needs 3 seconds of flight for that. Before that it compares a motor with the others. A command higher than any before must give at least the highest speed seen.
  Limits: under half of the speed for 40 ms, or more than 1.4 times the speed for 80 ms. No ordinary flight reached them (measured). Real bench logs with a motor that could not start did.
- If the ESC sends nothing valid, the controller keeps the last speed (source). Healthy motors repeated one value for up to 0.024 s (measured); the script reports 0.1 s or more, and only if the command moved by 15 % or more in that time.
- Without bidirectional DShot there is no motor speed. Then "one motor at full command" is all that can be said.
- A corner that drops: the quad turns towards the motor that gives no thrust. This tells a stopped motor from a correction.
- Not in the log: temperature of the motors, error codes of the ESC, solder joints. The temperature of the ESCs is there only with `debug_mode` ESC_SENSOR_TMP and an ESC that sends it (source); the script does not read it.

## Gyro

Healthy logs repeated all three values for up to 0.017 s, near idle (measured). The script reports 0.05 s or more while the motors turn. Reported freezes last 0.5 s and longer; the controller then flies blind and the quad drifts into a turn while the log looks calm.
A single axis that stands at about 2000 deg/s is the limit of the sensor in a hard tumble, no freeze.

## Oscillation

The number is what is faster than about 25 Hz in the filtered gyro. Clean flights: up to 18 deg/s rms for three quarters of a second. Flights with a known oscillation: 25 to 49. The frequency is a count of zero crossings, good to a few Hz for one clear tone.
Above half the frame rate nothing can be seen, and it can appear at a false lower frequency. A quad that shook the same way during the whole flight and then fell did not fall for that reason alone.

## Battery

The number of cells is estimated from the voltage at arming. Under 3.0 V a cell in the second before the event the script calls it weak. Voltage dips with the current, so a dip after the impact, with jammed motors at full command, is a result.

## Sure enough?

Two independent signs that agree, both before the event, are strong. One sign alone is a reason to check that part. If the log shows control until a sudden jump, with all motors, the radio and the gyro in order, then a contact with something is the best explanation, and the video decides.
