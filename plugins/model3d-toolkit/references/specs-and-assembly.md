# Specs and assembly

```
sources/   photos, drawings, CAD (never published)
   |
specs/<part>.json ----+----> assemble.mjs ----> viewer/data/  (generated)
assembly.mjs ---------+                              |
viewer/parts.js, viewer/build/*.js, viewer/parts/*.gltf.json ----> the page
```

`assemble.mjs` checks specs and assembly and writes nothing if it finds a fault. It is the only thing that writes `viewer/data/`. Its command is in the skill `create-model`; the full list of keys is at the top of the script.

## Frames

| Frame | Axes | Used in |
|---|---|---|
| Object | x = the object's right, y = forward, z = up, mm | `assembly.mjs`, the body's spec, placement table |
| Part | z out of its visible side; origin at the anchor, described in the spec's `geometry` | specs, builders |
| World | +X = the object's **LEFT**, +Y = up, +Z = front | the running page, `shots.mjs`, camera fits |

World = `[-x, z, y]` of the object frame. "The object's right" is the right hand of somebody who sits inside and looks forward: seen from the front it is on **your left**. Most mirrored models start with this mistake,
so check one asymmetric feature (a connector, a button) against a photo as soon as it is placed.

## A part spec: `specs/<part>.json`

```json
{
  "name": "Speed knob",
  "qty": 1,
  "geometry": ["Knurled ring with a turned cap. z 0 = face of the enclosure, z = axis."],
  "material": "Turned aluminium, clear anodised",
  "mass_g": 6.5,
  "dims": [
    { "name": "diameter", "value": 16, "unit": "mm", "source": "data sheet, page 2", "quote": "D 16.0", "checked": "2026-01-31", "status": "verified" },
    { "name": "gap", "value": 0.6, "unit": "mm", "source": "photo side.jpg, 11.8 px/mm", "checked": "2026-01-31", "status": "est.", "note": "knob to case" }
  ],
  "open_questions": ["Depth of the bore: no photo shows it."]
}
```

- Required: `name`, `geometry`, `material`, `dims`, `open_questions` (may be an empty list). Optional: `qty`, `mass_g`, `mass_status`, and your own keys such as `route` for a cable or `disagreements`.
- Every dimension has `name`, `value` (a number), `unit`, `source`, `checked` (YYYY-MM-DD) and `status`; `quote` and `note` are optional.
- **Status:** `verified` = printed in a source or measured by the user. `derived` = computed from verified numbers. `est.` = read off a picture or a guess; the source says what it is based on.
- A size that the user wants for something that does not exist yet is `est.`, with an open question "planned, not made yet".
- **Builders read their numbers from here,** with `dims(spec)`. A wrong name stops the page instead of drawing nonsense. So a correction is made in the spec, not in the code.
- Corrected values: put the old one into `note` ("was 15.2 until 2026-01-31, wrong photo") and into the README.
- `mass_g` is for one piece, `mass_status` takes the same three words as a dimension. Leave both out if nobody knows the mass.
- **All of it can be read on the published page.** Text under a key named `private` is left out of `viewer/data/`, but the better place for private remarks is no file of the model at all.

One spec or two? Give a part its own spec if it comes off by itself or has its own sources. Use `piece` for two shapes out of one spec, such as the front and rear half of a case.

## Placement: `assembly.mjs`

```js
export default ({ meta, add, dims }) => {
  const E = dims('enclosure');
  meta({ name: 'Desk fan', subtitle: 'model', groups: ['Enclosure', 'Fan'], front_label: { text: 'FRONT', at: [0, 30, 4] },
    variants: [{ key: 'finish', label: 'Finish', default: 'sand', options: [{ value: 'sand', label: 'Sand' }, { value: 'graphite', label: 'Graphite' }] }] });
  add({ id: 'case.front', part: 'enclosure', piece: 'front', label: 'Front half', group: 'Enclosure', at: [0, 2, 1.5], facing: 'front', explode: [0, 45, 0],
    status: 'derived', source: 'half the depth minus the front half' });
};
```

- `meta({ expected_size: { size: [32, 52, 30], source: 'user', variant: { plug: 'folded' } } })` = the overall width, depth and height that the source gives, **in the state that the source means** (plug folded, without cable). `null` for one that is not known, `tolerance` in mm (0.1 when left out),
  `hide: [...]` for parts that the number does not span: full ids, the start of ids (`'screw.*'`) or names of groups; a list for several states. Type the numbers of the source here, do not compute them from `dims()`: `facts.mjs` compares them with the finished meshes.
- `at` = where the part's origin sits, in the object frame. Compute it from `dims()`; a typed number needs a reason.
- `facing` = where the part's z looks: `top` (default, same axes as the object), `bottom`, `front`, `rear`, `left`, `right`. For the four sides, x and y of the part are as you see them when you look at that side: x to your right, y up.
- `rot` = degrees about the part's own x, y, z, before `facing`.
- `explode` = travel in mm in the object frame. A part that sits on another copies its travel. Keep the real order: what comes off first goes furthest, and nothing should pass through a neighbour.
- `status` and `source` are about the **place**, not the size.
- `id` is `kind.name` (the kind is not the `group` of the part list), for example `screw.upper_left`. The rules in `collisions.json` match on ids, so keep names regular.
- `mesh: 'grip'` uses `viewer/parts/grip.gltf.json`, unless `viewer/parts.js` has a case for that part: the case wins. A part without `mesh` needs a case.
- `when: { finish: 'sand' }` shows a part for some variants only. `hide_when_exploded` is for things that are nothing but cable.
- **One part, two positions** (a folding plug, a lid): two entries with the same part and label, and `when`. The page lists and counts only those of the chosen variant.

  ```js
  // meta: variants: [{ key: 'plug', label: 'Plug', default: 'out', options: [{ value: 'out', label: 'Out' }, { value: 'folded', label: 'Folded' }] }]
  for (const [v, turn] of [['out', 0], ['folded', -90]])
    add({ id: `pin.left_${v}`, part: 'plug-pin', label: 'Plug pin, left', group: 'Connectors', when: { plug: v },
      at: [-P.spacing / 2, rear, P.height], facing: 'rear', rot: [turn, 0, 0], explode: [0, -55, 0], status: 'est.', source: 'usual form' });
  ```

  The origin of the part is the hinge, so that only `rot` differs. Run the collision check for both values.
- Left and right pairs that are not symmetrical need a mirrored shape in the builder. A half turn makes a different part.

**Spinning parts:** `spin: { dir: 'CW', from: 'front', rps: 0.8 }`, with everything that turns in a child Group named `rotor`, turning about its local z. Say from which side `dir` is seen. Check that blades lean the right way for that direction.

**Cables** do not follow parts that travel. Set `mesh.userData.cable = true` and the viewer hides them when the model comes apart; `collisions.mjs` treats them as a part of their own.
Keep the route in the spec, with its two ends at the real connectors.

## Checks that belong here

`assemble.mjs --check` finds missing keys, numbers without a source or a real date, unknown parts, ids used twice, parts without a case in `parts.js`, and data older than its sources. A misspelled key in `dims[]` or `meta` is printed as a note.
The scripts that open or pack a model run this check first and stop if it fails.
It cannot know whether a number is true. `facts.mjs` compares `expected_size`; compare the parts with `--parts`, and the total height with the sum of the stack.
