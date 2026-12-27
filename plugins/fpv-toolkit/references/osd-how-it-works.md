# How the OSD preview works

```
diff all + paste ──► real CLI code ──► settings ──► real OSD code ──► MSP bytes ──► grid ──► PNG
                                                        ▲
                    scenes.json ──► fake sensors, radio, GPS, clock (harness.c)
```

| File in `scripts/` | What it does |
|---|---|
| `osd.py` | downloads, builds, plays scenes, draws, checks |
| `backdrop.py` | the invented meadow behind the text. Takes `roll` and `pitch` of the scene; without `speed_kmh` the camera lies in the grass |
| `scenes.json` | the made-up flights |
| `harness/harness.c` | the fake world: sensors, clock, radio, GPS, arming, and the goggles' end of the serial line |
| `harness/cli_wrap.c` | includes the firmware's `cli.c` to reuse the real `set`, `aux`, `adjrange`, `feature` and profile commands |
| `harness/target.h` | stands in for the chip: what `platform.h` switches on for every STM32 board. The serial ports come from the real chip file, through a generated `chip_ports.h` |

**Real and unmodified:** the files listed in `REAL` in `osd.py`. That includes the OSD, its warnings, the stats page, the battery alarms, mode switches, `adjrange`, the MSP DisplayPort
driver and the settings table.
**Which parts are fitted** comes from the board's official `config.h`, at the commit that the firmware tag pins.
**Which features are built in** comes from the build options. The CLI's `options` prints them as numbers; their names come from `https://build.betaflight.com/api/options/VERSION`.

**Licence:** `scripts/harness/` is GPL-3.0, because it contains values adapted from Betaflight; its README explains it. Everything else here is MIT.

## Which file is used

`quad.py` decides, so both scripts agree: every `YYYY-MM-DD-....txt` with a `diff all` in it, by date, then by the number in `YYYY-MM-DD-2-...`. Files of a retired controller are skipped. Files of two controllers in use: it stops and asks.
Two files with the same date and number stop the script, because nothing says which is newer: name one with `--diff`.

## Scenes

A scene is a list of steps. `"boot"` and `"fly"` are macros from the same file. Put your own scenes in a file and pass it with `--scenes`; the plugin's file stays as it is.
Example, a dive on a tired battery:

```json
{"scenes": {"dive": {"title": "Dive", "steps": ["boot", "fly", {"thr": 70}, {"set": {"volts": 3.5, "pitch": 60, "g": 3}}, {"run": 2}]}}}
```

| Step | Meaning |
|---|---|
| `set` | sensor values: `volts` (one cell), `amps`, `mah`, `roll`, `pitch`, `yaw`, `g`, `lq`, `rssi_dbm`, `rsnr`, `rf_mode`, `tx_mw`, `motor_rpm`, `flash_pct`, `core_temp`, `failsafe`, `alt_m`; with GPS also `sats`, `speed_kmh`, `home_m`, `home_deg`, `flown_m` |
| `thr` | throttle, percent |
| `mode` | a mode on (1) or off (0): `ARM`, `ANGLE`, `HORIZON`, `AIRMODE`, `CRASHFLIP`, `BEEPER`, `CHIRP`. The switch is found in the quad's own `aux` lines, so no radio layout is assumed |
| `aux` | an AUX channel straight to a value: `{"5": 1500}` is AUX5 in the middle. For one run, `--aux 5=1500` is simpler |
| `stick` | `roll`, `pitch`, `yaw`, from -1 to 1 |
| `run` | let this many seconds pass. The last step should be a `run` |

Next to `steps`: `"check": false` skips the overlap check (for screens that aren't made of elements), `"grab"` is how long the last picture is watched, for screens that disappear fast,
`"needs": "CRASHFLIP"` leaves the scene out on a quad without a switch for that mode.

`volts`, `amps` and `mah` are multiplied by `--cells`. That keeps the width of the numbers plausible, nothing more.
`failsafe` changes only the texts on the screen. It doesn't play Betaflight's real failsafe.

## Grids

- **Digital:** Betaflight starts at 53x20. Other goggles or video transmitters send their size over MSP (`MSP_SET_OSD_CANVAS`), and a `diff all` does not show it: use `--grid`.
- **Analog:** 30 columns, 16 rows for PAL, 13 for NTSC. The MSP driver stands in for the MAX7456 chip: same grid, same characters. On `AUTO` the quad follows the camera: use `--camera`.
- An element set outside the grid is moved to the edge when the quad starts (`osdInit`), and lands on top of something. The report names it.

## Where a fake could mislead

Everything in `harness.c` is a guess about the rest of the quad. Before you trust a new element, check what feeds it:

- `grep -n '<element name>' <source>/src/main/osd/osd_elements.c`, then find each function it calls in `harness.c`.
- A stub that returns 0 or false draws a plausible but empty element (VTX channel, motor and ESC values).
- Arming has no checks: the arm switch always arms, also when a prearm switch is off. Arming-blocked warnings can't be shown.
- GPS: a fix with 4 satellites or more, home set by arming with a fix, Rescue always available with a fix and a home point. The coordinates are invented and as wide as a coordinate gets.
- 3D throttle is not modelled.
- With `USE_RACE_PRO` Betaflight writes its own page before arming. The script can't tell whether it hides an element, and says so.
- Attitude signs follow `imu.c`: right wing down and nose down are positive.

## A new firmware version

The version comes from the `diff all`, so a new backup is enough. The report warns about versions that were never tested. If the build stops:

- **"Missing: ..."**: the OSD calls something the harness doesn't have. Often one build option brings it in (`USE_FLIGHT_PLAN`, `USE_PITOT`). Drawing without that option is possible, but then its
  elements are gone from the picture: say so. The real fix is the smallest honest copy of the function in `harness.c`.
- **"does not compile"**: a changed type, or a parameter group with a new version number. Compare with the real file.
- Compare the reset values of the `PG_REGISTER` blocks in `harness.c` with the files named in their comments.

One known difference: up to 2026.6 `rcData` holds microseconds, from 2026.12 on it runs from -1 to 1. The harness handles both.

The plugin folder is read only and is replaced by updates. Make such a fix in a copy of the repository, and send it upstream.
The source sits in `osd/bf-VERSION/` in the plugin's data folder, or in `~/.cache/fpv-toolkit/osd/`.

## Sources

- Firmware: [betaflight/betaflight](https://github.com/betaflight/betaflight), the tag from the diff. GPL-3.0.
- Board config: [betaflight/config](https://github.com/betaflight/config).
- Font: [betaflight-configurator `resources/osd/2`](https://github.com/betaflight/betaflight-configurator/tree/9cdacafff0dbd5a3860afd13e2ddccb37c05007c/resources/osd/2), GPL-3.0, fixed at that commit.
  12×18 pixels per character. Three times that, 53×20 characters, is 1908×1080: the full height of a 1080p picture.

All of them are downloaded when needed and never stored in the plugin. Checked 2026-12-26.
