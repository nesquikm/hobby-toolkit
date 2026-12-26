// Fan: wire guard, rotor, motor, wires. Guard, rotor and motor: looking at the front, z toward you, origin on the fan axis.
import { THREE, V3, dims, mesh, group, merge, latheZ, loft, tube, plate, circle, cylZ, MAT } from './lib.js';
import { mouldedPlastic } from '../photo.js';

export function buildGuard(spec) { // welded steel wire; z 0 = face of the enclosure
  const D = dims(spec), w = D.wire / 2, R = D.outer_diameter / 2 - w, z = (r) => D.rim_height - w + D.dome * (1 - (r / R) ** 2), geo = [];
  for (let i = 0; i < D.rings; i++) { const r = R - i * D.ring_pitch; geo.push(new THREE.TorusGeometry(r, w, 16, 160).translate(0, 0, z(r))); }
  for (let i = 0; i < D.spokes; i++) { const a = (i + 0.5) / D.spokes * Math.PI * 2, pts = []; for (let k = 0; k <= 10; k++) { const r = 3 + (R - 3) * k / 10; pts.push([r * Math.cos(a), r * Math.sin(a), z(r) - 1.75 * w]); } geo.push(tube(pts, w, { radial: 14 })); }
  const c = D.centre_disc / 2, zc = z(0) - 0.5; geo.push(latheZ([[0, zc - 0.5], [c - 0.3, zc - 0.5], [c, zc - 0.2], [c, zc + 0.2], [c - 0.35, zc + 0.6], [c * 0.6, zc + 0.85], [0, zc + 0.95]], 64, 50));
  const m = new THREE.MeshPhysicalMaterial({ color: 0xb9b8b5, metalness: 1, roughness: 0.17, name: 'nickel-plated steel' }); m.userData.localEnv = true; // mirrors the parts next to it
  return mesh(merge(geo), m);
}

// everything that turns is in the child Group "rotor" and turns about local z; z 0 = middle of the blades
export function buildRotor(spec) {
  const D = dims(spec), rh = D.hub_diameter / 2, R = D.diameter / 2, mat = mouldedPlastic({ color: 0xd9511f, k: 0.45, roughness: 0.32, specularIntensity: 0.8 });
  const blade = loft(Array.from({ length: 31 }, (_, i) => section(D, rh - 0.6, R, i < 19 ? i * 0.05 : 0.9 + 0.1 * Math.sin((i - 18) / 12 * Math.PI / 2))), 50), geo = [];
  for (let i = 0; i < D.blades; i++) geo.push(blade.clone().rotateZ(i / D.blades * Math.PI * 2));
  const z0 = -D.hub_depth * 0.55, z1 = D.hub_depth * 0.45, arc = Array.from({ length: 9 }, (_, i) => { const a = i / 8 * Math.PI / 2; return [rh - 1.6 + 1.6 * Math.cos(a), z1 - 1.6 + 1.6 * Math.sin(a)]; });
  geo.push(latheZ([[0, z0 + 1], [rh - 1, z0 + 1], [rh - 1, z0], [rh, z0], ...arc, [3.2, z1], [3, z1 - 0.25], [0, z1 - 0.25]], 96, 25));
  const rotor = group(mesh(merge(geo), mat)); rotor.name = 'rotor'; return group(rotor);
}
// closed blade section at radius r, wrapped on the cylinder of that radius. The trailing edge is in front, so clockwise turning blows forward
function section(D, r0, R, t) {
  const r = r0 + (R - r0) * t, k = Math.max(0, (t - 0.9) / 0.1), chord = (D.root_chord + (D.tip_chord - D.root_chord) * t) * (0.72 + 0.28 * Math.sqrt(1 - k * k)), pitch = (D.root_pitch + (D.tip_pitch - D.root_pitch) * t) * Math.PI / 180;
  const th = D.blade_thickness * (1.5 - 0.7 * t), skew = -0.42 * t * t, up = [], lo = [], N = 16;
  for (let i = 0; i <= N; i++) { const u = (1 - Math.cos(i / N * Math.PI)) / 2, s = (u - 0.5) * chord, camber = 0.07 * chord * 4 * u * (1 - u), h = th / 2 * Math.min(1, Math.sqrt(4 * u * (1 - u)) * 1.25);
    for (const [list, n] of [[up, camber + h], [lo, camber - h]]) { const a = skew + (s * Math.cos(pitch) - n * Math.sin(pitch)) / r; list.push([r * Math.cos(a), r * Math.sin(a), s * Math.sin(pitch) + n * Math.cos(pitch)]); } }
  return [...lo, ...up.reverse().slice(1, -1)];
}

export function buildMotor(spec) { // z 0 = mounting face on the rear wall
  const D = dims(spec), r = D.diameter / 2, h = D.height, base = mesh(plate(circle(D.flange_diameter / 2, 0, 0, 96), [], 0, 1.6, [0, 0.3]), MAT.chip);
  const can = mesh(latheZ([[0, 1.6], [r, 1.6], [r, h - 0.9], [r - 0.26, h - 0.26], [r - 0.9, h], [2.6, h], [2.4, h - 0.3], [0, h - 0.3]], 96, 50), new THREE.MeshPhysicalMaterial({ color: 0x9a9a9c, metalness: 1, roughness: 0.32, name: 'motor can' }));
  return group(base, can, mesh(cylZ(1, 1, h - 0.3, h + 0.2, 0, 0, 24), MAT.steel));
}
export function buildWires(spec) { // drawn in the object's frame; userData.cable hides them when the parts travel
  const D = dims(spec), route = spec.route, g = group([['red wire', 0xa81f1a, -1], ['black wire', 0x1f1f21, 1]].map(([name, color, s]) => {
    const m = mesh(tube(route.map(([x, y, z], i) => [x + s * (D.diameter / 2 + 0.05 + (i > 0 && i < route.length - 1 ? 0.2 : 0)), y, z]), D.diameter / 2, { radial: 16 }), new THREE.MeshPhysicalMaterial({ color, roughness: 0.4, name })); m.userData.cable = true; return m; }));
  return g;
}
