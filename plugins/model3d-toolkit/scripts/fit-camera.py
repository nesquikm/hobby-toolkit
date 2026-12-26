#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "scipy==1.18.1"]
# ///
"""Finds the camera that took a photo, from points whose place on the object is known. The photo then becomes a measuring tool.

  uv run -q --script fit-camera.py points.json --shots shots.json [--limit px]

points.json: {"left": {"w": 1400, "h": 933, "points": [
    {"name": "front left screw", "obj": [-28.3, 28.3, 16.2], "px": [487, 237]}, ...
    {"name": "top of the knob",  "obj": [0, 0, 45.9],        "px": [700, 120], "check": true} ]}}
obj = object frame in mm (x right, y forward, z up), or "world": [...] in viewer axes (+X = the object's LEFT, +Y up, +Z front).
px = pixels from the top left of the UNCROPPED photo; w, h = its size.
Give 6 or more points that do not all lie in one plane, spread over the picture; "check" points do not take part in the fit. At least one is needed,
better two: a wrong point, one wrong dimension or a mirrored side shows there first.

Check points prove the points and the proportions, NOT the absolute scale: with every given size wrong by the same factor the fit is still perfect. Only a size from another
source proves the scale. Put it into the list as an entry of its own:
    {"known": 24.25, "between": ["left edge of the coin", "right edge of the coin"], "source": "2 euro coin, diameter"}
between = the names of two points of the list; "known" = their distance in mm as measured with a ruler or calipers, or printed in a second document. It must not be
where the "obj" numbers came from: the script cannot see that.
Exit 1 if it differs by more than 1 % (at least 0.3 mm, so a size under 30 mm proves less: use a long one). Without one the script prints SCALE NOT PROVED; that is for you to settle, not an error.
Prints the error of each point in px and in mm at its distance. shots.json gets one shot per photo for shots.mjs ("eye", "target", "up", "fov", "width", "height").
The lens is taken as free of distortion with its centre in the middle of the picture. A very long lens or a flat set of points leaves distance and
lens length open: fix it with "f": <focal length in px> (= focal length in mm x picture width / sensor width).
Exit 1: a point is off by more than --limit (default 0.3 % of the longer side, at least 3 px), a known size does not agree, there is no check point, or the points are flat without "f".

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 scipy==1.18.1
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, itertools, json, sys
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation as Rot

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('points'); ap.add_argument('--shots', required=True); ap.add_argument('--limit', type=float); a = ap.parse_args()
def die(t): print(t, file=sys.stderr); sys.exit(2)  # 2 = wrong use
try: photos = json.load(open(a.points))
except (OSError, ValueError) as e: die(f'{a.points}: {e}')
shots, weak = [], 0
for name, s in photos.items():
    try:
        w, h, pts, known = s['w'], s['h'], [q for q in s['points'] if 'known' not in q], [q for q in s['points'] if 'known' in q]
        for q in pts:
            if 'obj' in q: x, y, z = q['obj']; q['world'] = [-x, z, y]
            q['world'], q['px'] = [float(v) for v in q['world']], [float(v) for v in q['px']]
            if len(q['world']) != 3 or len(q['px']) != 2: raise ValueError(f'point {q.get("name")}: 3 numbers for the place, 2 for px')
        at = {q.get('name'): np.array(q['world']) for q in pts}
        for q in known:
            if not str(q.get('source', '')).strip(): raise ValueError('a known size needs a "source"')
            if len(q['between']) != 2 or not set(q['between']) <= set(at) or not float(q['known']) > 0: raise ValueError(f'known {q["known"]}: "between" must name two points of the list: {q["between"]}')
    except (KeyError, TypeError, ValueError) as e: die(f'{name}: {type(e).__name__} {e}. Needed: w, h, points with obj or world, and px')
    fit = [p for p in pts if not p.get('check')]
    X, U = (np.array([p[k] for p in fit], float) for k in ('world', 'px')); c0 = X.mean(0); size = np.linalg.norm(np.ptp(X, 0)); L = max(w, h)
    if len(fit) < (4 if s.get('f') else 5): die(f'{name}: too few points to fit: {len(fit)}, needed {4 if s.get("f") else 5}, better 6 or more')
    def proj(p, X):
        q = (X - c0) @ Rot.from_rotvec(p[:3]).as_matrix().T + [p[3] * size, p[4] * size, np.exp(p[5]) * size]  # camera axes: x right, y down, z forward
        z = np.maximum(q[:, 2], 1e-3); return np.c_[w / 2 + np.exp(p[6]) * L * q[:, 0] / z, h / 2 + np.exp(p[6]) * L * q[:, 1] / z], z
    logf = np.log(s['f'] / L) if s.get('f') else np.log(3.0); stiff = 1e4 if s.get('f') else 0.3
    err = lambda p: np.r_[(proj(p, X)[0] - U).ravel(), stiff * (p[6] - logf)]
    best = None
    for d in itertools.product((-1, 0, 1), repeat=3):  # start from 26 sides, 4 turns each
        if d == (0, 0, 0): continue
        F = -np.array(d, float) / np.linalg.norm(d); r = np.cross(F, [0, 0, 1] if abs(F[1]) > .9 else [0, 1, 0]); r /= np.linalg.norm(r); R0 = np.array([r, np.cross(F, r), F])
        for t in range(4):
            q0 = np.r_[(Rot.from_euler('z', 90 * t, degrees=True) * Rot.from_matrix(R0)).as_rotvec(), 0, 0, np.log(np.exp(logf) * L * 1.0 / max(np.linalg.norm(np.ptp(U, 0)), 1)), logf]
            q = least_squares(err, q0, max_nfev=40)
            if best is None or q.cost < best.cost: best = q
    p = least_squares(err, best.x, loss='soft_l1', f_scale=2, max_nfev=2000).x; R = Rot.from_rotvec(p[:3]).as_matrix(); f = float(np.exp(p[6]) * L)
    eye = c0 - R.T @ np.array([p[3] * size, p[4] * size, np.exp(p[5]) * size]); dist = np.linalg.norm(eye - c0)
    u, z = proj(p, np.array([q['world'] for q in pts], float)); e = np.linalg.norm(u - np.array([q['px'] for q in pts]), axis=1); chk = np.array([bool(q.get('check')) for q in pts])
    flat = np.linalg.svd(X - c0)[1][-1] / size < .02
    print(f'{name}: fit {np.sqrt((e[~chk] ** 2).mean()):.1f} px rms over {len(fit)} points, eye {eye.round(1).tolist()}, f {f:.0f} px, {f / dist:.2f} px/mm at the middle')
    for q, ei, zi, uu in zip(pts, e, z, u): print(f"   {'CHECK' if q.get('check') else 'fit  '} {q.get('name', q['world'])}: {ei:.1f} px = {ei * zi / f:.2f} mm  (dx {uu[0] - q['px'][0]:+.1f}, dy {uu[1] - q['px'][1]:+.1f})")
    if flat and not s.get('f'): print('   WEAK: the points lie in one plane; distance and lens length are a guess'); weak = 1
    if not chk.any(): print('   WEAK: no check point, so nothing proves this camera'); weak = 1
    lim = a.limit or max(3, .003 * L); far = [q.get('name', q['world']) for q, ei in zip(pts, e) if ei > lim]
    if far: print(f'   BAD: off by more than {lim:.1f} px: {", ".join(map(str, far))}. A wrong point, wrong size or wrong variant: do not use this camera'); weak = 1
    for q in known:
        d, m = float(np.linalg.norm(at[q['between'][0]] - at[q['between'][1]])), float(q['known']); no = abs(d - m) > max(.01 * m, .3); weak |= no
        print(f'   SCALE {" - ".join(q["between"])}: {d:.2f} mm in the points, {m:g} mm by {q["source"]}, factor {d / m:.3f}{"  WRONG: the sizes behind the points and this one cannot both be right" if no else ""}')
    for q in known:
        if float(q['known']) < 30: print(f'   A short size proves little: {float(q["known"]):g} mm with the 0.3 mm that are allowed shows the scale to {30 / float(q["known"]):.0f} % only. Use a longer one')
    if not known: print('   SCALE NOT PROVED: check points show proportions only. Add a "known" size from another source (--help), or say in the report that the scale rests on the given sizes alone')
    shots.append(dict(name=name, eye=eye.round(4).tolist(), target=(eye + R[2] * dist).round(4).tolist(), up=(-R[1]).round(6).tolist(), fov=round(float(np.degrees(2 * np.arctan(h / 2 / f))), 5), width=w, height=h))
json.dump(shots, open(a.shots, 'w'), indent=1); print(f'{len(shots)} shots -> {a.shots}'); sys.exit(weak)
