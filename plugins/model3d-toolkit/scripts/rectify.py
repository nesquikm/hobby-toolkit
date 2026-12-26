#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""Straightens a flat face in a photo (board, label, plate) so that it can be traced and measured in millimetres.

  uv run -q --script rectify.py --photo P --points points.json --size=x0,y0,x1,y1 [--ppm 40] [--grid 1] [--limit mm] --out flat.png

points.json: [{"name": "hole FL", "mm": [-10, 10], "px": [412, 233]}, ..., {"name": "USB corner", "mm": [..], "px": [..], "check": true}]
mm = the face's own axes, x right, y UP. 4 or more points, best about 10 pads or holes of known position; "check" points are not used for the fit.

Check points prove the points and the proportions, NOT the absolute scale: with every given size wrong by the same factor the fit is still perfect. Only a size from another
source proves the scale. Put it into the list as an entry of its own:
    {"known": 50, "px": [[120, 80], [905, 92]], "source": "steel ruler beside the board"}
px = the two ends of something of known length that lies in the same plane, or "between": ["hole FL", "hole FR"] = the names of two points. It must not be where
the "mm" numbers came from: the script cannot see that.
Exit 1 if it differs by more than 1 % (at least 0.3 mm, so a size under 30 mm proves less: use a long one). Without one the script prints SCALE NOT PROVED; that is for you to settle, not an error.
--size = the area to draw, mm; write it with "=", because it usually starts with a minus. --ppm = pixels per mm of the result. --grid draws a line every N mm, every fifth in red with
its number, so that coordinates can be read off the picture. Only for flat faces: a part that stands h mm above the face is shifted by about h x tan(view angle).
Exit 1: a point is off by more than --limit (default 0.5 % of the spread of the points), a known size does not agree, or there is no check point.
A photo that a phone stored turned is set upright first; take the pixels from the upright picture.

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 pillow==13.0.0
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, json, sys
import numpy as np
from PIL import Image, ImageDraw, ImageOps

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
for k in ('photo', 'points', 'size', 'out'): ap.add_argument('--' + k, required=True)
ap.add_argument('--ppm', type=float, default=40); ap.add_argument('--grid', type=float, default=0); ap.add_argument('--limit', type=float); a = ap.parse_args()
def die(t): print(t, file=sys.stderr); sys.exit(2)  # 2 = wrong use
try:
    pts = json.load(open(a.points)); known = [p for p in pts if 'known' in p]; pts = [p for p in pts if 'known' not in p]; [(float(p['mm'][1]), float(p['px'][1])) for p in pts]; x0, y0, x1, y1 = map(float, a.size.split(','))
    names = {p.get('name'): p['px'] for p in pts}
    for q in known:
        if not str(q.get('source', '')).strip() or not float(q['known']) > 0: raise ValueError('a known size needs a length above 0 and a "source"')
        q['ends'] = q['px'] if 'px' in q else [names[n] for n in q['between']]
        if np.shape(np.array(q['ends'], float)) != (2, 2): raise ValueError('a known size needs two ends, "px": [[x, y], [x, y]] or "between": [name, name]')
except (OSError, ValueError, KeyError, TypeError, IndexError) as e: die(f'points or --size not understood: {type(e).__name__} {e}')
if x1 <= x0 or y1 <= y0 or a.ppm <= 0: die('--size is x0,y0,x1,y1 with x1 > x0 and y1 > y0')
if (x1 - x0) * (y1 - y0) * a.ppm ** 2 > 1e8: die('the picture would have more than 100 megapixels: use a smaller --ppm')
fit = [p for p in pts if not p.get('check')]
if len(fit) < 4: die('4 or more fit points are needed')
M, U = (np.array([p[k] for p in fit], float) for k in ('mm', 'px'))
cm, sm, cu, su = M.mean(0), M.std(), U.mean(0), U.std(); m, u = (M - cm) / sm, (U - cu) / su
A = np.vstack([r for (x, y), (X, Y) in zip(m, u) for r in ([x, y, 1, 0, 0, 0, -X * x, -X * y, -X], [0, 0, 0, x, y, 1, -Y * x, -Y * y, -Y])])
_, sv, Vt = np.linalg.svd(A); Hn = Vt[-1].reshape(3, 3)
if sv[7] < 5e-3 * sv[0]: die('the points do not fix the plane: three of four on one line, or the same point twice')
H = np.array([[su, 0, cu[0]], [0, su, cu[1]], [0, 0, 1]]) @ Hn @ np.array([[1 / sm, 0, -cm[0] / sm], [0, 1 / sm, -cm[1] / sm], [0, 0, 1]])  # mm -> px
ap_ = lambda G, q: (lambda v: v[:, :2] / v[:, 2:])(np.c_[np.asarray(q, float), np.ones(len(q))] @ G.T)
back = ap_(np.linalg.inv(H), [p['px'] for p in pts])
lim = a.limit or .005 * float(np.hypot(*np.ptp(M, 0))); bad = 0
for p, b in zip(pts, back): d = b - p['mm']; print(f"{'CHECK' if p.get('check') else 'fit  '} {p.get('name', p['mm'])}: {np.hypot(*d):.2f} mm (dx {d[0]:+.2f}, dy {d[1]:+.2f}){'  TOO FAR' if np.hypot(*d) > lim else ''}"); bad |= np.hypot(*d) > lim
if not any(p.get('check') for p in pts): print('WEAK: no check point; with exactly 4 points the fit is perfect whatever they are'); bad = 1
for q in known:
    e = ap_(np.linalg.inv(H), q['ends']); d, m = float(np.linalg.norm(e[0] - e[1])), float(q['known']); no = abs(d - m) > max(.01 * m, .3); bad |= no
    print(f'SCALE {d:.2f} mm in the picture, {m:g} mm by {q["source"]}, factor {d / m:.3f}{"  WRONG: the sizes behind the points and this one cannot both be right" if no else ""}')
for q in known:
    if float(q['known']) < 30: print(f'   A short size proves little: {float(q["known"]):g} mm with the 0.3 mm that are allowed shows the scale to {30 / float(q["known"]):.0f} % only. Use a longer one')
if not known: print('SCALE NOT PROVED: check points show proportions only. Add a "known" size from another source (--help), or say in the report that the scale rests on the given sizes alone')
k = a.ppm; W, Hh = round((x1 - x0) * k), round((y1 - y0) * k)
G = H @ np.array([[1 / k, 0, x0], [0, -1 / k, y1], [0, 0, 1]]); G = G / G[2, 2]
im = ImageOps.exif_transpose(Image.open(a.photo)).convert('RGB').transform((W, Hh), Image.PERSPECTIVE, G.ravel()[:8], Image.BICUBIC); d = ImageDraw.Draw(im)
if a.grid:
    for ax, (lo, hi) in enumerate(((x0, x1), (y0, y1))):
        for n in range(int(np.ceil(lo / a.grid)), int(hi / a.grid) + 1):
            v = n * a.grid; c = (255, 0, 0) if n % 5 == 0 else (0, 200, 255)
            if ax == 0: q = (v - x0) * k; d.line([(q, 0), (q, Hh)], c); n % 5 or d.text((q + 2, 2), f'{v:g}', c)
            else: q = (y1 - v) * k; d.line([(0, q), (W, q)], c); n % 5 or d.text((2, q + 2), f'{v:g}', c)
im.save(a.out); print(f'{a.out} {W}x{Hh}, {k:g} px/mm; limit {lim:.2f} mm'); sys.exit(int(bad))
