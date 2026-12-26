---
name: measure-from-photos
description: >-
  Measures real distances, sizes, hole positions and outlines in millimetres in a photo or drawing of an object. Load it before you read pixels off any picture to get a size, also for one quick
  distance without a 3D model: reading by eye gives wrong numbers. It sets the scale from a known size and proves it on another, straightens a tilted face, finds the camera that took a photo, and says how
  exact the result is. Use it for "how far apart are the holes in this photo", "how big is this, the case is 62 mm wide", "measure the hole spacing in this picture", "work out the proportions from these
  photos", "read the dimensions off this drawing", "straighten this photo of the board", "what should I measure with calipers". Not for checking the sizes of a finished 3D model (check-model), nor for
  counting or recognising things in a picture.
argument-hint: "[photo or drawing, and the sizes that are known]"
---

# Measure from photos and drawings

A picture gives proportions. Millimetres come only from a size that is already known. So every result needs one known size to set the scale and **a second one to prove it**.
A wrong scale is the most expensive error here: in one model it made every arm 40 % too thick.

## Commands

Shell variables do not survive between Bash calls, so start every call with these two lines.

```bash
export M3D_DATA="${CLAUDE_PLUGIN_DATA}"
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

If the session's permission rules refuse a command with variables, write one plain command per call with the full script path and leave `M3D_DATA` out:
the packages are then kept in `~/.cache/model3d-toolkit`, so `setup.mjs` must have run that way too.

```bash
# a flat face, straightened, with a millimetre grid
uv run -q --script "$S/rectify.py" --photo face.jpg --points face-points.json --size=-20,-15,20,15 --ppm 40 --grid 1 --out flat.png
# the camera that took a photo of the whole object
uv run -q --script "$S/fit-camera.py" camera-points.json --shots shots.json
# millimetres in the photo: where two pixels lie on the plane y = 15 (object frame), and how far apart they are
uv run -q --script "$S/through-camera.py" mm --shots shots.json --plane y=15 --px 545,520 --px 700,528
# the model through that camera, then both pictures laid over each other
node "$S/shots.mjs" "<model>" --shots shots.json --out renders
uv run -q --script "$S/photocmp.py" --photo photo.jpg --render renders/left.png --overlay --out cmp.png
# rounded corners: compare the bare body, rendered like that, with the photo and correct the points; then fit again. --patch = px, a little more than the corner radius in the photo
uv run -q --script "$S/through-camera.py" refine --shots shots.json --photo photo.jpg --render renders/left.png --points camera-points.json --patch 60 --out better-points.json
```

`--help` shows the format of the two kinds of points files, and how to run the scripts without `uv`. Exit code 1 means that a point or a known size is off, or that no check point was given: read which.
The `refine` and `shots.mjs` lines need a model and, once per computer, `node "$S/setup.mjs"`; the Python scripts do not.
Put the points files and results in a scratch folder, and the ones worth keeping in the model's `sources/`.

Read `${CLAUDE_PLUGIN_ROOT}/references/precision.md` before you start: which source to trust, what a printed number spans, traps, accuracy to claim.

## Steps

1. **List what is known.** Sizes from the user, a data sheet, a drawing, a standard part in the picture (USB-C opening, coin, bank card, standard screw or connector). Note for each what exactly it spans:
   overall length with or without feet, thread or head, hole centre or edge.
2. **Look at the picture at full size.** Crop and enlarge the area before you read pixels; a scaled-down picture costs several pixels. Check that it shows the right variant and is not mirrored or edited.
3. **Choose the method.**

   | Picture | Method |
   |---|---|
   | dimension drawing or straight-on photo from far away | px per mm on one known size, check on a second in the other direction |
   | flat face seen at an angle (front panel, board, label) | `rectify.py`: 4 or more known points on that face, better about 10, some of them marked `"check": true` |
   | whole object in perspective | `fit-camera.py`: 6 or more known points **at different heights**, plus check points |

4. **Read the check points before the result.** They took no part in the fit, so they prove the points and the proportions. If one is off by much more than the fitted ones, a point, a dimension or the variant is wrong: find out which.
   Do not drop the point to make the error smaller.
   **They do not prove the scale:** if all given sizes are wrong by the same factor, every error is still zero. Add one distance from another source than the points (ruler or coin in the picture, calipers, a second document)
   as a `known` entry in the points file; the script compares it. If it prints `SCALE NOT PROVED`, ask the user for one size, or say in the report that the scale rests on the given sizes alone.
   **An object with rounded corners** often gives `BAD` although nothing was read wrongly: the sizes mean sharp corners, the photo shows round ones. Build the bare body with an estimated edge radius, render it with the shot that was written,
   run `through-camera.py refine`, fit again with the new points, and repeat once.
5. **Measure**: on the straightened picture; or with `through-camera.py mm` on the plane where the thing lies (a knob or screw head on the plane of **its own** face, not of the panel); or by placing the model under the fitted camera and moving it until the overlay is grey.
   For a circle, read its left, right, top and bottom edge.
6. **Confirm by a second route** that did not produce the number: another photo, a sum that must give the total height, a hole pattern that must fit its counterpart, volume times density against the weight.
7. **Report** each value with its method, the scale and what proved it, the status and an honest tolerance. Write it into the part's spec (`dims[]`) if there is a model.

## Accuracy to claim

| Source | Status in the spec |
|---|---|
| printed on a drawing, data sheet, or measured by the user | `verified` |
| computed from such numbers | `derived` |
| straightened flat picture with a proved scale | `est.`; about 0.15 mm was reached on small parts with sharp photos |
| read through a fitted camera | `est.`; in a test on an object of 118 mm at 7 px per mm, with only its outside sizes known: 0.2 mm typical, 0.4 mm worst |
| depth of a relief, wall thickness, anything no photo shows edge-on | `est.`, with the reason |

These are results from good photos; pixels per mm set the limit. Work out your own from the error of the check points, and never claim better than that error.

## The caliper list

When the photos are used up, not before, ask the user for a few measurements: only estimates that they can reach without taking much apart and that move the picture or a clearance.
Say where to put the calipers and what you have now. Check each answer against a second known size before you move anything: a value that looks 1 mm off may be right but taken to the other face.
A new photo from a better angle is often easier for the user and worth more.
