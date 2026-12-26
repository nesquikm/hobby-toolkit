// Which builder makes which part. A builder returns an Object3D in the part's own frame (mm, z up); assembly.mjs places it.
// Parts with a "mesh" in the assembly come from parts/<mesh>.gltf.json and need no case here.
import { buildBlock } from './build/block.js';

export function buildPart(inst, spec, specs, meshes) {
  switch (inst.piece ? inst.part + ':' + inst.piece : inst.part) {
    case 'block': return buildBlock(spec);
  }
  return null; // app.js reports it
}
