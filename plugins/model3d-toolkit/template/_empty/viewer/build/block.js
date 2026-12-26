// Stand-in block. Frame: z 0 = bottom, origin in the middle.
import { dims, mesh, plate, rrect, grainTex } from './lib.js';
import { mouldedPlastic } from '../photo.js';

export function buildBlock(spec) {
  const D = dims(spec);
  return mesh(plate(rrect(D.width, D.depth, D.corner_radius), [], 0, D.height, D.edge_radius, 0, 8), mouldedPlastic({ color: 0xb9bcc0, bumpMap: grainTex(1.8), bumpScale: 0.3 }));
}
