# Changelog

All notable changes to the plugins in this repository are documented in this file. Each plugin has its own version.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## fpv-toolkit [0.1.1] - 2026-12-27

### Changed

- OSD preview: a meadow with trees, hills and race gates behind the text, instead of two grey areas. `--plain` brings the grey back.

## fpv-toolkit [0.1.0] - 2026-12-26

First version.

### Added

- Five skills: `setup-fleet`, `backup-quad`, `backup-radio`, `check-firmware`, `preview-osd`, with shared references.
- `fleet.json`, one file that names quads, flight controllers, radios and firmware, and a script that makes and checks it and reads facts out of Betaflight CLI output.
- Backups of Betaflight `diff all`: finds cut-off and mixed output, compares setting by setting inside the right profile, stores each file under the quad that its controller belongs to, and never overwrites. A line that would erase the quad is named.
- Backups of an EdgeTX radio's storage: compares every model with the last good copy and names the ones that need a look. It only reads the radio.
- A firmware list: what is installed, what GitHub has released, how old that knowledge is. A failed look is reported as failed.
- A preview of the Betaflight OSD on macOS, drawn by the firmware's own code. It also names pasted lines that the quad takes without an error but reads as something else. The folder `scripts/harness` is GPL-3.0 or later; everything else is MIT.

## model3d-toolkit [0.1.0] - 2026-12-26

First version.

### Added

- Five skills: `create-model`, `measure-from-photos`, `match-photo`, `check-model`, `share-model`, with shared references.
- A viewer template (three.js 0.170.0, no build step) with a sample object: exploded view, ruler, x-ray and wireframe, part list with sources, light and dark themes, studio renderer.
- Scripts to create and assemble a model, take pictures, measure sizes and compare them with the source, find overlaps and floating parts, check the clearance of spinning parts, test the page, scan for private text and pack one offline HTML file.
- Python tools to straighten a flat face in a photo, find the camera of a photo and measure through it, compare a photo with a render, compare two sets of pictures, convert CAD files, and make moulded shapes from distance functions.
