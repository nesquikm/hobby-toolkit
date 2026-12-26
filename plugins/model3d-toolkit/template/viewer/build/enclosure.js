// Enclosure in two halves, printed label, rubber feet. Shell frame: looking at the closed face, x right, y up, z toward you;
// origin at the bottom centre of the enclosure, z 0 = the seam between the halves.
import { THREE, dims, when, mesh, group, merge, shell, plate, rrect, circle, latheZ, print, strokeText, grainTex, mmUV } from './lib.js';
import { mouldedPlastic } from '../photo.js';

// matt moulded plastic: a fine grain breaks up the highlight. Two finishes = one geometry with two materials
const plastic = (color, o) => mouldedPlastic({ color, roughness: 0.46, bumpMap: grainTex(1.8), bumpScale: 0.3, ...o });
const FINISH = { sand: { front: 0xe9e4d8, ink: '#3a3a3b' }, graphite: { front: 0x3a3a3b, ink: '#d9d6cf' } };
const outline = (D) => rrect(D.width, D.height, D.corner_radius, 0, D.height / 2, 24);
const tubeZ = (r0, r1, z0, z1, x, y, seg = 40) => { const g = latheZ([[r0, z0], [r1, z0], [r1, z1], [r0, z1], [r0, z0]], seg); g.translate(x, y, 0); return g; };
const corners = (D) => [-1, 1].flatMap((s) => [D.screw_low, D.screw_high].map((y) => [s * D.screw_spacing / 2, y]));

export function buildFrontShell(spec) {
  const D = dims(spec), depth = D.front_depth, R = D.fan_opening / 2, inner = depth - D.wall, y = D.fan_axis_height;
  const skin = shell(outline(D), { depth, wall: D.wall, edge: D.edge_radius, lip: 0.3, holeEdge: 0.6,
    holes: [circle(R, 0, y, 128), circle(D.shaft_hole / 2, D.knob_x, D.knob_height), circle(1.2, D.lamp_x, D.lamp_height, 32)] });
  const duct = latheZ([[R + 1.4, inner + 0.5], [R, inner + 0.5], [R, D.duct_end], [R + 1.4, D.duct_end], [R + 1.4, inner + 0.5]].reverse(), 128); duct.translate(0, y, 0);
  const geo = mmUV(merge([skin, duct, corners(D).map(([a, b]) => tubeZ(1.25, 3.6, 0, inner + 0.3, a, b))]));
  return group(Object.entries(FINISH).map(([finish, c]) => when({ finish }, group(mesh(geo, plastic(c.front)), frontPrint(D, c.ink), scale(D, c.ink)))));
}
// pad print, cut to the printed area
const frontPrint = (D, ink) => print(19.4, 11, (g) => {
  g.strokeStyle = ink; strokeText(g, 'AIR 40', -9.2, -2.4, 4.4, { align: 'left', weight: 0.15 }); strokeText(g, 'POCKET FAN', -9.2, 3.4, 1.7, { align: 'left', weight: 0.13, gap: 2.2 });
}, { x: D.print_x, y: D.print_height, z: D.front_depth + 0.02, px: 40 });
const scale = (D, ink) => print(29, 29, (g) => { // 0 to 10 round the knob, over 270 degrees
  g.strokeStyle = g.fillStyle = ink; g.lineCap = 'round';
  for (let i = 0; i <= 10; i++) { const a = (135 + 27 * i) * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), big = i % 5 === 0; g.lineWidth = big ? 0.42 : 0.26; g.beginPath(); g.moveTo(10.5 * c, 10.5 * s); g.lineTo((big ? 12.2 : 11.6) * c, (big ? 12.2 : 11.6) * s); g.stroke();
    if (big) strokeText(g, String(i), 13.6 * c + (i === 10 ? 0.3 : 0), 13.5 * s, 1.45, { weight: 0.14 }); }
}, { x: D.knob_x, y: D.knob_height, z: D.front_depth + 0.02, px: 40 });

export function buildRearShell(spec) {
  const D = dims(spec), depth = D.depth - D.front_depth, inner = depth - D.wall, y = D.fan_axis_height, vents = [], p = D.vent_pitch;
  for (let k = 0; k < 3; k++) { const q = D.vent_inner + k * p, n = Math.floor(2 * Math.PI * q / (p + 0.5)); for (let i = 0; i < n; i++) { const a = (i + k / 2) / n * Math.PI * 2; vents.push(circle(D.vent_hole / 2, q * Math.cos(a), y + q * Math.sin(a), 28)); } }
  const usb = rrect(D.usb_slot_width, D.usb_slot_height, 9, 0, D.usb_height), sink = corners(D), rs = D.screw_sink / 2, floor = depth - D.screw_sink_depth;
  const geo = mmUV(merge([shell(outline(D), { depth, wall: D.wall, edge: D.edge_radius, lip: 0.3, holeEdge: 0.35, holes: [...vents, usb, ...sink.map(([a, b]) => circle(rs, a, b, 48))] }),
    sink.map(([a, b]) => { const g = latheZ([[1.7, 0], [3.9, 0], [3.9, depth - 1], [rs, depth - 1], [rs, floor], [1.7, floor], [1.7, 0]], 48); g.translate(a, b, 0); return g; }), // screw post with a sunk seat
    [-1, 1].flatMap((s) => [D.post_low, D.post_high].map((b) => tubeZ(0.8, 2.6, inner - D.board_gap, inner + 0.3, s * D.post_spacing / 2, b)))]));
  return mesh(geo, plastic(0x31302f));
}

// printed polyester label, origin at the middle of its back
export function buildLabel(spec) {
  const D = dims(spec), base = mesh(plate(rrect(D.width, D.height, D.corner_radius), [], 0, D.thickness, [0, 0.03]), new THREE.MeshPhysicalMaterial({ color: 0xd9dadb, roughness: 0.38, name: 'label film' }));
  const art = print(D.width - 1, D.height - 1, (g) => {
    const ink = '#1d1e20', L = -D.width / 2 + 2.2, t = (s, x, y, h, o) => strokeText(g, s, x, y, h, { align: 'left', ...o }); g.strokeStyle = g.fillStyle = ink;
    t('AIR 40', L, -7.2, 3, { weight: 0.17 }); t('Pocket fan', L, -3.2, 1.6); g.fillRect(L, -1.4, D.width - 4.4, 0.18);
    t('Input: 5 V = 0.5 A (USB-C)', L, 0.9, 1.35); t('Fan: 42 mm, 7 blades', L, 3.6, 1.35); t('Sample object, not a product', L, 6.3, 1.35);
    g.lineWidth = 0.28; g.beginPath(); g.arc(13.6, -5.4, 3, 0, 7); g.stroke(); // own mark: a seven-blade rotor
    for (let i = 0; i < 7; i++) { g.save(); g.translate(13.6, -5.4); g.rotate(i / 7 * Math.PI * 2); g.beginPath(); g.moveTo(0.7, 0); g.quadraticCurveTo(1.7, 0.2, 2.4, 1); g.quadraticCurveTo(2.5, -0.4, 0.7, -0.5); g.fill(); g.restore(); }
  }, { z: D.thickness + 0.01, px: 48, roughness: 0.3 });
  return group(base, art);
}
export function buildFoot(spec) { // origin at the middle of the glued face, z down to the table
  const D = dims(spec); return mesh(plate(rrect(D.length, D.width, D.width / 2), [], 0, D.height, [0, 0.4]), new THREE.MeshPhysicalMaterial({ color: 0x1b1b1c, roughness: 0.85, name: 'rubber' }));
}
