#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "scipy==1.18.1", "trimesh==5.2.6", "networkx==3.7", "cascadio==0.1.1", "lxml==6.2.1"]
# ///
"""A CAD file or mesh becomes a part of the viewer: STEP, STL, OBJ, PLY, 3MF, GLB -> .gltf.json for viewer/parts/.

  uv run -q --script cad2json.py part.step --out <model>/viewer/parts/bracket.gltf.json [--err 0.01] [--crease 30]
        [--units mm|cm|m|inch] [--up z|y] [--rotate x,y,z] [--origin keep|center|bottom|x,y,z] [--mirror] [--list] [--only text]

The part frame of the viewer is x right, y forward, z up, mm. In this order the file is scaled, stood up (--up y: the file has y up), turned (--rotate, degrees, about x, then y, then z),
mirrored in x (--mirror) and moved so that --origin lies at 0: center = middle of the box, bottom = middle of its underside, x,y,z = this point, for example a screw hole that you measured.
  --units   STEP files carry theirs, so the option is refused there; so does 3MF. STL, OBJ and PLY carry none: mm is assumed. GLB is metres with y up by its standard, and is read that way
  --crease  edges sharper than this many degrees stay sharp, softer ones are shaded round
  --err     how far simplifying may move the surface in mm, 0 = keep every triangle (needs node and the packages of setup.mjs)
  --tol     STEP only: largest distance between mesh and true surface, mm (default 0.02)
  --list    only print the bodies of the file with their sizes;  --only text  take the bodies whose name contains this
**Compare the printed size with a published dimension**, on two sides: a wrong unit, axis or a mirrored file shows there first. The file is only parsed, nothing in it is run.
Exit 1: a body is not closed or was inside out (it is turned round), or the size looks like a wrong unit.

Without uv:  python3 -m venv "$M3D_DATA/venv" && "$M3D_DATA/venv/bin/pip" install numpy==2.5.5 scipy==1.18.1 trimesh==5.2.6 networkx==3.7 cascadio==0.1.1 lxml==6.2.1
             then "$M3D_DATA/venv/bin/python" in place of "uv run -q --script"."""
import argparse, os, pathlib, sys, tempfile
sys.dont_write_bytecode = True; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import numpy as np
from sdf import closed, finish, volume, write_gltf

def smooth(P, T, crease):
    """Welds the mesh and gives each corner the mean normal of the faces that meet there within the crease angle."""
    from scipy.sparse import coo_matrix, csr_matrix
    s = np.linalg.norm(np.ptp(P, 0)) * 1e-6 or 1; _, i, u = np.unique(np.round(P / s).astype(np.int64), axis=0, return_index=True, return_inverse=True); P = P[i]; T = u.reshape(-1)[T]
    T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])]; e1, e2 = P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]; F = np.cross(e1, e2); A = np.linalg.norm(F, axis=1); T, F, A = T[A > 0], F[A > 0], A[A > 0]; F = F / A[:, None]
    c = T.ravel(); face = np.repeat(np.arange(len(T)), 3); k = len(c); C = np.cos(np.radians(crease)); N = np.empty((k, 3))
    q = [P[T[:, j]] for j in range(3)]; ang = np.empty((len(T), 3))                    # weight = angle of the corner: independent of how the faces were cut into triangles
    for j in range(3): a, b = q[(j + 1) % 3] - q[j], q[(j + 2) % 3] - q[j]; ang[:, j] = np.arccos(np.clip((a * b).sum(1) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-30), -1, 1))
    w = ang.ravel(); at = csr_matrix((np.ones(k), (c, np.arange(k))), shape=(len(P), k)); me = csr_matrix((np.ones(k), (np.arange(k), c)), shape=(k, len(P)))
    for lo in range(0, k, 200000):
        pr = (me[lo:lo + 200000] @ at).tocoo(); ok = (F[face[pr.row + lo]] * F[face[pr.col]]).sum(1) >= C; r, d = pr.row[ok], pr.col[ok]; n = min(200000, k - lo)
        for j in range(3): N[lo:lo + n, j] = np.bincount(r, F[face[d], j] * w[d], n)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    _, i, u = np.unique(np.c_[c, np.round(N * 2000).astype(np.int64)], axis=0, return_index=True, return_inverse=True); return P[c[i]], N[i], u.reshape(-1, 3)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument('file'); ap.add_argument('--out'); ap.add_argument('--units', choices=['mm', 'cm', 'm', 'inch']); ap.add_argument('--up', choices=['z', 'y']); ap.add_argument('--rotate', default='0,0,0'); ap.add_argument('--origin', default='keep')
    ap.add_argument('--mirror', action='store_true'); ap.add_argument('--crease', type=float, default=30); ap.add_argument('--err', type=float, default=.01); ap.add_argument('--tol', type=float); ap.add_argument('--list', action='store_true'); ap.add_argument('--only'); a = ap.parse_args()
    if not os.path.isfile(a.file): ap.error('no such file: ' + a.file)
    if not a.list and not (a.out or '').endswith('.gltf.json'): ap.error('--out must end in .gltf.json')
    if a.out and os.path.abspath(a.out) == os.path.abspath(a.file): ap.error('--out is the input file')
    import trimesh
    ext = pathlib.Path(a.file).suffix.lower(); step = ext in ('.step', '.stp'); f = {'mm': 1, 'cm': 10, 'm': 1000, 'inch': 25.4}
    if step and a.units: ap.error('--units does nothing for a STEP file, which carries its own unit. If the printed size is wrong, the file itself is: correct it in the CAD program or export STL')
    if a.tol is not None and not step: ap.error('--tol is for STEP files only')
    try:
        rot = np.array([float(v) for v in a.rotate.split(',')]); assert len(rot) == 3; org = None if a.origin in ('keep', 'center', 'bottom') else np.array([float(v) for v in a.origin.split(',')]); assert org is None or len(org) == 3
    except (ValueError, AssertionError): ap.error('--rotate and --origin take x,y,z (write --origin=-1,2,3 when it starts with a minus)')
    try:
        if step:
            import cascadio
            with tempfile.TemporaryDirectory() as d: g = os.path.join(d, 'a.glb'); cascadio.step_to_glb(a.file, g, .02 if a.tol is None else a.tol, 0.2); sc = trimesh.load(g, force='scene', process=False)
        elif ext in ('.stl', '.obj', '.ply', '.3mf', '.glb', '.gltf', '.off'): sc = trimesh.load(a.file, force='scene', process=False)
        else: ap.error(f'{ext or "this file"} is not supported: export STEP, STL, OBJ, PLY, 3MF or GLB')
    except Exception as e: print(f'{a.file} cannot be read: {type(e).__name__} {e}', file=sys.stderr); sys.exit(2)
    metres = step or ext in ('.glb', '.gltf'); k = f[a.units] if a.units else 1000 if metres else trimesh.units.unit_conversion(sc.units, 'mm') if ext == '.3mf' and sc.units else 1
    up = a.up or ('y' if ext in ('.glb', '.gltf') else 'z'); M = np.eye(3)
    if up == 'y': M = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)
    for ax, deg in enumerate(rot): c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg)); i, j = [(1, 2), (2, 0), (0, 1)][ax]; R = np.eye(3); R[i, i] = R[j, j] = c; R[i, j] = -s; R[j, i] = s; M = R @ M
    if a.mirror: M = np.diag([-1., 1, 1]) @ M
    bodies = []
    for node in sc.graph.nodes_geometry:
        W, gn = sc.graph[node]; g = sc.geometry[gn]
        if not isinstance(g, trimesh.Trimesh) or not len(g.faces): continue
        X = np.asarray(g.vertices, float) @ W[:3, :3].T + W[:3, 3]; T = np.asarray(g.faces, np.int64); T = T[:, ::-1] if np.linalg.det(W[:3, :3]) * np.linalg.det(M) < 0 else T
        col = getattr(getattr(g.visual, 'material', None), 'baseColorFactor', None); bodies.append([str(gn if gn not in ('geometry_0', '', pathlib.Path(a.file).name) else pathlib.Path(a.file).stem), X * k @ M.T, T, None if col is None else np.asarray(col, float)[:3] / (255 if np.max(col) > 1 else 1)])
    if a.only: bodies = [b for b in bodies if a.only.lower() in b[0].lower()]
    if not bodies: print('no bodies' + (f' with "{a.only}" in the name' if a.only else ' with faces in this file'), file=sys.stderr); sys.exit(2)
    allp = np.vstack([b[1] for b in bodies]); lo, hi = allp.min(0), allp.max(0); o = {'keep': np.zeros(3), 'center': (lo + hi) / 2, 'bottom': np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])}.get(a.origin, org); bad, meshes = [], []
    holes = []
    for count, (n, P, T, col) in enumerate(bodies):
        P = P - o; shut = closed(P, T); v = volume(P, T)
        if count < 40 or a.list: print(f'  {n}: {" x ".join(f"{q:.2f}" for q in np.ptp(P, 0))} mm, {len(T)} triangles, {"closed, %.0f mm3" % abs(v) if shut else "not closed"}')
        if shut and v < 0: T = T[:, ::-1]; bad.append(f'{n} was inside out and has been turned round: check whether the file is mirrored')
        if not shut: holes.append(n)
        if not a.list: Q, N, T = smooth(P, T, a.crease); meshes.append({'name': n, 'P': Q, 'N': N, 'T': T, 'color': col})
    if len(bodies) > 40 and not a.list: print(f'  ... {len(bodies)} bodies in all, --list shows them')
    if holes: bad.append(f'{len(holes)} of {len(bodies)} bodies not closed, holes may show through, look from all sides: {", ".join(holes[:8])}{" ..." if len(holes) > 8 else ""}')
    s = hi - lo; print(f'size {" x ".join(f"{q:.3f}" for q in s)} mm; x {lo[0] - o[0]:.3f}..{hi[0] - o[0]:.3f}  y {lo[1] - o[1]:.3f}..{hi[1] - o[1]:.3f}  z {lo[2] - o[2]:.3f}..{hi[2] - o[2]:.3f}. Units: {a.units if a.units else "from the file" if metres or ext == ".3mf" else "mm assumed"}')
    if s.max() < 0.5 or s.max() > 5000: bad.append(f'{s.max():.3f} mm is a strange size: wrong --units?')
    if not a.list:
        write_gltf(a.out, meshes)
        if not finish(a.out, a.err): bad.append('not simplified')
    for b in bad: print('!! ' + b)
    sys.exit(1 if bad else 0)
if __name__ == '__main__': main()
