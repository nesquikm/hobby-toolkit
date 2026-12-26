#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""What did my edit change? Compares two folders of the same shots, pixel by pixel.

  uv run -q --script pixdiff.py <before> <after> [--out <dir>] [--limit 8]

Prints for each PNG: largest and mean difference (0-255), share of pixels off by more than --limit, and the box that holds them.
--out writes before | after | difference x8 for each picture that changed. Two runs of the same
model are not identical: up to 0.02 % of pixels over 8 and a largest difference of 25 was noise in our own runs. Exit 1 if a picture is missing on one side or has another size.

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 pillow==13.0.0
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('before'); ap.add_argument('after'); ap.add_argument('--out'); ap.add_argument('--limit', type=int, default=8)
a = ap.parse_args()
for d in (a.before, a.after):
    if not os.path.isdir(d): ap.error('no such folder: ' + d)
names = lambda d: {f for f in os.listdir(d) if f.endswith('.png')}
A, B = names(a.before), names(a.after)
if not A & B: ap.error('no PNG with the same name in both folders')
if a.out: os.makedirs(a.out, exist_ok=True)

def one(f):
    x, y = (np.asarray(Image.open(os.path.join(d, f)).convert('RGB')).astype(int) for d in (a.before, a.after))
    if x.shape != y.shape: return f'{f:26s} SIZE DIFFERS {x.shape[1]}x{x.shape[0]} {y.shape[1]}x{y.shape[0]}', True
    d = np.abs(x - y).max(2); hot = d > a.limit; box = ''
    if hot.any():
        r, c = np.where(hot.any(1))[0], np.where(hot.any(0))[0]; box = f'  box x {c[0]}..{c[-1]} y {r[0]}..{r[-1]}'
        if a.out: Image.fromarray(np.hstack([x, y, np.repeat(np.minimum(d * 8, 255)[..., None], 3, 2)]).astype(np.uint8)).save(os.path.join(a.out, f))
    return f'{f:26s} max {d.max():3d}  mean {d.mean():.3f}  >{a.limit}: {hot.mean() * 100:.3f} %{box}', False

with ThreadPoolExecutor() as ex: rows = list(ex.map(one, sorted(A & B)))
for t, _ in rows: print(t)
for f in sorted(A ^ B): print(f'{f:26s} ONLY IN {"before" if f in A else "after"}')
sys.exit(1 if A ^ B or any(bad for _, bad in rows) else 0)
