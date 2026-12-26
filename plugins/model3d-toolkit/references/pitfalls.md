# Pitfalls

Every one of these happened in real models. Look here when something looks strange.

## What you see and what it usually is

| You see | Look for |
|---|---|
| the colour behind a part shines through it, streaks on a thin skin, a wall seems transparent | faces turned inside out |
| two surfaces flicker or show stripes when the view turns | two faces in one plane |
| a small part sits at the origin or at the wrong height | an offset lost when geometry was merged |
| a dark outline of something behind a clear part | ambient occlusion; set `noAO` |
| a print reads backwards or is stretched | UV direction, or a canvas with another shape than the face |
| a part is missing, no error | no case in the part dispatcher, wrong group, hidden by a variant |
| the page never gets ready | a script error in a module; `page.mjs` prints it |
| a slanted triangle covers part of a hole or slot | the face was not closed correctly. `plate()` and `shell()` stop with an error in that case; your own code with `ShapeGeometry` or `ExtrudeGeometry` does not |
| the model is a mirror image | "+X is right": +X is the object's **left** |
| the model floats or sinks | the box used for the floor is not made from exact vertices |

## Geometry

- **Offset lost when merging.** A helper that sets `mesh.position` loses it when only `.geometry` is merged. Put offsets into the geometry (`geometry.translate`).
- **`ExtrudeGeometry`:** outline counter-clockwise, holes clockwise. A negative `bevelOffset` tears the caps: inset the outline yourself and keep `bevelOffset: 0`. `curveSegments` also sets how round the holes are; use about 64 for a visible bore.
  An array of shapes makes one group of faces per shape; code that takes "the first" misses the rest.
- **Inside-out parts nearly look right** from outside. Check the normal of one face by number. Lathe profiles must run so that normals point outward.
- **Mirroring flips the winding.** A mirrored node is handled by three.js; geometry that is baked or merged after mirroring must have its triangles turned.
- **Two faces in one plane flicker.** Recess or tuck one by 0.02 mm or more. For labels, lower the surface below. A `polygonOffset` with a slope pulled a label through a part 1 mm in front of it, seen from far away.
- **The origin of a downloaded file is not the origin of your object,** and a "left" and "right" file may be flipped in another axis. Place by measured holes.
- **A changed part lifts what stands on it.** Follow the stack upwards.
- **Closing an open mesh can reveal an overlap that was always there.** Explain it; do not reopen the mesh.
- **Overall size:** from the vertices of visible meshes. `Box3.expandByObject` also counts hidden variants, and its quick mode is too large for turned parts.

## Materials and textures

- Bump and normal maps do not reach the clear coat: that is `clearcoatNormalMap`. On tight corners a normal map breaks the highlight into dashes.
- A strong, very smooth clear coat on a dark flat plate turns it into a white sheet from low angles.
- A clear tint made with multiply blending ignores `opacity`; hide it in x-ray (`xrayHide`).
- X-ray and dark theme need their own look at clear and back-lit parts: some stay solid, some glow.
- **Canvas shape = face shape.** A 2:1 canvas on a 1:3 face stretched text until it looked mirrored. Read the text on every side after any change of UVs.
- Cut a label's plane to its printed area, or it collides with its neighbours.
- `material.clone()` drops shader callbacks without a word: use `keepHooks(source, clone)` from `photo.js`.
- `ctx.filter = 'blur()'` for each stroke took 30 seconds in one label. Draw sharp, blur once.
- A system font differs between computers, and so does the label. Draw letters as strokes or outlines when the print matters.

## Behaviour

- Look at every variant and state, not only the default one: a cable cut into the body only when the battery was taken out.
- A spinning part and what turns with it belong in one Group named `rotor`, turning about its local z.
- Everything on screen must rest when nothing changes. After a change made in code, call `__model.needsRender()`.

## Process

- **Scripts that write over uncommitted work.** A copy step once wiped finished changes. Look at `git status` first.
- **Edits by script:** a `//` comment in the middle of a long line switched off the rest of it, and a part vanished. A clean-up regex once took brackets out of the code. Read the diff, then run the page.
- **A realism pass that "corrects" a documented detail** needs the same evidence as adding it. Knurled pillars were made smooth after misreading one photo.
- **Every reported number names its measurement.** "About 9 mm of room" was 5.2, measured properly.
- **It works on a plain local server** does not mean that it works on a host with a strict content policy. Only `page.mjs` tests that.
- **Numbers copied from an older run** into the README. Paste from the last one.
