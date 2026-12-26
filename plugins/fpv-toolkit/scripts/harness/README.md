# OSD harness: GPL-3.0, not MIT

The files in this folder stand in for the rest of a flight controller, so that Betaflight's own OSD code can run on a computer.
They contain values and short passages adapted from [Betaflight](https://github.com/betaflight/betaflight) (GPL-3.0 or later):
default settings, the arming steps, enum and pin-out stand-ins. So this folder is under the **GNU General Public License,
version 3 or later**. The full text is in `LICENSE` here, and each source file names it at the top.

The rest of the plugin is MIT. `osd.py` contains no Betaflight code. On the user's computer it downloads the Betaflight source,
compiles it together with these files into a separate program, starts that program, and talks to it in plain text over standard
input and output. Neither Betaflight's source, nor its fonts, nor the compiled program is part of this repository.

If you pass on the compiled program, it is a GPL-3.0 work as a whole: pass on its source too.

| File | What it is |
|---|---|
| `harness.c` | the fake sensors, clock, radio, GPS and arming, and the goggles' end of the serial line |
| `cli_wrap.c` | runs the firmware's real CLI commands |
| `target.h` | stands in for the chip |
| `dyad.h` | one type name that a simulator header asks for |
