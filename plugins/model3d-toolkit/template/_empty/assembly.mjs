// Where every part sits. Run: assemble.mjs <this folder>   (writes viewer/data/, which is never edited by hand)
//
// Object frame, millimetres: x = the object's right, y = forward, z = up. Here z 0 = the table under the feet, x 0 and y 0 = the middle.
// A part has its own frame, described in its spec: z = out of its visible side. "facing" says where that side looks:
//   front: as you see it from the front, x to YOUR right (= the object's left), y up.   rear, left, right: the same from that side.
//   top (default): same axes as the object.   bottom: turned over, y still forward.
// rot: [x, y, z] in degrees turns the part in its own frame first. status and source are about the PLACE, sizes have theirs in the spec.
export default ({ meta, add, dims }) => {
  meta({
    name: 'Pocket fan (sample)', subtitle: 'work in progress', description: '',
    groups: ['Parts'],
  });

  add({ id: 'body.block', part: 'block', label: 'Block (stand-in)', group: 'Parts', at: [0, 0, 0], explode: [0, 0, 0], status: 'est.', source: 'placeholder' });
};
