#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""Test data for smoke.sh. The "photo" is a render of the sample object from a known camera; where its points land in the picture is computed here,
without the code under test.   fixtures.py cam <dir>    before the render: shot, points      fixtures.py photo <dir> <render.png>   photo.jpg, face.jpg
                               fixtures.py tick <flat.png>   where is the tick above the knob on the straightened face?"""
import json, sys
import numpy as np
from PIL import Image

W, H, EYE, TGT, FOV, FOOT, FRONT = 1200, 900, (110, 130, 330), (0, 56, 0), 24, 1.2, 15
def px(world, rng=None):
    e, t = np.array(EYE, float), np.array(TGT, float); z = (e - t) / np.linalg.norm(e - t); x = np.cross([0, 1, 0], z); x /= np.linalg.norm(x); y = np.cross(z, x)
    f = H / 2 / np.tan(np.radians(FOV / 2)); v = np.array(world, float) - e; p = np.array([W / 2 - f * (v @ x) / (v @ z), H / 2 + f * (v @ y) / (v @ z)])
    return (p + (rng.normal(0, .4, 2) if rng is not None else 0)).round(1).tolist()

cmd, d = sys.argv[1:3]
if cmd == 'cam':
    rng = np.random.default_rng(7); obj = lambda x, y, z: [-x, z, y]
    C = {f'{k}{i}': [x, y, z] for i, (k, x, y, z) in enumerate((k, x, y, z) for k, x, y in (('fl', -31, 15), ('fr', 31, 15), ('bl', -31, -15), ('br', 31, -15)) for z in (1.2, 113.2)) if (k, z) != ('br', 1.2)}  # sharp corners of the case; the render has round ones
    P = {**C, 'a': [-31, 2, 30], 'b': [31, 2, 30], 'c': [-31, -15, 90], 'd': [31, -15, 20], 'e': [0, 15, 113.2], 'f': [0, -15, 113.2], 'g': [-11.5, 27.6, 30.2], 'h': [20, 15, 95]}
    pts = [{'name': k, 'obj': v, 'px': px(obj(*v), rng), **({'check': True} if k in 'gh' else {})} for k, v in P.items()]
    mid = np.array([W / 2, H / 2]); read = [{'name': k, 'obj': v, 'px': (np.array(px(obj(*v), rng)) + 6 * (mid - px(obj(*v))) / np.linalg.norm(mid - px(obj(*v)))).round(1).tolist(), **({'check': True} if i > 4 else {})} for i, (k, v) in enumerate(C.items())]  # as somebody reads rounded corners: too far in
    F = [(-20, 10), (20, 10), (20, 100), (-20, 100), (0, 53), (-18, 60), (10, 20), (-25, 30)]
    face = [{'name': f'{x},{y}', 'mm': [x, y - 40], 'px': px([x, y + FOOT, FRONT], rng), **({'check': True} if i > 5 else {})} for i, (x, y) in enumerate(F)]
    pts.append({'name': 'case width', 'known': 62, 'between': ['a', 'b'], 'source': 'calipers'}); face.append({'name': 'fan to knob', 'known': 50, 'px': [px([-20, 20 + FOOT, FRONT]), px([-20, 70 + FOOT, FRONT])], 'source': 'ruler'})
    dump = lambda n, o: json.dump(o, open(f'{d}/{n}', 'w'), indent=1)
    dump('truth.json', [{'name': 'left', 'eye': EYE, 'target': TGT, 'fov': FOV, 'width': W, 'height': H}]); dump('camera-points.json', {'left': {'w': W, 'h': H, 'points': pts}}); dump('face-points.json', face); dump('camera-read.json', {'left': {'w': W, 'h': H, 'points': read}})
    bad = json.loads(json.dumps(pts)); bad[-2]['obj'][2] -= 5; dump('camera-bad.json', {'left': {'w': W, 'h': H, 'points': bad}})
    bad = json.loads(json.dumps(face)); bad[-2]['mm'][0] += 3; dump('face-bad.json', bad)
    for k, l, key in (('camera', pts, 'obj'), ('face', face, 'mm')):  # every given size 1.4 times too large: only the known size can tell
        big = [{**p, key: [1.4 * v for v in p[key]]} if key in p else p for p in l]
        for n, q in (('scale', big), ('open', big[:-1])): dump(f'{k}-{n}.json', {'left': {'w': W, 'h': H, 'points': q}} if k == 'camera' else q)
elif cmd == 'photo':
    im = Image.open(sys.argv[3]).convert('RGB'); im.save(f'{d}/photo.jpg', quality=95)
    ex = Image.Exif(); ex[274] = 6; im.rotate(90, expand=True).save(f'{d}/face.jpg', quality=95, exif=ex)  # stored turned, as phones do
else:
    a = np.asarray(Image.open(d).convert('L')).astype(int)[15 * 40 - 50:15 * 40 + 20, 1210:1320]; x = np.where((a < 90).sum(0) > 20)[0]  # 40 px/mm, x -20.., y ..15. A lamp would not do: it sits 0.8 mm deep
    cx = (x.mean() + .5 + 1210) / 40 - 20 if len(x) else 0; print(f'tick 5 at x {cx:.2f} (spec: knob_x 11.50)'); sys.exit(int(abs(cx - 11.5) > .15))  # exact points give 11.50; 0.4 px of noise is 0.07 mm in each point
