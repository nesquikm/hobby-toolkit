// Where every part sits. Run: assemble.mjs <this folder>   (writes viewer/data/, which is never edited by hand)
//
// Object frame, millimetres: x = the object's right, y = forward, z = up. Here z 0 = the table under the feet, x 0 and y 0 = the middle.
// A part has its own frame, described in its spec: z = out of its visible side. "facing" says where that side looks:
//   front: as you see it from the front, x to YOUR right (= the object's left), y up.   rear, left, right: the same from that side.
//   top (default): same axes as the object.   bottom: turned over, y still forward.
// rot: [x, y, z] in degrees turns the part in its own frame first. status and source are about the PLACE, sizes have theirs in the spec.
export default ({ meta, add, dims }) => {
  const E = dims('enclosure'), foot = dims('rubber-foot').height, seam = E.depth / 2 - E.front_depth, front = E.depth / 2, rear = -E.depth / 2, design = { status: 'verified', source: 'design of the sample' };

  meta({
    name: 'Pocket fan (sample)', subtitle: 'sample object',
    description: 'A small USB fan, made up for this template: two-part enclosure, wire guard, rotor, control board, knob, label.',
    groups: ['Enclosure', 'Fan', 'Electronics', 'Hardware'],
    expected_size: { size: [62, null, 113.2], source: 'design of the sample; depth not given' }, front_label: { text: 'FRONT', at: [0, front + 14, 4] }, spin_label: 'Run the fan',
    variants: [{ key: 'finish', label: 'Finish', default: 'sand', options: [{ value: 'sand', label: 'Sand' }, { value: 'graphite', label: 'Graphite' }] }],
  });

  add({ id: 'case.front', part: 'enclosure', piece: 'front', label: 'Front half', group: 'Enclosure', at: [0, seam, foot], facing: 'front', explode: [0, 45, 0], ...design });
  add({ id: 'case.rear', part: 'enclosure', piece: 'rear', label: 'Rear half', group: 'Enclosure', at: [0, seam, foot], facing: 'rear', explode: [0, -62, 0], ...design });
  add({ id: 'case.label', part: 'rating-label', label: 'Rating label', group: 'Enclosure', at: [0, rear, foot + 33], facing: 'rear', explode: [0, -84, 0], ...design });
  for (const [k, y] of [['front', 7], ['rear', -7]]) add({ id: `case.foot_${k}`, part: 'rubber-foot', label: `Foot, ${k}`, group: 'Enclosure', at: [0, y, foot], facing: 'bottom', explode: [0, k === 'front' ? 45 : -62, -12], ...design });

  const axis = foot + E.fan_axis_height;
  add({ id: 'fan.guard', part: 'fan-guard', label: 'Wire guard', group: 'Fan', at: [0, front, axis], facing: 'front', explode: [0, 78, 0], ...design });
  add({ id: 'fan.rotor', part: 'fan-rotor', label: 'Rotor', group: 'Fan', at: [0, 1, axis], facing: 'front', explode: [0, 14, 0], spin: { dir: 'CW', from: 'front', rps: 0.8 }, tag: { text: 'Rotor', at: [0, 0, 16] }, ...design });
  add({ id: 'fan.motor', part: 'fan-motor', label: 'Motor', group: 'Fan', at: [0, rear + E.wall, axis], facing: 'front', explode: [0, -18, 0], ...design });
  add({ id: 'fan.wires', part: 'motor-wires', label: 'Motor wires', group: 'Fan', at: [0, 0, foot], explode: [0, 0, 0], notes: 'Hidden when the parts are pulled apart: they cannot follow both ends.', status: 'est.', source: 'free route between two fixed ends' });

  add({ id: 'board.main', part: 'control-board', label: 'Control board', group: 'Electronics', at: [0, rear + E.wall + E.board_gap, foot + 28.5], facing: 'front', explode: [0, 0, 0], ...design });
  add({ id: 'board.knob', part: 'knob', label: 'Speed knob', group: 'Electronics', at: [-E.knob_x, front, foot + E.knob_height], facing: 'front', rot: [0, 0, 60], explode: [0, 78, 0], tag: { text: 'Speed', at: [0, 0, 16] }, notes: 'Shown at a middle setting.', ...design });

  for (const x of [-1, 1]) for (const [k, z] of [['lower', E.screw_low], ['upper', E.screw_high]]) add({
    id: `screw.${k}_${x < 0 ? 'left' : 'right'}`, part: 'case-screw', label: `Case screw, ${k} ${x < 0 ? 'left' : 'right'}`, group: 'Hardware',
    at: [x * E.screw_spacing / 2, rear + E.screw_sink_depth, foot + z], facing: 'rear', rot: [0, 0, 17 * (x + 2) + z], explode: [0, -100, 0], ...design });
};
