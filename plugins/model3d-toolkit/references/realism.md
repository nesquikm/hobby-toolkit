# Realism: recipes and limits

The order of work and how to compare are in the skill `match-photo`. The template's sample object has working code for most of this: copy from there, do not rebuild it from the table.

## Recipes

| Look | How |
|---|---|
| Moulded opaque plastic | `mouldedPlastic({ color, k })` from `photo.js`; real edge radii; very fine grain, because coarse grain reads as leather. Start black at about `0x2a2b2e`, not at 0: nothing real is that dark |
| Thin smoked or tinted plastic | light through the wall that depends on its thickness, stored per vertex. Not `opacity`: that looks like glass |
| Clear plastic, glass | nearly clear in the middle, denser at the edges; flags `noAO` and `floorBlock`. A dark clear part must still write depth, or the inside shows through |
| Frosted panel | `transmission` with a little scattering, else it turns brown over dark parts; too much glows. It costs a second pass over everything opaque |
| Painted or anodised metal | metalness about 0.45, not 0.8 and more, which goes black. Turned faces need a tangent around the axis for the streaky highlight |
| Polished metal | a dark mirror that reflects **its own neighbours** (material flag `localEnv`). Without them it looks like putty |
| Brushed or knurled metal | brushing: anisotropy along the lines. Knurls: geometry if they are visible at the edge, a normal map if not |
| Camera lens, display glass | black glossy barrel, dark coated glass, no point light on it |
| Shrink wrap, film | one closed skin with the shape of what is inside; wrinkles in the clear coat's own normal map (`clearcoatNormalMap`) as well; folds near corners in the geometry |
| Printed label | `building-parts.md`, section Prints |
| Sticker on a curved face | sample the surface below, lay the grid along it **by arc length**, lift by the real thickness (about 0.1 mm), tuck the rim in and close it underneath. A flat plane stands off at the ends |
| Circuit board | parts placed from a straightened photo, chip leads, plated edges of the pads, layers visible in the board edge, print dimmer than you think |
| Fabric, rubber | rough, no clear coat, soft edges; the weave as a fine normal map |
| Small pockets and gaps | darkness stored per vertex, or real geometry; the still already shades gaps |
| Gloss control | `specularIntensity`, `roughness`, clear coat. `envMapIntensity` does nothing here, because the light comes from `scene.environment` |

## Edges

Almost no real edge is sharp. Moulded parts have 0.2 to 0.5 mm radii, bent sheet has its bending radius, cut sheet a tiny broken edge. Give the bevel enough segments to be smooth in a close-up and correct normals.
Add the seam between two halves as a real groove with its own small radii: it catches light and shadow, and a drawn line does not.

## Colour and brightness

- Compare p5, p50 and p95 per patch, and R, G and B. Take patches that lie on the same part in both pictures; `photocmp.py` draws them, so look.
- A cast in one photo comes from its light. Do not copy it before a second photo confirms it.
- Aim between photos and write down what stays different. One material cannot match two different rooms.
- Use `show` for a colour sample of one part, not a selected part: selecting may tint it.
- Faint patches on flat walls at low sample counts come from the renderer. Raise `samples` in the shot before you blame the material.

## Small honest irregularity

Three wires that hang a little differently, a label 0.3 mm off centre if the photo shows it, uneven solder. Use a seeded random generator of its own for each thing, so that adding one wire does not move all others.
No scratches, dust or dirt that the photo does not show.

## Known limits

Light does not bounce from part to part, and the floor takes no colour from the object. Reflections are not blocked by other parts, except through ambient occlusion and `localEnv`. Do not fight this with materials.
Name in the README what still looks like CG and what was invented, such as a side that no photo shows.
