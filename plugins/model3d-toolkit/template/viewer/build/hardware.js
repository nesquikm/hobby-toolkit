// Knob and screws. Frame: z out of the visible face.
import { THREE, dims, mesh, group, merge, plate, circle, latheZ, tangents, print, MAT } from './lib.js';

export function buildKnob(spec) { // z 0 = face of the enclosure; hollow below, so it clears the nut
  const D = dims(spec), R = D.diameter / 2, z0 = D.gap, z1 = D.gap + D.height, rc = R - 1.7, n = D.knurls;
  const rim = Array.from({ length: n * 4 }, (_, i) => { const a = i / (n * 4) * Math.PI * 2, r = R - [0, 0, D.knurl_depth, D.knurl_depth][i % 4]; return [r * Math.cos(a), r * Math.sin(a)]; });
  const ring = merge([plate(rim, [circle(rc, 0, 0, 96)], z0, z1 - 1.3, [0.06, 0.06], 0), plate(circle(R - 0.3, 0, 0, 128), [circle(rc, 0, 0, 96)], z1 - 1.4, z1, [0, 0.45], [0, 0.2])]), top = z1 - 0.35, bore = D.bore / 2, end = z0 + D.bore_depth;
  const cap = tangents(latheZ([[0, end], [bore, end], [bore, z0 + 3], [rc, z0 + 3], [rc, top], [0.5, top], [0, top]], 128));
  const alu = (o) => new THREE.MeshPhysicalMaterial({ color: 0xc9cacc, metalness: 1, roughness: 0.3, name: 'aluminium', ...o });
  const mark = print(1.1, rc - 2.6, (g) => { g.fillStyle = '#d9511f'; g.beginPath(); g.roundRect(-0.5, -(rc - 2.7) / 2, 1, rc - 2.7, 0.5); g.fill(); }, { y: 2.1 + (rc - 2.6) / 2, z: top + 0.02, px: 40 });
  return group(mesh(ring, alu({ roughness: 0.26 })), mesh(cap, alu({ roughness: 0.34, anisotropy: 0.75 })), mark);
}

export function buildScrew(spec) { // z 0 = seat under the head, shank down. Six-lobe socket with real depth
  const D = dims(spec), r = D.thread / 2, R = D.head_diameter / 2, H = D.head_height, s = D.socket / 2, lobe = Array.from({ length: 72 }, (_, i) => { const a = i / 72 * Math.PI * 2, q = s * (0.87 + 0.13 * Math.cos(6 * a)); return [q * Math.cos(a), q * Math.sin(a)]; });
  const head = plate(circle(R, 0, 0, 64), [lobe], 0, H, [0.08, H * 0.55], [0, 0.06], 6), floor = latheZ([[0, 0], [s, 0], [s, H * 0.3], [0, H * 0.3]], 32), thread = [[0, 0.02], [r * 0.75, 0.02]];
  for (let z = -0.6; z > -D.length + 1.6; z -= D.pitch) thread.push([r * 0.75, z], [r, z - D.pitch * 0.42], [r, z - D.pitch * 0.52], [r * 0.75, z - D.pitch * 0.94]); // rings, not a helix: nobody sees the difference
  thread.push([r * 0.7, -D.length + 0.8], [0, -D.length]);
  return mesh(merge([head, floor, latheZ(thread.reverse(), 40)]), MAT.screwBlack);
}
