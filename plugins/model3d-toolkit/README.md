# Model 3D Toolkit

Skills that let Claude Code build photorealistic, dimension-exact, interactive 3D models of real objects for the browser, from photos, drawings, CAD files and caliper values.

- `create-model`: the whole job, from sources to a finished model
- `measure-from-photos`: millimetres from photos and drawings, with a proof of the scale
- `match-photo`: makes the model look like the photo
- `check-model`: sizes, overlaps, page errors, review by fresh eyes
- `share-model`: private-text scan, one offline HTML file, or a web page

Install in a Claude Code session:

```
/plugin install model3d-toolkit --marketplace nesquikm/hobby-toolkit
```

Ask, for example: "Make a 3D model of my desk charger, it is 32 x 30 x 52 mm, the photos are in ./photos."

Needs Node.js 20 or newer, a Chrome, Chromium or Edge browser, and `uv` (or Python 3.12 or newer) for the photo and CAD tools. On first use a setup script
installs a few npm packages into the plugin's data folder. Full description, limits and installation: https://github.com/nesquikm/hobby-toolkit

MIT license.
