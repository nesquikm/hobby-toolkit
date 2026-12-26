// Which builder makes which part. A builder returns an Object3D in the part's own frame (mm, z up); assembly.mjs places it.
// Parts with a "mesh" in the assembly come from parts/<mesh>.gltf.json and need no case here.
import { buildFrontShell, buildRearShell, buildLabel, buildFoot } from './build/enclosure.js';
import { buildGuard, buildRotor, buildMotor, buildWires } from './build/fan.js';
import { buildBoard } from './build/board.js';
import { buildKnob, buildScrew } from './build/hardware.js';

export function buildPart(inst, spec, specs, meshes) {
  switch (inst.piece ? inst.part + ':' + inst.piece : inst.part) {
    case 'enclosure:front': return buildFrontShell(spec);
    case 'enclosure:rear': return buildRearShell(spec);
    case 'rating-label': return buildLabel(spec);
    case 'rubber-foot': return buildFoot(spec);
    case 'fan-guard': return buildGuard(spec);
    case 'fan-rotor': return buildRotor(spec);
    case 'fan-motor': return buildMotor(spec);
    case 'motor-wires': return buildWires(spec);
    case 'control-board': return buildBoard(spec);
    case 'knob': return buildKnob(spec);
    case 'case-screw': return buildScrew(spec);
  }
  return null; // app.js reports it
}
