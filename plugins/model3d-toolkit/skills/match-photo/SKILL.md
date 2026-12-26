---
name: match-photo
description: >-
  Makes an existing browser 3D model look like the real thing: puts a render beside a photo of the object from the same camera, finds what differs, and corrects light, edges, materials,
  colours, printed labels and wear. Use it for looks: "make it look more real", "it looks like plastic CGI", "photorealistic please", "the metal looks like putty", "the black is too grey",
  "the colour is off", "compare the model with this photo", "add the printed label", "the glass looks wrong". Not for wrong sizes or parts in the wrong place (measure-from-photos),
  not for editing photos or generating pictures.
argument-hint: "[model folder] [what looks wrong, or a reference photo]"
---

# Make the model look like the photo

Realism is a comparison, not a taste. Work with a photo, a render from the same direction, and numbers for matching patches. Without a photo of the object, ask for one, or say that the material is a guess.

## Commands

Shell variables do not survive between Bash calls, so start every call with these two lines.

```bash
export M3D_DATA="${CLAUDE_PLUGIN_DATA}"
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

If the session's permission rules refuse a command with variables, write one plain command per call with the full script path and leave `M3D_DATA` out:
the packages are then kept in `~/.cache/model3d-toolkit`, so `setup.mjs` must have run that way too.

```bash
node "$S/shots.mjs" "<model>" --shots shots.json --out before           # the untouched model first
node "$S/shots.mjs" "<model>" --shots shots.json --out after
# photo beside render, overlay, and brightness of matching patches (pixels of the photo; after the slash pixels of the render)
uv run -q --script "$S/photocmp.py" --photo photo.jpg --render after/left.png --crop 400,300,600,400 --rcrop 380,310,600,400 \
  --patch lid=520,340,60,40/500,350,60,40 --out cmp.png
# what else did the change touch?
uv run -q --script "$S/pixdiff.py" before after --out diff
```

Without `uv`, `--help` says how to run the Python scripts. If a script says that packages or a browser are missing, run `node "$S/setup.mjs"` once. Work in a scratch folder, not in the model. Look at every picture with Read, enlarged.

Read `${CLAUDE_PLUGIN_ROOT}/references/realism.md` first: recipes per material. `${CLAUDE_PLUGIN_ROOT}/references/renderer.md` before you touch light or `photo.js`,
`${CLAUDE_PLUGIN_ROOT}/references/building-parts.md` for labels and bevels, `${CLAUDE_PLUGIN_ROOT}/references/pitfalls.md` when something looks strange.

## Order

Every step depends on the ones before it. After a change to an earlier one, compare the later ones again.

1. **Light.** The studio in `photo.js` is tuned and shared by all materials. If everything is pastel or all blacks look grey, the light or the exposure was changed. Do not darken a material to fight a reflection.
2. **Silhouette.** If the outline differs, stop and correct the shape (skill `model3d-toolkit:measure-from-photos`). No material hides a wrong outline.
3. **Edges and relief.** Real bevels and fillets, seams, gate marks. Plastic and metal are recognised by the highlight on their edges; a perfectly sharp edge is the strongest sign of CG.
4. **Materials,** measured against the photo.
5. **Prints and labels.** Read every one in a close-up, on both sides of the object.
6. **Small honest irregularity:** wires that differ from each other, uneven solder, faint grain. No scratches or dirt that the photo does not show.

## Compare properly

- Same view: a camera fitted to the photo (`fit-camera.py`, skill `model3d-toolkit:measure-from-photos`) or the nearest direction in `shots.json`.
- **Look at the crops first,** one part at a time; numbers confirm what you see.
- Compare p5, p50 and p95 of a patch, not only the middle: a dead flat grey and a streaky metal can share a median. Compare R, G and B too, because neutral black often comes out navy.
- Look at several photos. Their light and white balance differ, so aim between them. Photos of the real thing beat the maker's own renders for colour.
- Judge gloss and black from several heights, low front and low rear included. One flattering angle hid a plate that turned white from everywhere else.
- Look at the whole picture as well: does it stand on the floor, is it dark under the feet? Every part can pass while the picture still looks like CG.

## Then

Compare `before` and `after` with `pixdiff.py`: only what you meant to change may differ. Run the page check of `model3d-toolkit:check-model`, and look once at dark theme, x-ray and the Fast quality, because clear and back-lit parts need their own look there.
After a larger pass let fresh eyes review the result (described in check-model): the first round of corrections often goes too far.
Write into the model's README what still looks like CG and what was invented.
