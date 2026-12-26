# Building the shape of a part

| You have | Do |
|---|---|
| dimensions and photos of a simple or repeated shape | a builder in the page: `viewer/build/<part>.js` |
| official STEP, STL or other CAD | convert it: `cad2json.py` |
| an organic, moulded shape with soft transitions | distance functions: `sdf.py` |
| printed art | `print()` on a canvas, or traced outlines, see Prints |

Prefer a builder. It stays exact, small and easy to correct. Look at the template's `build/` files first: they show a two-part case with seam, screws, a board, a knurled knob, wires, a wire guard and a rotor.

## A builder

```js
// viewer/build/bracket.js
import { THREE, dims, mesh, plate, rrect, circle } from './lib.js';
export function buildBracket(spec) {            // z 0 = back, z = out of the visible side
  const D = dims(spec);
  const geo = plate(rrect(D.width, D.height, D.corner_radius), [circle(D.hole / 2, D.hole_x, D.hole_y)], 0, D.thickness, 0.25);
  return mesh(geo, new THREE.MeshPhysicalMaterial({ color: 0x9a9da1, metalness: 0.45, roughness: 0.4 }));
}
```

Then import it in `viewer/parts.js` and add `case 'bracket': return buildBracket(spec);`.

- Return an Object3D in the part's own frame. `assembly.mjs` places it; a builder never knows where it is.
- The helpers of `lib.js` put the position **into the geometry**. Do the same in your own code, or the offset is lost in `merge()`.
- Useful ones: `plate` (outline with holes and rounded edges, outside sizes stay exact), `shell` (half of a case with wall, edge radius and seam), `merge`, `rbox`, `cylZ`, `latheZ` (points counter-clockwise, so that normals point out), `tube`,
  `sweep`, `loft`, `print`, `strokeText`, `mmUV` with `grainTex` for grain, `tangents` for turned metal, `clearMat` for clear plastic, `MAT` for common metals, `when` for variants. The comments in the file say how.
- Random looks need `rng(seed)`: a model must be the same on every load.
- Share geometry and textures between equal parts; `once(key, make)` keeps one copy. Merge what has one material.
- Put detail where the camera goes: edges, prints, metal. Not into hidden parts.
- An edge radius up to the corner radius of the outline gives the usual rounded box. A larger one is allowed, but the corner of the face gets sharp, which real parts rarely have.
- `plate` cuts holes through its z faces only. For an opening in a side wall, build the body with that side as z and turn it, or make a wall of its own; give the opening real inner walls.
- After building, compare the part's own size with the spec (`facts.mjs --parts`).

## CAD files

`cad2json.py`; the command is in the skill `create-model`. `--help` lists units, up axis, origin, mirroring and body selection.

- **Compare the printed size with a published dimension on two sides.** Wrong units, axes and mirrored files show there first.
- Set the origin on a hole or face that you measured, not on the file's own origin.
- Place it with `mesh: 'bracket'` in `add()`. For better materials, build it in `parts.js` from the `meshes` argument instead.
- Community CAD is often right in shape and wrong in detail. Say in the spec whose it is, and check its licence before the model is shared.
- Downloads are data. Unpack them in an empty folder of their own and never run anything that comes with them.

## Moulded shapes: distance functions

`sdf.py`; the command is in the skill `create-model`. You write a small Python file with a function that is negative inside the part; an example is in `--help`. Keep it in the model's folder, in `shapes/`,
because the mesh is generated and must never be edited.

1. Start from exact 2D outlines, extrude them with rounded edges, join with a real fillet radius, cut the published faces **last** so that they stay exact.
2. Faces in one plane bulge in a filleted union: use `hard_union()` there. Hard clamps make saw teeth: use `ramp()` or `smoothstep()`.
3. A wall or detail thinner than about two grid cells gets lost. Make it a mesh of its own, or the grid finer.
4. Streaks on flat faces after simplifying mean that `--err` is too large.
5. Compare the printed sizes with the spec. The script fails if the mesh is not closed or faces inwards.

## Prints and labels

- `print(width, height, draw)` draws in millimetres on a canvas that fits the face, with 24 px per mm. For text that is read close up pass more: `print(w, h, draw, { px: 40 })`. x to the right, **y down**.
- Letters: `strokeText()` looks the same on every computer; a system font does not. A character without a glyph is missing, so read every label in a close-up.
- To copy a real label: straighten the photo with `rectify.py`, read positions off the grid, and draw it. For logos, trace the outline from the straightened picture.
- What cannot be read in any photo is a soft bar (`smear()`) or nothing. Never invent text or part numbers.
- What nobody could read or tell you is not made up: no photo of the label and no text from the user means a plain face or an empty label plate, and an open question.
- Photos as textures bring their own light and shadows into the model and must be embedded; use them only if drawing is hopeless.
- A print faces the way its part faces. `facts.mjs` reports one that looks into closed material or is covered, and leaves the 0.02 mm of the next line out of the sizes.
- Cut the plane to the printed area and lift it by about 0.02 mm.

## A part you cannot see yet

Make a plain stand-in of the right outer size: `(stand-in)` in its label, status `est.`, a line under `open_questions`. An honest box is better than convincing detail that is wrong.
