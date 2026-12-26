---
name: check-model
description: >-
  Checks an existing browser 3D model made with this plugin and says what is wrong: real sizes against the specs, parts that overlap or float, room around spinning parts, mirrored
  labels, page errors, memory leaks, what an edit changed, and a critical review by fresh eyes. Use it after every change and for "are the dimensions right", "check the model",
  "is anything overlapping", "why is this part floating", "the 3D page stays black", "something looks broken in the viewer", "did my change break anything", "is it ready",
  "review the 3D model". It finds and explains faults. Not for getting unknown sizes out of a photo (measure-from-photos), for making it prettier (match-photo) or for the
  private-text scan before publishing (share-model).
argument-hint: "[model folder] [what changed or what looks wrong]"
---

# Check a model

Each check proves one thing only. Say in the report what was checked and what was not, and paste numbers from the last run, never from memory.

## Commands

Shell variables do not survive between Bash calls, so start every call with these two lines.

```bash
export M3D_DATA="${CLAUDE_PLUGIN_DATA}"
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

If the session's permission rules refuse a command with variables, write one plain command per call with the full script path and leave `M3D_DATA` out:
the packages are then kept in `~/.cache/model3d-toolkit`, so `setup.mjs` must have run that way too.

```bash
node "$S/assemble.mjs" "<model>" --check       # specs: keys, unknown parts, unique ids, numbers without a source
node "$S/facts.mjs" "<model>"                  # sizes measured on the meshes, against expected_size; triangles, bytes, mirrored or covered prints, parts turned inside out; --parts: every part
node "$S/collisions.mjs" "<model>"             # overlapping pairs with depth, floating parts
node "$S/clearance.mjs" "<model>"              # only with spinning parts: distance of every part to the volume they sweep
node "$S/page.mjs" "<model>"                   # the page under a strict CSP: console, drawing while idle, texture growth. About half a minute, needs internet
node "$S/shots.mjs" "<model>" --shots "<scratch>/shots.json" --out "<scratch>/after"
uv run -q --script "$S/pixdiff.py" "<scratch>/before" "<scratch>/after" --out "<scratch>/diff"
```

Exit code 0 = nothing found, 1 = findings, 2 = wrong use or a missing tool, which is not a result. If a script says that something is missing, run `node "$S/setup.mjs"`.
If a script stops because `viewer/data` does not match the specs, run `node "$S/assemble.mjs" "<model>"` and start again.
`--help` lists the flags. Independent checks may run at the same time, at most two browsers at once.

## Which checks for which change

| Change | Needed |
|---|---|
| text, a note in a spec | assemble `--check`, page |
| material, print | page, close-ups from three sides beside the photo, pixdiff for the rest |
| shape or place | the above, facts, collisions, and clearance if something spins |
| cable or wire route | collisions, and look at wire against wire yourself |
| light, `photo.js` | everything: every material was tuned under that light |
| a new model, a realism pass | everything, then the review below |

For a change, take the pictures and numbers of the **untouched** model first. Without a "before" there is nothing to compare with.
`facts.mjs`, `collisions.mjs` and `clearance.mjs` write everything to a file with `--json`.

## Read the results

**Facts.** The overall size is compared only if `assembly.mjs` has `expected_size` (`${CLAUDE_PLUGIN_ROOT}/references/specs-and-assembly.md`); add it if a source gives one. The script does not read `dims[]`: compare each part with them yourself,
number by number with a tolerance, in the state that the source meant (`--variant`, `--hide`). A plug that is out adds to the depth. The meshes in the page count, not the code that built them:
offsets get lost when geometry is merged, and code that "says the right number" still drew a part at the wrong height.
Then ask whether the spec itself is right: does each number span what the source meant (with feet, without plug)? If a source is missing, that is a finding. Possibly mirrored prints are a list to look at; after looking, `--ok "text"` silences one. No entry does not prove that a print reads right.
A covered print usually faces the wrong way. Only prints made with `print()` are tested for that, and only against closed bodies and things less than 0.3 mm in front. A plane much larger than the face it lies on escapes the test: cut it to the printed area.

**Collisions.** Explain every pair. Look at the overlap in a close-up before you allow it. Real contact (a screw in its hole, a plug in its socket) goes into `<model>/collisions.json` with a reason and the depth it may have
(format: `--help`), as narrow as possible. Never allow a pair to make the run green. Two kinds are false and mean a bad mesh: a part turned inside out, and a thin part that is open on one side. Repair the mesh.
A floating part usually misses the thing that holds it. Check other variants (`--variant key=value`) and states (`--hide id`) too: a cable may be right with the battery and cut through the case without it.

**Clearance.** `gap` is the true distance to the space the rotor sweeps, `beside` the distance seen along its axis. Name the one you quote. Do not make a clearance smaller without writing down why.

**Page.** Any console error, a failed request, drawing while nothing moves or growing texture counts is a fault. A timeout without a message is usually a script error in a module.

**Pixdiff.** Two runs of the same model are not identical pixel by pixel. Measure that noise once with two runs of the same version; a compact changed area away from your edit is a real side effect.

**Your own eyes.** Open every picture. Take the hero view, low front, rear, both sides, top, below, exploded, dark theme, and a close-up of each thing you changed.
Read every label. Count the holes and slots and see that each has its whole outline: no script compares them with the photo. Hide the cover once and look for screws that hang in the air. Shot format and test hooks: `${CLAUDE_PLUGIN_ROOT}/references/renderer.md`.
What typically goes wrong and how it looks: `${CLAUDE_PLUGIN_ROOT}/references/pitfalls.md`.

## Review by fresh eyes

For a new model or a realism pass, let somebody review who did not build it: a subagent, if the session can start one, otherwise you after rereading the photos first. Give it the photos, the model folder,
these commands and this order:

> Change nothing. Try to prove the model wrong. Compare renders with the photos from the same direction, one part at a time and as a whole picture. Check the README's claims and the sources of the numbers.
> Return numbered faults, worst first, each with evidence (crop, numbers) and a proposed fix, and a list of what you did not check.

Check each finding before you act on it. Fix the kind of fault, not only the example. Then have the **result** reviewed again: corrections often go too far, for example from opaque to glass.
Stop when a round finds only small things. For a small fix, looking at the close-ups yourself is enough.

## Report

Worst fault first, with numbers and a picture; then what passed; then what was not checked. If asked only to check, do not change the model: propose the fixes.
Write the results and the date into the model's README, with the known limits.
