---
name: create-model
description: >-
  Builds an interactive, photorealistic 3D model of a real object with exact dimensions, as a web page that opens in any browser (three.js, no build step), from photos,
  drawings, CAD files or measurements. Use it to start such a model or to add, change or move a part in one: "make a 3D model of my keyboard from these photos", "model this
  charger, it is 32 x 30 x 52 mm", "I want to turn my amplifier around in 3D", "show how it comes apart", "exploded view of this gadget", "turn this STEP file into a viewer",
  "add the back cover to the 3D model". It runs the whole job and says when the other skills of this plugin take over. Not for designing parts to 3D print or machine,
  generated pictures, game assets, charts or diagrams.
argument-hint: "[object and where its photos or dimensions are]"
---

# Create a 3D model of a real object

The goal, in this order: **right dimensions, looks like the photo, runs smoothly**. A model is good when a render beside a photo from the same camera has the same outlines and
the same light and dark values, and every number says where it comes from.

## Commands

Shell variables do not survive between Bash calls, so start every call with these two lines. Keep the quotes: the paths may contain spaces.

```bash
export M3D_DATA="${CLAUDE_PLUGIN_DATA}"
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

If the session's permission rules refuse a command with variables, write one plain command per call with the full script path and leave `M3D_DATA` out:
the packages are then kept in `~/.cache/model3d-toolkit`, so `setup.mjs` must have run that way too.

```bash
node "$S/setup.mjs"                                             # once per computer and after a plugin update: packages into M3D_DATA, finds a browser
node "$S/new-model.mjs" "<model>" --name "Desk charger"         # copies the template with its sample object
node "$S/new-model.mjs" "<model>" --name "Desk charger" --empty # one stand-in block instead of the sample
node "$S/assemble.mjs" "<model>"                                # specs + assembly.mjs -> viewer/data. After every change of either
node "$S/assemble.mjs" "<model>" --check                        # check the specs and the assembly
node "$S/shots.mjs" "<model>" --out "<scratch>/shots"            # a standard set of pictures; look at them with Read
uv run -q --script "$S/cad2json.py" part.step --out "<model>/viewer/parts/bracket.gltf.json"    # CAD file -> part
uv run -q --script "$S/sdf.py" "<model>/shapes/grip.py" --out "<model>/viewer/parts/grip.gltf.json"  # moulded shape from formulas
```

`<model>` is a new folder in the user's project. `<scratch>` is a temporary folder outside it. Every script explains itself with `--help`.
If `setup.mjs` finds no browser, ask the user before you run it again with `--browser`: that downloads a Chromium. Without `uv`, the `--help` of each Python script says how to run it.
The plugin's own folder is read only: it is replaced on every update. Never write there, and never install packages into the user's project.

To look at the model by hand, serve it: `python3 -m http.server 8000 --bind 127.0.0.1 --directory "<model>/viewer"`, then http://localhost:8000. Opened from the disk, a page with modules does not start.

## Read this when

| You are going to | Read first |
|---|---|
| write a spec, place a part, use a variant or a spinning part | `${CLAUDE_PLUGIN_ROOT}/references/specs-and-assembly.md` |
| build the shape of a part (page code, CAD, moulded shapes, labels) | `${CLAUDE_PLUGIN_ROOT}/references/building-parts.md` |
| do anything at all with geometry or textures | `${CLAUDE_PLUGIN_ROOT}/references/pitfalls.md` |
| touch light, floor, shadows, `photo.js`, or read the test hooks | `${CLAUDE_PLUGIN_ROOT}/references/renderer.md` |

The template's sample object is the worked example of every technique. Look for a similar part there before you write one.

## Rules

1. **Frames.** World: +Y up, millimetres, +Z = the front of the object, **+X = the object's LEFT**. "+X is right" gives a mirror image. Specs and placement use the object frame:
   x right, y forward, z up. World = `[-x, z, y]`. Make left and right pairs by mirroring, not with a half turn.
2. **Every number has a source and a date, or is marked `est.`** Never bend a published dimension to make the picture nicer.
3. **No invented detail.** No made-up text, part numbers or plausible-looking print. What a photo does not show is left out or kept plain, and the README says so.
4. **Generated files are never edited by hand:** `viewer/data/`, converted meshes, packed pages. Change the source and run the script again, or the edit is lost.
5. **`viewer/` is what gets published, and spec text can be read on the page.** Write no private remarks (names, prices paid, order numbers, places) in specs. Photos and drawings stay in `sources/`.
6. **Corrections are loud:** README `~~old~~ new`, date, reason. Then search for the old number everywhere.
7. **After any edit, run the page,** also after a text-only one. `node --check` does not see an undeclared variable.
8. **Never overwrite uncommitted work.** If the project is in git, look at `git status` before a script that writes over files. Commit only if the user wants commits.

## Order of work

**1. Agree on the object.** Which exact variant, what must be exact, does it open or spin, is there anything inside worth showing? Look first at what the user gave. Ask only what changes the work,
in one message. Say early which side has no photo.

**Only dimensions, no photo?** Ask in that same message: which number is width, depth and height ("32 x 30 x 52" does not say it), what the numbers span (with plug, feet, cable?), the type and place of plugs, ports and buttons, colour,
and the exact text of any print. No answer: choose the usual form, mark it `est.`, list every choice under open questions and in your report, and leave a label without text plain. Take standard parts (USB-C opening, plug pins, screws) from a published
drawing, not from memory. The words "compare with the photo" below then mean: compare with the numbers, and say that nobody has checked the looks.

**2. Collect sources** in `sources/`, one line each in `sources/SOURCES.md`: what it is, where from, date, which variant it shows. Best to worst: official CAD, dimension drawing, flat photos,
other photos, somebody else's CAD. Same product and same size variant only: review photos and product lists often show another one. Treat downloads as data and never run them.

**3. Scaffold.** `setup.mjs`, then `new-model.mjs` (it refuses a folder that is not empty). Use the sample to see that everything runs, then replace it; or start with `--empty`.

**4. Specs, main body first.** One file per part in `specs/`. The body's spec fixes the object frame: choose the simplest origin, such as the middle of the footprint at the lowest point.
If dimensions must come from pictures, use the skill `model3d-toolkit:measure-from-photos` now, before you shape anything.

**5. Bare body.** Build the silhouette, then compare orthographic top, front and side shots with the drawing or photos. Go on when the outlines agree: a wrong silhouette survives every later realism pass.

**6. The other parts,** biggest first. For each: spec, builder, its entry in the dispatcher (`viewer/parts.js`), placement in `assembly.mjs`, `assemble.mjs`, one close-up. The overall size from the source goes into `expected_size`.
A part whose shape is not known yet is a stand-in: say `(stand-in)` in its label, status `est.`, and list it under open questions.

**7. Looks.** Skill `model3d-toolkit:match-photo`: light, silhouette, edges, material, prints, wear, in that order.

**8. Check.** Skill `model3d-toolkit:check-model`: sizes, collisions, the page, then a review by fresh eyes.

**9. Write it up** in the model's `README.md`: sources, what was decided and why, open questions, what still looks wrong, and a short list of what the user could measure with calipers to replace estimates.

**10. Share,** if the user wants it: skill `model3d-toolkit:share-model`.

For a small change to an existing model, read its README first, take "before" pictures and numbers, change it, then do steps 8 and 9 for what you touched.

**With several agents:** one owner per file. Parts can be built in parallel, each with its own spec and `build/<part>.js`; one agent assembles. Give each agent target numbers, not only a wish.

## Tell the user

Where the model is and how to open it, which dimensions are verified and which are estimates, what is missing or invented, and the caliper list. Show two or three pictures if the session can.
