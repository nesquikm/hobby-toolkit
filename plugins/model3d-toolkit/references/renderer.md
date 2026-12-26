# Renderer, shots and test hooks

## The studio: `viewer/photo.js`

One file holds light, floor, backdrop, ambient occlusion and shadows. While something moves, you see a quick frame. When the view rests, the floor shadow is computed and the picture is refined: `DEFAULTS.samples` = 192 frames with slightly different
light, lens and pixel positions are averaged (`LITE.samples` = 32 on touch devices). Then nothing is drawn until the next change. The **Fast** quality is a plain render with the same lights.

Rules:

- **Do not tune the light for one part.** All materials were chosen under this light; changing it means comparing all of them with the photos again.
- It patches the shader text of three.js **0.170.0** and stops with an error if that text is not found. Do not change the version in the import map.
- It must be imported before the first material is compiled. `app.js` does that; keep the order.
- The floor and all lengths follow the size of the object, taken from exact vertices.
- `material.clone()` drops shader callbacks. Use `keepHooks(source, clone)`.
- Settings are in `DEFAULTS` with comments. For a try by eye: `__model.photo.relight({ sun: 1.6 })` in the browser console.
- Touch devices get a lighter set (`LITE`): fewer samples and smaller shadow maps.

Flags for special parts:

| Flag | Where | Effect |
|---|---|---|
| `noAO` | mesh.userData | leaves it out of ambient occlusion: thin or clear parts that get black dots or outlines |
| `floorBlock` 0..1 | mesh.userData | blocks only that share of the light on the floor: tinted or clear parts |
| `noShadow`, or `castShadow = false` | mesh.userData, mesh | throws no shadow |
| `xrayHide` | mesh.userData | hidden when its part is faded: tint layers that ignore opacity |
| `cable` | mesh.userData | hidden when the model comes apart; a part of its own in the collision check |
| `when` | object.userData, set by `when()` | visible only for these variant values |
| `localEnv` | material.userData | polished metal: reflects the neighbouring parts |

Performance: detail is cheap, waste is not. Textures and geometries must stay constant while orbiting and nothing may be drawn at rest; `page.mjs` checks both. An early version of this renderer leaked until it held 40 GB of graphics memory.

## Shots: `shots.mjs`

The command is in the SKILL.md files; every key is explained by `--help`. Without `--shots` it takes a standard set. A set for before and after:

```json
[{ "name": "hero", "dir": "iso", "dpr": 2 },
 { "name": "low", "dir": [1, 0.15, 0.9], "dpr": 2 },
 { "name": "rear", "dir": [-0.8, 0.6, -1], "dpr": 2 },
 { "name": "top", "dir": "top", "ortho": true },
 { "name": "exploded", "dir": "iso", "explode": 100 },
 { "name": "dark", "dir": "iso", "theme": "dark" },
 { "name": "knob", "dir": [0.3, 0.4, 1], "target": [11, 30, 15], "zoom": 5, "dpr": 2 },
 { "name": "page", "page": true, "width": 1400, "height": 900 }]
```

- `dir` is the direction from the object to the camera, in world axes: +X is the object's left.
- `ortho` for comparing with drawings; a fitted camera from `fit-camera.py` for comparing with photos.
- In the other shots a small part is only a few dozen pixels wide. Take a close-up with `target` and `zoom`, or `show` it alone. `target` is in world millimetres: get the centre from `facts.mjs --parts` and convert it with `[-x, z, y]`.
- Faint straight wedges in a soft shadow on a pale flat face come from the limited number of light directions. `"samples": 1024` in the shot removes them; in a test the picture then took 1.4 s in place of 0.4 s.
- The first shot is slower than the rest, because it compiles the shaders.

## Test hooks

`window.__model` in the page, used by all scripts. Keep the names if you change `app.js`:

`ready`, `whenReady`, `THREE`, `scene`, `camera`, `controls`, `renderer`, `photo`, `parts()`, `match(ids)`, `show(ids, only)`, `hide(ids)`, `reset()`, `isolate(id)`, `setExplode(0..100)`, `setVariant(key, value)`,
`setQuality('photo' | 'fast')`, `setView(name or direction)`, `needsRender()`.
`shots.mjs` also uses `setMode('solid' | 'xray' | 'wire')` and `applyTheme()`. For your own tries there are `select(id)` and `setTheme('light' | 'dark')`.

After a change from the console or from a builder that finishes later, call `needsRender()`, or the old picture stays. Spinning pieces are child Groups named `rotor`, turning about local z.
