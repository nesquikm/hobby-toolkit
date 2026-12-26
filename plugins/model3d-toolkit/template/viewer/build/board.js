// Control board with speed control, chips and USB-C. Frame: looking at the component side, x right, y up, z toward you;
// origin at the middle of the board, z 0 = its back.
import { THREE, dims, rng, mesh, group, merge, plate, circle, rrect, rbox, cbox, cylZ, latheZ, print, strokeText, canvasTex, MAT } from './lib.js';

const P = (o) => new THREE.MeshPhysicalMaterial(o);
export function buildBoard(spec) {
  const D = dims(spec), w = D.width / 2, h = D.height / 2, t = D.thickness, nx = w - D.notch_width, ny = -h + D.notch_height, pot = [D.pot_x, D.pot_y], lamp = [D.lamp_x, D.lamp_y], post = [-1, 1].flatMap((s) => [D.post_low, D.post_high].map((y) => [s * D.post_spacing / 2, y]));
  const edge = [[-nx, -h], [nx, -h], [nx, ny], [w, ny], [w, h], [-w, h], [-w, ny], [-nx, ny]], holes = post.map(([x, y]) => circle(D.post_hole / 2, x, y, 32));
  const mask = P({ color: 0x1d5a38, roughness: 0.32, clearcoat: 0.5, clearcoatRoughness: 0.25, name: 'solder mask' }), g = group(mesh(plate(edge, holes, 0, t, 0.05), P({ color: 0xa8a070, roughness: 0.7, name: 'board edge (glass fibre)' })));
  g.add(mesh(plate(edge.map(([x, y]) => [x * 0.997, y * 0.997]), holes, t - 0.005, t + 0.03, 0), mask), mesh(plate(edge.map(([x, y]) => [x * 0.997, y * 0.997]), holes, -0.03, 0.005, 0), mask));
  const Z = t + 0.03, tin = [], ceramic = [], black = [], solder = [], gold = [], r = rng(7);
  const chip = (x, y, a, b, hh, sides, pitch, n) => { // moulded package with bent leads on two or four sides
    black.push(cbox(x, y, a, b, Z + 0.1, Z + hh, 0, 0.12)); for (const k of sides) for (let i = 0; i < n; i++) { const q = (i - (n - 1) / 2) * pitch, along = k % 2, s = k < 2 ? 1 : -1, d = (along ? b : a) / 2, lead = pitch * 0.42;
      for (const [o, len, z0, z1] of [[0.2, 0.5, hh * 0.42, hh * 0.42 + 0.12], [0.45, 0.12, 0, hh * 0.42 + 0.12], [0.75, 0.6, 0, 0.12]]) { const u = s * (d + o); tin.push(along ? cbox(x + q, y + u, lead, len, Z + z0, Z + z1) : cbox(x + u, y + q, len, lead, Z + z0, Z + z1)); }
      const u = s * (d + 0.85); solder.push(along ? cbox(x + q, y + u, lead * 1.4, 0.95, Z - 0.01, Z + 0.05, 0, 0.02) : cbox(x + u, y + q, 0.95, lead * 1.4, Z - 0.01, Z + 0.05, 0, 0.02)); } };
  const small = (x, y, rot = 0, cap = true) => { const [a, b, hh] = cap ? [2, 1.25, 0.85] : [1.6, 0.8, 0.45], list = cap ? ceramic : black, turnIt = (q) => { const c = q.clone(); c.rotateZ((rot + (r() - 0.5) * 2) * Math.PI / 180); c.translate(x, y, 0); return c; };
    list.push(turnIt(cbox(0, 0, a - 0.7, b - 0.04, Z + 0.02, Z + hh - 0.02, 0, 0.04))); for (const s of [-1, 1]) { tin.push(turnIt(cbox(s * (a / 2 - 0.2), 0, 0.4, b, Z + 0.02, Z + hh, 0, 0.06))); solder.push(turnIt(cbox(s * (a / 2 + 0.12), 0, 0.75, b * 0.98, Z - 0.01, Z + 0.16, 0, 0.07))); } };
  chip(-7, 1, 7, 7, 1.2, [0, 1, 2, 3], 0.8, 8); chip(-12.5, -11, 3.9, 4.9, 1.45, [0, 2], 1.27, 4); chip(-19.6, 0, 1.6, 2.9, 1.1, [0, 2], 0.95, 3);
  [[-14, 4, 90], [-14, -0.5, 90], [-7, 7.6, 0], [-3, 7.6, 0], [-7, -6, 0], [-11, 11, 0], [-7, 11, 0], [-6.6, -11.8, 90], [2, -15, 0]].forEach((q) => small(...q)); [[-11, 14.5, 0], [-7, 14.5, 0], [-3, 14.5, 0], [-3, 11, 0], [1.6, -11, 90], [4.2, -11, 90], [-16.9, -14, 90], [-16.4, 11, 90]].forEach((q) => small(...q, false));
  black.push(rbox([5.4, 10.4], [-18.6, -13.6], [Z + 0.05, Z + 2.4], 0.5)); tin.push(cbox(4.9, -16.1, 1.4, 2.6, Z, Z + 0.3), cbox(10.9, -16.1, 1.4, 2.6, Z, Z + 0.3)); // power inductor
  // electrolytic capacitor
  const can = [-1.8, -13.6]; g.add(mesh(latheZ([[0, 0.8], [2.5, 0.8], [2.5, 1.2], [2.3, 1.4], [2.5, 1.6], [2.5, 5.2], [2.25, 5.45], [0, 5.45]], 48, 50).translate(can[0], can[1], Z), P({ color: 0xc5c6c8, metalness: 1, roughness: 0.34, name: 'aluminium can' }))); black.push(cbox(...can, 5.2, 5.2, Z, Z + 0.85, 0, 0.3));
  // rotary control: body, bushing, nut, shaft
  const [x, y] = pot, hex = Array.from({ length: 6 }, (_, i) => [x + 5.77 * Math.cos(i * Math.PI / 3), y + 5.77 * Math.sin(i * Math.PI / 3)]);
  black.push(rbox([x - 6, x + 6], [y - 6.2, y + 6.2], [Z, D.pot_height - 1], 0.3)); tin.push(rbox([x - 6.15, x + 6.15], [y - 5, y + 5], [D.pot_height - 1.2, D.pot_height], 0.2));
  for (const s of [-2.5, 0, 2.5]) { tin.push(cbox(x + s, y - 7, 0.9, 1.8, Z, Z + 0.5)); solder.push(latheZ([[0, 0], [1.1, 0], [0.75, 0.35], [0.45, 0.9], [0, 1]], 24, 60).translate(x + s, y - 7.4, Z)); }
  g.add(mesh(merge([cylZ(D.bushing / 2, D.bushing / 2, D.pot_height, D.face + 1.6, x, y, 48), plate(hex, [circle(3.3, x, y, 48)], D.face + 0.03, D.face + 1.4, 0.12)]), MAT.brass), mesh(cylZ(D.shaft / 2, D.shaft / 2, D.face, D.shaft_end, x, y, 48), MAT.tin));
  // light pipe from the lamp to the face
  const lens = P({ color: 0xf3f6f0, roughness: 0.22, emissive: 0x7dffb0, emissiveIntensity: 0.55, name: 'light pipe' }); g.add(mesh(latheZ([[0, Z + 0.7], [1.1, Z + 0.7], [1.1, D.face - 0.1], [0.8, D.face + 0.12], [0, D.face + 0.2]], 32, 50).translate(...lamp, 0), lens)); black.push(cbox(...lamp, 3, 3, Z, Z + 0.68, 0, 0.1));
  // back side: upright USB-C socket and the motor plug
  const u = rrect(D.usb_width, D.usb_height, 9, 0, D.usb_y), depth = -D.usb_length; g.add(mesh(plate(u, [rrect(D.usb_width - 0.6, D.usb_height - 0.6, 9, 0, D.usb_y)], depth, -0.03, [0.12, 0], [0.1, 0]), MAT.steel), mesh(plate(rrect(D.usb_width - 0.6, D.usb_height - 0.6, 9, 0, D.usb_y), [], depth + 5, depth + 5.2), MAT.dark), mesh(rbox([-3.35, 3.35], [D.usb_y - 0.35, D.usb_y + 0.35], [depth + 0.6, depth + 5.1], 0.1), MAT.chip));
  for (let i = 0; i < 12; i++) for (const s of [-1, 1]) gold.push(cbox((i - 5.5) * 0.5, D.usb_y + s * 0.35, 0.26, 0.05, depth + 0.9, depth + 4));
  g.add(mesh(rbox([-3.2, 3.2], [D.plug_y - 6, D.plug_y], [-5.2, -0.03], 0.25), P({ color: 0xe6e2d6, roughness: 0.45, name: 'nylon plug' })));
  // screws that hold the board on its posts
  for (const [a, b] of post) { tin.push(plate(circle(1.9, a, b, 40), [circle(0.8, a, b, 6)], Z + 0.01, Z + 1.3, [0.05, 0.5], [0, 0.05])); tin.push(cylZ(0.85, 0.85, Z + 0.01, Z + 0.4, a, b, 24)); }
  g.add(mesh(merge(tin), MAT.tin), mesh(merge(ceramic), P({ color: 0xa88f6e, roughness: 0.55, name: 'ceramic capacitor' })), mesh(merge(black), MAT.chip), mesh(merge(solder), MAT.solder), mesh(merge(gold), MAT.gold), silk(D, Z), marks(Z));
  return g;
}
const silk = (D, z) => print(D.width - 1, D.height - 1, (g) => { // traces show through the mask as slightly lighter lines, then the white print
  g.strokeStyle = 'rgba(120,190,140,0.28)'; g.lineCap = g.lineJoin = 'round'; const line = (lw, ...p) => { g.lineWidth = lw; g.beginPath(); p.forEach(([x, y], i) => g[i ? 'lineTo' : 'moveTo'](x, -y)); g.stroke(); };
  for (let i = 0; i < 6; i++) line(0.25, [-2.5, 3 - i * 0.8], [0 + i * 0.5, 3 - i * 0.8], [3 + i * 0.5, 6 + i * 0.4], [3 + i * 0.5, 16 - i * 0.3], [-1 - i, 18.6 - i * 0.3]); for (let i = 0; i < 4; i++) line(0.25, [-9 + i * 0.8, -3.5], [-9 + i * 0.8, -6.5 - i * 0.4], [-10 + i, -9], [-10 + i, -15 - i * 0.5]);
  line(1.2, [-15.5, -10], [-18, -8.5], [-18, -4], [-23.5, 0], [-23.5, 8]); line(1.2, [4.9, -16], [2, -18], [-9, -18]); line(0.25, [-11.5, 3], [-16, 6], [-19, 11]);
  g.strokeStyle = g.fillStyle = '#e4e7e0'; const box = (x, y, w, h) => { g.lineWidth = 0.15; g.strokeRect(x - w / 2, -y - h / 2, w, h); }, t = (s, x, y, h, o) => strokeText(g, s, x, -y, h, { weight: 0.15, ...o });
  box(D.pot_x, D.pot_y, 13, 13.2); box(-12.5, -11, 7.4, 5.6); box(D.lamp_x, D.lamp_y, 3.8, 3.8); g.beginPath(); g.arc(-12.2, -5.8, 0.3, 0, 7); g.fill(); g.lineWidth = 0.15; g.beginPath(); g.arc(-1.8, 13.6, 3.2, 0, 7); g.stroke();
  t('AIR 40 CONTROL', 11, 14.6, 1.3); t('rev A', 11, 12.2, 1.1); t('SPEED', D.pot_x, -8.8, 1.1); t('U1', -12.6, 6.4, 0.9); t('U2', -12.5, -7.3, 0.9); t('L1', 12.6, -13.4, 0.9); t('C1', 2.4, -17.4, 0.9); t('D1', D.lamp_x + 3.2, D.lamp_y, 0.9); t('Q1', -19.6, -3, 0.9);
}, { z: z + 0.012, px: 40 });
const marks = (z) => print(6.5, 6.5, (g) => { g.strokeStyle = g.fillStyle = 'rgba(190,192,190,0.75)'; strokeText(g, 'FAN-CTRL', 0, -0.8, 0.9, { weight: 0.12 }); strokeText(g, 'SAMPLE', 0, 1, 0.8, { weight: 0.12 }); g.beginPath(); g.arc(-2.6, 2.6, 0.35, 0, 7); g.fill(); }, { x: -7, y: 1, z: z + 1.212, px: 50 });
