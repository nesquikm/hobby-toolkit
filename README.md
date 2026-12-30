# Hobby Toolkit

Two [Claude Code](https://code.claude.com/docs) plugins for hands-on hobbies: **exact 3D models of real things**, and **care of FPV quads and radios**.

[![Browser 3D model of a small FPV quad, built with these methods](docs/images/quad-hero.jpg)](https://claude.ai/artifact/WmZhBYcBLCkSAyVWzQ28DJ)

*Not a photo: a 3D model that runs in the browser, made by Claude Code from photos, drawings and caliper values.* **[Open it and take it apart](https://claude.ai/artifact/WmZhBYcBLCkSAyVWzQ28DJ)** (best on a computer)

Install one or both:

| Plugin | What it is for |
|---|---|
| [model3d-toolkit](#model-3d-toolkit) | photorealistic, dimension-exact browser 3D models of real objects, from photos, drawings, CAD files and measurements |
| [fpv-toolkit](#fpv-toolkit) | care of FPV quads and radios: backups of Betaflight and EdgeTX, firmware tracking, a preview of the OSD, blackbox logs: flight reports, crashes, filters, PIDs |

## Install

**From GitHub**, in a Claude Code session:

```
/plugin marketplace add nesquikm/hobby-toolkit
/plugin install model3d-toolkit@hobby-toolkit
/plugin install fpv-toolkit@hobby-toolkit
```

**From a local copy**, in your shell:

```bash
claude plugin marketplace add /path/to/hobby-toolkit
claude plugin install model3d-toolkit@hobby-toolkit
claude plugin install fpv-toolkit@hobby-toolkit
```

Keep that folder: the plugins run from it. After a `git pull`, start a new session or type `/reload-plugins`.

**For one session, without installing.** The path is the plugin folder, not the repository:

```bash
claude --plugin-dir /path/to/hobby-toolkit/plugins/fpv-toolkit
```

Update an install from GitHub with `claude plugin marketplace update hobby-toolkit`, then `claude plugin update fpv-toolkit@hobby-toolkit`. Then type `/reload-plugins` or start a new session.
Claude Code does not update plugins from this marketplace by itself, unless you turn that on in `/plugin` > Marketplaces. Remove either kind with `claude plugin uninstall fpv-toolkit@hobby-toolkit`; the same for the other plugin.

Claude Code asks before it runs the scripts of a plugin, unless your permission settings allow it.

---

## Model 3D Toolkit

Skills for building **photorealistic, dimension-exact 3D models of real objects** that run in the browser: a gadget, a charger, an amplifier, a keyboard.
You bring photos, a drawing, a CAD file or caliper values. Claude builds the model, checks it, and packs it into a page or a single HTML file. Ask, for example:

> Make a 3D model of my desk charger. It is 32 x 30 x 52 mm, the photos are in ./photos.

| Take it apart | See every part and where its sizes come from |
|---|---|
| ![The quad model, exploded into its parts](docs/images/quad-exploded.jpg) | ![The viewer page with its part list and view options](docs/images/quad-page.jpg) |

The quad in these pictures (a BetaFPV Meteor75 Pro II) was modelled before the plugin existed, and the plugin grew out of that work. Its files are not in this repository.

What the plugin does contain is this small sample object. Every new model starts from its files, and it shows the techniques:

![The sample object of the plugin: an invented pocket fan](docs/images/sample-page.jpg)

### What you get

A folder with a small web page and no build step. You can turn the object, take it apart with a slider, measure it with a ruler, look through it (solid, x-ray, wireframe), and pick a part to see its dimensions,
where each number comes from, and whether it is verified or an estimate. It has light and dark themes and a phone layout.

The folder also keeps the specs and sources, so the model can be corrected later instead of being built again.

### Requirements

| Needed | For |
|---|---|
| Node.js 20 or newer, with npm | all `.mjs` scripts |
| Chrome, Chromium or Edge, or a Chromium installed by Playwright | pictures and checks |
| [uv](https://docs.astral.sh/uv/), or Python 3.12 or newer with the packages that each script names in its `--help` | measuring in photos, comparing pictures, converting CAD files, moulded shapes |
| python3, any recent version | the scan for private text before you share |
| Internet | first setup, the page check, and viewing the unpacked page: three.js comes from a CDN. A packed file works offline |

The plugin allows no script by itself, because a model's `assembly.mjs` is code.

On first use Claude runs a setup script. It installs a few npm packages in fixed versions (playwright-core, three, three-mesh-bvh, esbuild, meshoptimizer) into the plugin's own data folder (or `~/.cache/model3d-toolkit`), not into your project, and says what is missing.
It downloads a browser only if you agree. `uv` fetches the Python packages the first time a tool needs them.

### The skills

Claude picks the right one from your request. You can also type the command.

| Skill | What it does | Say, for example |
|---|---|---|
| `/model3d-toolkit:create-model` | the whole job: sources, specs, parts, assembly | "Make a 3D model of my keyboard from these photos" |
| `/model3d-toolkit:measure-from-photos` | millimetres from photos and drawings, with a proof of the scale and an honest tolerance | "How far apart are the holes in this photo? The board is 40 mm wide" |
| `/model3d-toolkit:match-photo` | puts the render beside a photo and corrects light, edges, materials and prints | "Make it look more real, the metal looks like putty" |
| `/model3d-toolkit:check-model` | sizes, overlaps, floating parts, clearance of spinning parts, page errors, review by fresh eyes | "Are the dimensions right?" |
| `/model3d-toolkit:share-model` | scan for private text, one offline HTML file, or a web page | "Pack it into one file I can send" |

### A model folder

```
my-model/
  README.md       sources, corrections, open questions, what to measure with calipers
  specs/          one JSON file per part: every dimension with source, date and status
  assembly.mjs    where the parts sit
  sources/        your photos and drawings. Never published
  viewer/         the page. The only folder that is published
```

### Limits

- **It is as exact as your sources.** Photos alone give proportions; at least one known size is needed for millimetres, two to prove them. What no photo shows is left out or marked as an estimate.
- It is not photogrammetry: Claude builds each part on purpose from measured shapes. That takes time; a complex object can take several sessions.
- It makes models to look at. It does not make files for 3D printing or machining.
- Light does not bounce between parts, and very fine cloth, hair or plants are a poor fit.
- Realistic pictures need a computer with a real graphics chip. There is a Fast quality for slower ones.
- The private-text scan finds patterns, not meaning. Read your notes before you publish, and check that you may show logos and CAD files of other people.

### Privacy

The plugin has no server and sends nothing anywhere by itself. It runs scripts on your computer, and the viewer loads three.js from a public CDN. Nothing is published unless you ask.

---

## FPV Toolkit

Skills for the paperwork of an FPV hobby: **what is on my quads and my radio, is it saved, what changed, should I update, and what does the flight log say?**
It knows [Betaflight](https://github.com/betaflight/betaflight) quads and [EdgeTX](https://github.com/EdgeTX/edgetx) radios, and follows the releases of any firmware. Ask, for example:

> Set up my fleet: a whoop, a 5 inch and one radio.

Preview a change to the OSD, the text over the video in your goggles, before you put it on the quad. This is the layout of the Meteor75 from the top of this page.
Left, "now": the OSD with the settings that are on the quad today, read from its last backup. Right, "with the paste": the same moment after pasting the new settings into the Betaflight CLI.
Here they add the used mAh, and an arrow that shows which way to push the stick when the quad lies upside down:

![OSD of a Meteor75 in flight and after a crash, before and after the new settings](docs/images/osd-preview.jpg)

Text and positions come from Betaflight's own code, run on your computer. The flight and the landscape are made up, and the goggles may draw the letters in their own font.

Give it a blackbox log, and it tells you what is in it: how the flight was, why the quad fell, where a vibration comes from, how much reserve the PID loop has. For example:

> My motors get hot since the last crash. Here is the log.

It looks for a loose or bent part before it touches a setting, and "the log cannot tell" is one of its answers.

**No script writes to a quad or to a radio.** You run the Betaflight CLI and give Claude the output. Files for the radio's card are copied by Claude only after your OK, with a backup before and a check after.

### Requirements

| Needed | For |
|---|---|
| Python 3.9 or newer, nothing else | the fleet file, quad and radio backups, the firmware list, `read-log`, `explain-crash` |
| [uv](https://docs.astral.sh/uv/), which fetches numpy once | `tune-filters`, `tune-pids` |
| git | the firmware list, only when GitHub's release list does not answer |
| macOS, the Xcode command line tools (`xcode-select --install`), [uv](https://docs.astral.sh/uv/) | the OSD preview |
| Internet | looking for new firmware; the first OSD preview of each firmware version, which downloads about 15 MB of Betaflight source and builds it |

### The skills

Claude picks the right one from your request. You can also type the command. Begin with `setup-fleet`.

| Skill | What it does | Say, for example |
|---|---|---|
| `/fpv-toolkit:setup-fleet` | makes the list of your quads, flight controllers, radios and firmware, from the output of the Betaflight CLI | "Add my new quad" |
| `/fpv-toolkit:backup-quad` | saves, checks and compares `diff all`; plans a restore, a move to another board, or a firmware change | "Here is my diff all, what changed?" |
| `/fpv-toolkit:backup-radio` | saves models, settings and chosen files of an EdgeTX radio, finds models that were silently damaged, helps to rebuild an SD card | "The radio is connected, back it up" |
| `/fpv-toolkit:check-firmware` | compares what is installed with what is released, reads the release notes and the reports of other pilots, and says wait, update or skip | "Do I need to update anything?" |
| `/fpv-toolkit:preview-osd` | draws the OSD with Betaflight's own code, in flight and after it, today's beside the planned one; finds overlaps and refused lines | "What will my OSD look like with these lines?" |
| `/fpv-toolkit:read-log` | reads a blackbox log: battery, motors, vibration, how good the log is; compares two flights; sets up logging | "How was this flight?" |
| `/fpv-toolkit:explain-crash` | a timeline of the last seconds and the causes that fit, with what speaks for and against each | "Why did it fall out of the sky?" |
| `/fpv-toolkit:tune-filters` | tells a bent propeller from a ringing frame and from an oscillation, then calculates small filter steps | "Where does this buzz come from?" |
| `/fpv-toolkit:tune-pids` | plans and analyses a chirp flight: stability reserve of each axis, and what other gains would do | "Is this autotune result safe?" |

### The fleet folder

```
my-fleet/
  fleet.json             your quads, controllers, radios and firmware. You may edit it
  backups/quads/<id>/    one `diff all` per change, with its date, and a README: which one to restore
  backups/radios/<id>/   one folder per backup of the radio's storage
  firmware-state.json    what was last seen on GitHub and on the makers' pages. Written by a script
  firmware-log.md        history: what was installed when, and why you waited
```

A quad is recognised by the number of its flight controller (`mcu_id`), not by its craft name. A dead board is marked as retired, and its backups are never restored.
The first backup of a radio has nothing to be compared with, so it asks you to look at each model once. Until you confirm them, every check says "something to read".

### Limits

- **Tested with** real output of Betaflight 2026.6 and 2026.12, one EdgeTX colour radio (TX16S MK3), and macOS.
- **Not tested:** Betaflight 4.3 to 4.5 and 2025.12 (only their source was read), other radios, black-and-white radios, Linux and Windows. A restore onto a quad or a radio is a written procedure for you and Claude; it was not part of the tests.
- **Blackbox logs:** Betaflight 4.3 and newer. Real logs came from one 75 mm quad with 2026.6 and 2026.12, and from a few public logs of other quads with test versions. Logs of 4.5 and most faults (failsafe, power loss, a stopped motor, a frozen gyro) were only tested with invented logs.
  The limits for "too much" come from these few quads: on yours, compare with an earlier good flight. No filter or PID advice was flight tested.
- INAV, OpenTX and the old binary radio storage are not supported.
- The OSD preview needs macOS and Betaflight 2026.6 or newer on an STM32 board. Wings, flight plan and pitot builds are refused. Analog and GPS pictures were checked against the firmware code, never against real goggles.
- `diff all` is not the whole quad: ESCs, the ELRS receiver and a digital video unit keep their own settings.
- A backup of a radio always holds the models and settings. Sounds, pictures, scripts and themes are only listed, unless you name them.

### Safety

**Propellers off for everything on the bench,** until the last check is done. A wrong setting can start motors or flip a quad at the first arming.
The skills ask for a fresh backup and your clear yes before anything is overwritten, and for a check after it. They can be wrong: you decide what is loaded, and you test before you fly.
The plugin comes without any warranty. It is not made or approved by the Betaflight, EdgeTX or ExpressLRS projects.

### Privacy

**Keep the fleet folder private.** Backups can contain:

- the ELRS bind phrase or UID, with which others can bind to your receiver
- your registration number, craft and pilot names
- GPS and home position, and Wi-Fi passwords in files you save with them

Blackbox logs hold the craft name, the number of the controller and, with GPS, every place you flew over. The scripts leave these out of what they print, but they show the file name, which often has the craft name in it, and the log file still holds everything: think before you send one to somebody.

If the folder is in a git repository, make sure that it is a private one. Claude does not commit or push unless you ask. OSD pictures can show the craft and pilot name.

The plugin has no server. Your backups are not uploaded by its scripts, but Claude reads what it works on, as in every Claude Code session. The scripts contact only these:

| Who | When | What they learn |
|---|---|---|
| api.github.com, github.com | looking for releases | the names of the public repositories you follow |
| github.com, raw.githubusercontent.com | OSD preview | the Betaflight version and the board type |
| pypi.org, files.pythonhosted.org | OSD preview, `tune-filters` and `tune-pids`: `uv` fetches Pillow or numpy once | nothing about your quad |
| releases.astral.sh or github.com | the same three: `uv` fetches a Python if yours does not fit | nothing about your quad |
| build.betaflight.com | OSD preview with numbers as build options; `setup-fleet` when it looks up a build key | the Betaflight version; the build key |

`check-firmware` also makes Claude search the web and open makers' pages.

---

## Contributing

Each plugin has its folder in `plugins/` and its tests in `tests/`. `CLAUDE.md` has the layout and the rules. `tests/model3d-toolkit/smoke.sh` and `tests/fpv-toolkit/smoke.sh` test one plugin each.

## License

[MIT](LICENSE), with one exception: **`plugins/fpv-toolkit/scripts/harness/` is GPL-3.0 or later**, because it contains values and short passages adapted from Betaflight. Its [README](plugins/fpv-toolkit/scripts/harness/README.md) explains it.
The OSD preview downloads Betaflight's source and font when it needs them and builds a separate program on your computer. None of that is part of this repository.

The pictures in `docs/images/` show third-party products for illustration. Their names and logos belong to their owners. This project is not made, sponsored or approved by them, nor by Anthropic.

three.js, which the 3D viewer loads and packed files contain, is MIT licensed too.
