#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""Puts a reference photo and a render of the same view side by side, and measures matching patches.

  uv run -q --script photocmp.py --photo P --render R --out result.png
        [--crop x,y,w,h] [--rcrop x,y,w,h] [--overlay] [--patch name=x,y,w,h[/x,y,w,h]] ...
  uv run -q --script photocmp.py --jobs jobs.json        a list of {"photo","render","out","crop","rcrop","overlay","patch":[...]}

Photo left (or on top), render right (or below). Coordinates are pixels of the PHOTO. For a render from a camera fitted to that photo
(fit-camera.py) they also hold for the render. For any other render give its own pixels in --rcrop, and after the slash in --patch.
--overlay adds a third picture: grey where both agree, red where the photo is brighter, cyan where the
render is brighter. A coloured rim along an outline is a shape or place error; an evenly coloured face is only a brightness difference.
--patch prints brightness L (0-255) p5 / p50 / p95 and the median colour. Compare all three numbers: a flat grey and a streaky metal can share a median.
The patches are outlined in the picture: look that each box lies on the same part in both, on every run.
A photo that a phone stored turned is set upright first; take the pixels from the upright picture.

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 pillow==13.0.0
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, json, os
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image, ImageDraw, ImageOps

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
for k in ('photo', 'render', 'out', 'crop', 'rcrop', 'jobs'): ap.add_argument('--' + k)
ap.add_argument('--overlay', action='store_true'); ap.add_argument('--patch', action='append', default=[])
a = ap.parse_args()
if not a.jobs and not (a.photo and a.render and a.out): ap.error('give --photo, --render and --out, or --jobs')
box = lambda s: [float(v) for v in s.split(',')] if isinstance(s, str) else list(s)
stat = lambda im, b: (lambda q: (np.percentile(q @ [.2126, .7152, .0722], [5, 50, 95]).round().astype(int), '#%02x%02x%02x' % tuple(np.median(q, 0).astype(int))))(np.asarray(im.crop([round(v) for v in (b[0], b[1], b[0] + b[2], b[1] + b[3])])).reshape(-1, 3).astype(float))

def job(j):
    P, R = (ImageOps.exif_transpose(Image.open(j[k])).convert('RGB') for k in ('photo', 'render')); k = R.width / P.width; own = j.get('rcrop')
    lines = [f"{j['out']}"]
    if abs(R.height / P.height / k - 1) > .01 and not own: lines.append(f'  NOTE: other proportions ({P.size} and {R.size}); use --rcrop, photo pixels do not fit this render')
    pc = box(j['crop']) if j.get('crop') else [0, 0, *P.size]; rc = box(own) if own else [v * k for v in pc] if j.get('crop') else [0, 0, *R.size]
    s = min(1400 / pc[2], 1000 / pc[3], 4); size = (round(pc[2] * s), round(pc[3] * s)); rs = (round(size[1] * rc[2] / rc[3]), size[1])
    cut = lambda im, c, z: im.resize(z, Image.LANCZOS, box=(c[0], c[1], c[0] + c[2], c[1] + c[3]))
    A, B = cut(P, pc, size), cut(R, rc, rs); O = None
    if j.get('overlay'):
        g = [np.asarray(x.resize(size).convert('L')) for x in (A, B)]; O = Image.fromarray(np.dstack([g[0], g[1], g[1]]))
    da, db = ImageDraw.Draw(A), ImageDraw.Draw(B)
    for t in j.get('patch', []):
        n, _, v = t.partition('='); p, _, r = v.partition('/'); p = box(p); r = box(r) if r else [x * k for x in p]; (lp, cp), (lr, cr) = stat(P, p), stat(R, r)
        lines.append(f"  {n:16s} photo L {lp[0]:3d}/{lp[1]:3d}/{lp[2]:3d} {cp}   render L {lr[0]:3d}/{lr[1]:3d}/{lr[2]:3d} {cr}   median {lr[1] - lp[1]:+d}, spread {lr[2] - lr[0]} for {lp[2] - lp[0]}")
        for d, c, z, b in ((da, pc, size, p), (db, rc, rs, r)):
            f = z[0] / c[2]; d.rectangle([(b[0] - c[0]) * f, (b[1] - c[1]) * f, (b[0] + b[2] - c[0]) * f, (b[1] + b[3] - c[1]) * f], outline=(255, 0, 255), width=2)
    ims = [x for x in (A, B, O) if x]; down = size[0] >= size[1] * 1.3; g = 6
    W, H = (max(i.width for i in ims), sum(i.height for i in ims) + g * (len(ims) - 1)) if down else (sum(i.width for i in ims) + g * (len(ims) - 1), max(i.height for i in ims))
    S = Image.new('RGB', (W, H), 'white'); q = 0
    for i in ims: S.paste(i, (0, q) if down else (q, 0)); q += (i.height if down else i.width) + g
    os.makedirs(os.path.dirname(os.path.abspath(j['out'])), exist_ok=True); S.save(j['out']); return '\n'.join(lines)

jobs = json.load(open(a.jobs)) if a.jobs else [vars(a)]
for j in jobs:
    for k in ('photo', 'render'):
        if not j.get(k) or not os.path.exists(j[k]): ap.error(f'no such {k}: {j.get(k)}')
    if not j.get('out'): ap.error('a job has no "out"')
with ThreadPoolExecutor() as ex:
    for t in ex.map(job, jobs): print(t)
