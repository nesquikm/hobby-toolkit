# Precision: the right shape in the right place

Do this before any material work. A wrong silhouette survives every realism pass. Script commands are in the skill `measure-from-photos`.

## Order of trust

1. Official CAD (STEP, STL). The shape is real; where the part sits may still be an estimate.
2. A dimension drawing by the maker. Printed numbers are `verified`; what you measure between them on the picture is `est.`, because drawings are often not to scale.
3. The user's own caliper values. `verified`, after a check against a second size.
4. A straight-on render or product photo by the maker. Renders may show another version.
5. Photos of the finished object, by the user or in reviews.
6. Somebody else's CAD: say so, and test its origin, axes and mirroring on its own holes.

**What does the number span?** An overall length may end at the prongs of a plug. "16 x 16" may be a 16 mm bolt circle and not a square. A thread size is not the head size.
**Does the picture show this variant?** Product lists use one picture for several sizes. Review units carry other chips and stickers.
**Sources disagree?** Keep both in the spec under `disagreements` and say which one the model follows and why. A published size beats an estimate.

## Scale

- **Points that fit each other do not prove the scale.** With all given sizes 1.4 times too large, `fit-camera.py` and `rectify.py` still report errors of 0 mm, on the check points too. Check points find a wrong point, wrong proportions or a mirrored side.
  The absolute scale needs one distance from another source: a ruler or coin in the picture, calipers, a second document. Give it to the script as a `known` entry (`--help`). Without one it prints SCALE NOT PROVED: then say so in the report.
- Set it on one known feature, prove it on a second, better a third, in another direction and from another source. Write px per mm and the features into the spec.
- Use the longest known feature for the scale: the reading error of a pixel or two is then smaller.
- The scale holds only at the depth of that feature. A front face 20 mm nearer to a camera at 400 mm looks about 5 % larger.
- Straight-on pictures from far away are best. A phone close up bends the proportions; the user can step back and zoom in.

## Flat faces: rectify.py

- Points on the **same plane** only. A part that stands h mm above the face is shifted by about h x tan(view angle): measure it with `through-camera.py mm` on the plane of its own face.
- Spread the points to the edges of the face. Four are the minimum; with exactly four the fit error is zero and proves nothing, so more points and check points are needed. A plain panel with nothing but its four corners: fit the camera of the photo from the whole object and measure with `through-camera.py`, or use the picture and write into the report that no check point proves it.
- Hole centres and pad centres are better than rounded corners, which have no exact place.
- Read coordinates off the grid. The face's axes are x right, y **up**, seen from outside. The back face is seen mirrored: write down which side x belongs to.

## Whole objects: fit-camera.py

- Points in the object frame (`obj`: x right, y forward, z up) or in the viewer's world axes (`world`). The object's right is on **your** left when you face its front. Pixels from the top left of the **uncropped** photo: the fit assumes the lens centre in the middle of the picture.
- Six or more points at different heights and depths, spread over the picture. Points in one plane do not fix the distance.
- **Rounded corners:** width, depth and height describe sharp corners, which the photo does not show. Reading the rounded ones was 5 px off in one test, and the script rejected the camera although every point had been read well.
  Render the bare body through that first camera and let `through-camera.py refine` correct the pixels; two rounds brought the check points under about 2 px.
- Take them from verified sizes, not from what you want to find out.
- Under about 3 px of error on a photo of some 1400 px is good; the script fails above 0.3 % of the longer side, or 3 px if that is more. Look at the check points: one that is off by much more than the rest means a wrong point, variant or dimension. Do not use that camera. If all agree, the scale is still open until a `known` size agrees too.
- A very long lens, or a flat object, leaves distance and focal length open; the shape is still right.
- With a good camera the photo is a measuring tool: put its shot into `shots.mjs` and compare with `photocmp.py --overlay`. Agreement is grey. **A coloured rim along an outline is an error of shape or place;
  an evenly red or cyan face only differs in brightness.** The overlay found errors that looking at two pictures side by side had missed.

## Outlines

- Start with orthographic top, front and side shots of the bare body over the drawing. Perspective hides outline errors.
- Trace every face from its own straight view. Side panels that were traced from a top view got three windows that do not exist.
- Smooth a traced curve before you build from it (smoothing spline, about 0.05 mm on small parts). Raw points show as waves in reflections.
- Straight lines, arcs and symmetric halves are usually meant to be exact: use the line and the arc, not the points.

## Second route

Every important position is confirmed by something that did not produce it: a photo from another side, a second trace by somebody who has not seen your numbers, a sum (stacked parts against the total height),
a fit (hole pattern on hole pattern, plug in socket), or volume times density against the weight. Average two traces only if they agree.

Then measure **the meshes in the running page** (`facts.mjs`), not the numbers that built them. Compare positions as numbers with a tolerance: the test "the lens is behind the front frame" passed while the lens sat 20 mm too deep.

Keep one placement table in the model's README: part, position, rotation, evidence, status. Add the vertical stack and the total size to test against.

## Caliper values

Check a value against a second one before you move a part. A reading that seemed 1.2 mm off was correct: the other face of the foot had been measured, which the total height showed.
Ask for the user's own photo before you model their own modification. With 6 to 8 known points on a board, `rectify.py` placed its solder joints within about 0.2 mm; the first guess had been wrong.
