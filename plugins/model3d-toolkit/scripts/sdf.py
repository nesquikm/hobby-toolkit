#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "scipy==1.18.1", "scikit-image==0.26.0"]
# ///
"""Moulded, organic shapes from formulas: a signed distance function (negative inside, mm) becomes a smooth mesh with exact normals, as .gltf.json for viewer/parts/.

  uv run -q --script sdf.py shape.py --out <model>/viewer/parts/grip.gltf.json [--grid 0.25] [--err 0.01]
  uv run -q --script sdf.py --demo --out demo.gltf.json          a rounded shell with a filleted boss and a hole

shape.py is your own file:
    from sdf import *
    BOUNDS = (-21, -16, -1), (21, 16, 13)        # a little larger than the part; part frame: x right, y forward, z up, origin at the anchor
    def shape(x, y, z):                           # numpy arrays in, distance out
        body = rbox(x, y, z - 4, 20, 15, 8, 3)    # half sizes, edge radius
        body = intersect(body, -z)                # cut flat at z = 0
        hollow = rbox(x, y, z - 4, 18.4, 13.4, 6.4, 2)
        d = subtract(body, hollow, 0.3)           # the number is the radius of the new edge
        boss = cylinder(x, y, z - 6, 3, 5)        # radius, half height
        return union(d, boss, 1.0)                # radius of the fillet between them
    # NAME = "grip"                               optional
Steps: marching cubes near the surface, every vertex moved onto the surface, normals from the gradient, then fewer triangles with simplify.mjs (it needs node and the packages
of setup.mjs, M3D_DATA as usual; --err 0 leaves the full mesh). --err = largest move of the surface in mm.
Printed sizes are measured on the finished mesh: compare them with the spec. A wall or detail thinner than about two grid cells gets lost: use a smaller --grid or a mesh of its own.
In a filleted union, faces lying in one plane bulge: use hard_union() there. Hard clamps make saw teeth: use ramp() or smoothstep().
Exit 1: the mesh is not closed, faces inwards, or touches BOUNDS.

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 scipy==1.18.1 scikit-image==0.26.0
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, base64, json, os, pathlib, runpy, shutil, subprocess, sys
import numpy as np

# ---- joining shapes. r = radius of the edge or fillet that is made
def intersect(a, b, r=0.0): return np.where((a > -r) & (b > -r), np.hypot(a + r, b + r) - r, np.maximum(a, b)) if r else np.maximum(a, b)
def union(a, b, r=0.0): return -intersect(-a, -b, r)
def subtract(a, b, r=0.0): return intersect(a, -b, r)
def hard_union(*d): return np.minimum.reduce(d)
def shell(d, wall): return np.maximum(d, -d - wall)                     # only the skin, wall mm thick, inwards
def smoothstep(a, b, t): u = np.clip((t - a) / (b - a), 0, 1); return u * u * (3 - 2 * u)
def ramp(t, w): return np.where(t > w, t - w / 2, np.where(t > 0, t * t / (2 * w), 0))   # max(t - w / 2, 0) with a rounded knee

# ---- shapes, centred on the origin: move one by passing x - x0
def sphere(x, y, z, r): return np.sqrt(x * x + y * y + z * z) - r
def rbox2(u, v, hu, hv, r=0.0): a, b = np.abs(u) - hu + r, np.abs(v) - hv + r; return np.hypot(np.maximum(a, 0), np.maximum(b, 0)) + np.minimum(np.maximum(a, b), 0) - r
def rbox(x, y, z, hx, hy, hz, r=0.0):
    a, b, c = np.abs(x) - hx + r, np.abs(y) - hy + r, np.abs(z) - hz + r
    return np.sqrt(np.maximum(a, 0) ** 2 + np.maximum(b, 0) ** 2 + np.maximum(c, 0) ** 2) + np.minimum(np.maximum(np.maximum(a, b), c), 0) - r
def extrude(d2, z, hz, r=0.0): return intersect(d2, np.abs(z) - hz, r)      # a 2D distance made hz high to each side, edge radius r
def cylinder(x, y, z, rad, hz, r=0.0): return extrude(np.hypot(x, y) - rad, z, hz, r)
def capsule(x, y, z, a, b, r):
    a, b = np.asarray(a, float), np.asarray(b, float); d = b - a; t = np.clip(((x - a[0]) * d[0] + (y - a[1]) * d[1] + (z - a[2]) * d[2]) / max(d @ d, 1e-12), 0, 1)
    return np.sqrt((x - a[0] - t * d[0]) ** 2 + (y - a[1] - t * d[1]) ** 2 + (z - a[2] - t * d[2]) ** 2) - r
def polygon(points, x, y):
    """Exact 2D distance to a closed outline. Slow with many points: wrap a traced outline in Outline()."""
    P = np.asarray(points, float); out = np.full(np.shape(x), np.inf); ins = np.zeros(np.shape(x), bool)
    for (x0, y0), (x1, y1) in zip(P, np.roll(P, -1, 0)):
        ex, ey = x1 - x0, y1 - y0; L2 = ex * ex + ey * ey
        if L2 < 1e-12: continue
        t = np.clip(((x - x0) * ex + (y - y0) * ey) / L2, 0, 1); out = np.minimum(out, (x - x0 - t * ex) ** 2 + (y - y0 - t * ey) ** 2)
        if ey: ins ^= ((y0 <= y) != (y1 <= y)) & (x < x0 + (y - y0) * ex / ey)
    return np.where(ins, -np.sqrt(out), np.sqrt(out))
class Outline:
    """A traced outline (or any 2D function of x, y) sampled once on a fine grid and read back smoothly. blur in mm takes the steps of a trace out."""
    def __init__(s, what, x0, x1, y0, y1, h=0.08, blur=0.0):
        from scipy.ndimage import gaussian_filter, spline_filter
        X, Y = np.meshgrid(np.arange(x0, x1 + h, h), np.arange(y0, y1 + h, h), indexing='ij'); F = what(X, Y) if callable(what) else polygon(what, X, Y)
        s.x0, s.y0, s.h, s.c = x0, y0, h, spline_filter(gaussian_filter(F, blur / h, mode='nearest') if blur else F, 3, mode='nearest')
    def __call__(s, x, y):
        from scipy.ndimage import map_coordinates
        x, y = np.broadcast_arrays(x, y); return map_coordinates(s.c, [(x - s.x0) / s.h, (y - s.y0) / s.h], order=3, prefilter=False, mode='nearest')

# ---- mesh
def _eval(f, P, n=400000): return np.concatenate([np.broadcast_to(f(*P[i:i + n].T), len(P[i:i + n])) for i in range(0, len(P), n)])
def _grad(f, P, e=0.01):
    G = np.empty_like(P)
    for k in range(3): o = np.zeros(3); o[k] = e; G[:, k] = (_eval(f, P + o) - _eval(f, P - o)) / (2 * e)
    return G
def mesh(f, lo, hi, h=0.25, coarse=4):
    """Vertices, normals, triangles of f = 0."""
    from skimage import measure
    lo, hi = np.array(lo, float), np.array(hi, float); n = np.maximum(1, np.ceil((hi - lo) / (h * coarse) - 1e-9).astype(int)) * coarse
    if np.prod(n + 1.0) > 4e8: raise ValueError(f'the grid would have {np.prod(n + 1.0) / 1e6:.0f} million cells: use a larger --grid or split the part')
    ax = [lo[k] + np.arange(n[k] + 1) * h for k in range(3)]; C = np.stack(np.meshgrid(*[a[::coarse] for a in ax], indexing='ij'), -1).reshape(-1, 3); F = _eval(f, C).reshape(n // coarse + 1)
    near = np.abs(F) < h * coarse * 1.8; S = F <= 0; b = np.zeros(n // coarse, bool); neg = np.zeros_like(b); pos = np.zeros_like(b)     # only blocks near the surface are worked out finely
    for i in range(2):
        for j in range(2):
            for k in range(2): c = (slice(i, i + b.shape[0]), slice(j, j + b.shape[1]), slice(k, k + b.shape[2])); b |= near[c]; neg |= S[c]; pos |= ~S[c]
    b |= neg & pos; one = np.ones((coarse,) * 3); V = np.pad(np.kron(np.where(F[:-1, :-1, :-1] <= 0, -1.0, 1.0), one), ((0, 1),) * 3, mode='edge').astype(np.float32); B = np.kron(b, one.astype(bool)); m = np.zeros(V.shape, bool)
    for i in range(2):
        for j in range(2):
            for k in range(2): m[i:i + B.shape[0], j:j + B.shape[1], k:k + B.shape[2]] |= B
    I = np.argwhere(m); V[m] = _eval(f, np.c_[ax[0][I[:, 0]], ax[1][I[:, 1]], ax[2][I[:, 2]]])
    if not (V.min() < 0 < V.max()): raise ValueError('no surface inside BOUNDS')
    P, T, _, _ = measure.marching_cubes(V, 0.0, spacing=(h, h, h), gradient_direction='descent', allow_degenerate=False); P = P.astype(float) + lo
    for _ in range(6): v = _eval(f, P); g = _grad(f, P); P -= np.clip(v / np.maximum((g * g).sum(1), 0.05), -h / 3, h / 3)[:, None] * g      # onto the surface
    N = _grad(f, P); return P, N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9), T.astype(np.int64)
def volume(P, T): c = P.mean(0); a, b, d = (P[T[:, k]] - c for k in range(3)); return float(np.einsum('ij,ij->i', a, np.cross(b, d)).sum() / 6)
def closed(P, T):
    """True if every edge has exactly one neighbour running the other way. Vertices at the same place count as one."""
    s = np.linalg.norm(np.ptp(P, 0)) * 1e-6 or 1; _, u = np.unique(np.round(P / s).astype(np.int64), axis=0, return_inverse=True); W = u.reshape(-1)[T]; W = W[(W[:, 0] != W[:, 1]) & (W[:, 1] != W[:, 2]) & (W[:, 2] != W[:, 0])]
    E = np.vstack([W[:, [0, 1]], W[:, [1, 2]], W[:, [2, 0]]]); n = int(W.max()) + 1; k, i = np.unique(E.min(1) * n + E.max(1), return_inverse=True); return not np.bincount(i.reshape(-1), np.where(E[:, 0] < E[:, 1], 1, -1)).any()

# ---- file
def write_gltf(path, meshes):
    """glTF JSON with the buffer inside, which any page may load. meshes: [{name, P, N, T, color?: (r, g, b) 0..1 linear, extras?}], mm. Positions and normals are 16 bit; the node brings back mm."""
    js = {'asset': {'version': '2.0', 'generator': 'model3d-toolkit'}, 'extensionsUsed': ['KHR_mesh_quantization'], 'extensionsRequired': ['KHR_mesh_quantization'], 'scene': 0, 'scenes': [{'nodes': []}], 'nodes': [], 'meshes': [], 'materials': [], 'accessors': [], 'bufferViews': []}; buf = b''
    def view(b, target, stride=None): nonlocal buf; js['bufferViews'].append({'buffer': 0, 'byteOffset': len(buf), 'byteLength': len(b), **({'byteStride': stride} if stride else {}), 'target': target}); buf += b + b'\0' * (-len(b) % 4); return len(js['bufferViews']) - 1
    def acc(**k): js['accessors'].append(k); return len(js['accessors']) - 1
    for m in meshes:
        P, N, T = m['P'], m['N'], m['T']; lo, hi = P.min(0), P.max(0); c, s = (lo + hi) / 2, float((hi - lo).max() / 2) or 1.0; q = np.zeros((len(P), 4), '<i2'); q[:, :3] = np.round((P - c) / s * 32767); r = np.zeros((len(P), 4), '<i2'); r[:, :3] = np.round(np.clip(N, -1, 1) * 32767)
        big = len(P) > 65535; ix = T.astype('<u4' if big else '<u2').ravel(); i = len(js['nodes']); js['scenes'][0]['nodes'].append(i)
        prim = {'attributes': {'POSITION': acc(bufferView=view(q.tobytes(), 34962, 8), componentType=5122, normalized=True, count=len(P), type='VEC3', min=q[:, :3].min(0).tolist(), max=q[:, :3].max(0).tolist()),
                               'NORMAL': acc(bufferView=view(r.tobytes(), 34962, 8), componentType=5122, normalized=True, count=len(P), type='VEC3')}, 'indices': acc(bufferView=view(ix.tobytes(), 34963), componentType=5125 if big else 5123, count=int(ix.size), type='SCALAR')}
        if m.get('color') is not None: js['materials'].append({'name': m['name'], 'pbrMetallicRoughness': {'baseColorFactor': [*map(float, m['color'][:3]), 1.0], 'metallicFactor': 0.0, 'roughnessFactor': 0.5}}); prim['material'] = len(js['materials']) - 1
        js['nodes'].append({'name': m['name'], 'mesh': i, 'translation': [round(float(v), 6) for v in c], 'scale': [s] * 3}); js['meshes'].append({'name': m['name'], 'extras': {'units': 'mm', **m.get('extras', {})}, 'primitives': [prim]})
    if not js['materials']: del js['materials']
    js['buffers'] = [{'byteLength': len(buf), 'uri': 'data:application/octet-stream;base64,' + base64.b64encode(buf).decode()}]; path = pathlib.Path(path); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(js, separators=(',', ':')))
def finish(path, err):
    """Fewer triangles, by simplify.mjs next to this file."""
    if err > 0:
        if not shutil.which('node'): print('node not found: the full mesh stays', file=sys.stderr); return False
        if subprocess.run(['node', str(pathlib.Path(__file__).resolve().with_name('simplify.mjs')), str(path), '--err', str(err)]).returncode: print(f'simplify.mjs failed: {path} holds the full mesh', file=sys.stderr); return False
    print(f'{path}  {os.path.getsize(path) / 1e3:.0f} kB'); return True

def demo(x, y, z):
    d = subtract(intersect(rbox(x, y, z - 4, 20, 15, 8, 3), -z), rbox(x, y, z - 4, 18.4, 13.4, 6.4, 2), 0.3); d = union(d, cylinder(x, y, z - 6, 3, 5), 1.0)
    return subtract(d, cylinder(x - 12, y, z - 12, 2.5, 3), 0.3)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument('shape', nargs='?'); ap.add_argument('--demo', action='store_true'); ap.add_argument('--out', required=True); ap.add_argument('--grid', type=float, default=.25); ap.add_argument('--err', type=float, default=.01); a = ap.parse_args()
    if bool(a.shape) == a.demo: ap.error('give a shape file, or --demo')
    if not a.out.endswith('.gltf.json'): ap.error('--out must end in .gltf.json')
    if a.grid <= 0 or a.err < 0: ap.error('--grid must be above 0, --err 0 or more')
    f, B, name = demo, ((-21, -16, -1), (21, 16, 13)), 'demo'
    if a.shape:
        if not os.path.exists(a.shape): ap.error('no such file: ' + a.shape)
        sys.modules['sdf'] = sys.modules['__main__']; g = runpy.run_path(a.shape)
        if 'shape' not in g or 'BOUNDS' not in g: ap.error(f'{a.shape} needs BOUNDS and shape(x, y, z)')
        f, B, name = g['shape'], g['BOUNDS'], g.get('NAME') or pathlib.Path(a.shape).stem
    try: P, N, T = mesh(f, *B, a.grid)
    except ValueError as e: ap.error(str(e))
    lo, hi = P.min(0), P.max(0); v = volume(P, T); bad = []; left = np.abs(_eval(f, P))
    print(f'{name}: {len(T)} triangles, x {lo[0]:.3f}..{hi[0]:.3f}  y {lo[1]:.3f}..{hi[1]:.3f}  z {lo[2]:.3f}..{hi[2]:.3f}, size {" x ".join(f"{q:.3f}" for q in hi - lo)} mm, volume {v:.0f} mm3, off the surface: 99.9 % under {np.quantile(left, .999):.4f} mm')
    if ((lo - B[0] < a.grid) | (B[1] - hi < a.grid)).any(): bad.append('the shape touches BOUNDS, so it may be cut off: make them larger')
    if not closed(P, T): bad.append('the mesh is not closed')
    if v < 0: bad.append('the mesh faces inwards: the distance must be negative inside')
    write_gltf(a.out, [{'name': name, 'P': P, 'N': N, 'T': T}])
    if not finish(a.out, a.err): bad.append('not simplified')
    for b in bad: print('!! ' + b)
    sys.exit(1 if bad else 0)
if __name__ == '__main__': main()
