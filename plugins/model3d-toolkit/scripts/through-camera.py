#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""Measures in a photo whose camera is known (shots.json from fit-camera.py), and improves the points of that camera.

  uv run -q --script through-camera.py mm --shots shots.json [--shot name] --plane y=44.3 --px 812,455 [--px ...]
  uv run -q --script through-camera.py refine --shots shots.json [--shot name] --photo P --render R --points points.json --out better.json [--range 14] [--patch 22]

mm      Prints where the line of sight through each pixel meets a plane, in the object frame in mm (x right, y forward, z up), and the distance from one --px to the next.
        --plane: x, y or z = the height of the surface that is being measured. A part that stands proud (knob, screw head) needs the plane of ITS OWN face, not of the panel behind it.
        It also prints how many mm one pixel is there: no reading is better than that.
refine  For an object with rounded edges. You know its sizes, which describe sharp corners, but the photo shows only the rounded ones, so no pixel is right. Fit the camera once with the
        corners as well as you can read them (fit-camera.py may say BAD, it writes the shot all the same). Build the bare body with an estimated edge radius, render it through that camera (shots.mjs).
        This looks up how far each rendered corner is from the photographed one, and writes the points with corrected pixels. Fit again, render again, and repeat once.
        Points without a corner in the render, or whose surroundings do not look alike, keep their pixels and are listed. --range = the largest shift to look for, --patch = half the width
        of the compared square, in px: it must reach past the round of the corner, so about 1.2 times the corner radius in the picture. Exit 1 if fewer than 5 points could be corrected.

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 pillow==13.0.0
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, json, sys
import numpy as np
from PIL import Image, ImageFilter, ImageOps

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument('what', choices=('mm', 'refine'))
for k in ('shots', 'shot', 'plane', 'photo', 'render', 'points', 'out'): ap.add_argument('--' + k)
ap.add_argument('--px', action='append', default=[]); ap.add_argument('--range', type=int, default=14); ap.add_argument('--patch', type=int, default=22); a = ap.parse_args()
def die(t): print(t, file=sys.stderr); sys.exit(2)  # 2 = wrong use
for k in ('shots', *(('plane', 'px') if a.what == 'mm' else ('photo', 'render', 'points', 'out'))):
    if not getattr(a, k): die(f'{a.what} needs --{k}')
try:
    shots = json.load(open(a.shots)); s = next(q for q in shots if a.shot in (None, q['name'])); W, H = s['width'], s['height']
    eye, tgt, up = np.array(s['eye'], float), np.array(s['target'], float), np.array(s.get('up') or [0, 1, 0], float)
except StopIteration: die(f'no shot {a.shot} in {a.shots}')
except (OSError, ValueError, KeyError, TypeError) as e: die(f'{a.shots}: {type(e).__name__} {e}')
if len(shots) > 1 and not a.shot: die('several shots: say which with --shot, ' + ', '.join(q['name'] for q in shots))
F = tgt - eye; F /= np.linalg.norm(F); X = np.cross(F, up); X /= np.linalg.norm(X); Y = np.cross(X, F); f = H / 2 / np.tan(np.radians(s['fov'] / 2))
world, obj = (lambda o: np.array([-o[0], o[2], o[1]], float)), (lambda w: np.array([-w[0], w[2], w[1]]))

if a.what == 'mm':
    try: ax, v = a.plane.split('='); ax = 'xyz'.index(ax.strip().lower()); v = float(v); P = [tuple(map(float, p.split(','))) for p in a.px]; assert all(len(p) == 2 for p in P)
    except (ValueError, AssertionError): die('write --plane y=44.3 --px 812,455')
    e, last = obj(eye), None
    def hit(p):
        d = obj(F * f + X * (p[0] - W / 2) - Y * (p[1] - H / 2)); t = (v - e[ax]) / d[ax] if abs(d[ax]) > 1e-9 else -1
        return e + d * t if t > 0 else None
    for p in P:
        q = hit(p)
        if q is None: die(f'{p}: this line of sight does not meet the plane {a.plane}')
        near = [hit((p[0] + dx, p[1] + dy)) for dx, dy in ((1, 0), (0, 1))]; one = max((np.linalg.norm(n - q) if n is not None else np.inf) for n in near)
        print(f'px {p[0]:g},{p[1]:g} -> x {q[0]:.2f}  y {q[1]:.2f}  z {q[2]:.2f} mm   (1 px = {one:.2f} mm)' + (f'   {np.linalg.norm(q - last):.2f} mm from the one before' if last is not None else '')); last = q
    sys.exit(0)

try:
    P, R = (ImageOps.exif_transpose(Image.open(n)).convert('RGB') for n in (a.photo, a.render)); pts = json.load(open(a.points)); block = pts[s['name']]; L = [q for q in block['points'] if 'known' not in q]
except (OSError, ValueError, KeyError, TypeError) as e: die(f'{type(e).__name__} {e}')
if P.size != (W, H) or R.size != (W, H): die(f'photo {P.size}, render {R.size} and shot {(W, H)} must have one size')
def edges(im):  # strength of the edges, the strongest of the three colours: the light differs between photo and render, the edges do not
    b = np.asarray(im.filter(ImageFilter.GaussianBlur(1.5)), float); gy, gx = np.gradient(b, axis=(0, 1)); return np.hypot(gx, gy).max(2), gx.sum(2), gy.sum(2)
(ep, _, _), (er, gx, gy) = edges(P), edges(R); n, r, done = a.patch, a.range, 0
unit = lambda q: (q - q.mean()) / (q.std() + 1e-9)
for q in L:
    w = world(q['obj']) if 'obj' in q else np.array(q['world'], float); d = w - eye; u = np.array([W / 2 + f * (d @ X) / (d @ F), H / 2 - f * (d @ Y) / (d @ F)]); x, y = np.round(u).astype(int); why = None
    if not (n + r <= x < W - n - r and n + r <= y < H - n - r): why = 'too close to the border of the picture'
    else:
        cut = np.s_[y - n:y + n + 1, x - n:x + n + 1]; gxx, gyy, gxy = (gx[cut] ** 2).mean(), (gy[cut] ** 2).mean(), (gx[cut] * gy[cut]).mean(); lo, hi = np.linalg.eigvalsh([[gxx, gxy], [gxy, gyy]])
        if hi < 4 or lo < .06 * hi: why = 'no corner here in the render, only a straight edge or a flat face; a wide round corner needs a larger --patch'
        else:
            t = unit(er[cut]); C = np.array([[(t * unit(ep[y + j - n:y + j + n + 1, x + i - n:x + i + n + 1])).mean() for i in range(-r, r + 1)] for j in range(-r, r + 1)]); j, i = np.unravel_index(C.argmax(), C.shape)
            if C[j, i] < .6: why = f'photo and render do not look alike here (likeness {C[j, i]:.2f})'
            elif not (0 < i < 2 * r and 0 < j < 2 * r): why = 'shift larger than --range'
    if why: print(f'  kept   {q.get("name", w)}: {why}'); continue
    top = lambda m, c, p: .5 * (m - p) / (m - 2 * c + p) if m - 2 * c + p else 0  # parabola through the best value and its neighbours
    dx, dy = i - r + top(C[j, i - 1], C[j, i], C[j, i + 1]), j - r + top(C[j - 1, i], C[j, i], C[j + 1, i]); new = u + [dx, dy]; old = np.array(q['px'], float); done += 1
    q['px'] = [round(float(v), 2) for v in new]; print(f'  moved  {q.get("name", w)}: photo is {dx:+.1f}, {dy:+.1f} px from the render, likeness {C[j, i]:.2f}; px now {q["px"]}, was {old.tolist()}')
json.dump(pts, open(a.out, 'w'), indent=1); print(f'{a.out}: {done} of {len(L)} points corrected. Now fit-camera.py again'); sys.exit(done < 5)
