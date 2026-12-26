// Studio renderer: light, floor, backdrop, soft shadows and drawing on demand for one model (three.js r170 only: it patches shader text).
// Copy of the model3d-toolkit template. Lengths are millimetres and scale with the size of the model.
//
// Photo, while something moves: HalfFloat MSAA composer, RenderPass -> GTAO -> OutputPass, one softened sun shadow.
// Photo, at rest: (1) a floor light map is baked, a few directions per animation frame, only when parts changed;
//   (2) the "refined still": P.samples frames averaged in linear light, each with its own sub-pixel offset, lens position, key-light
//   direction, AO noise and its own shadow-casting directions drawn from the studio itself, which replace most of the
//   unshadowed environment diffuse. So softbox and sky light are really blocked by the parts. Then nothing is drawn.
// Fast: plain renderer.render(), same lights and environment, flat background, sun shadow.
//
// Every texture is made in the page (canvas / render targets), because a strict CSP blocks loading. Light and tone values were chosen by eye.
// Mesh flags: userData.noAO, floorBlock (0..1). Material flag: userData.localEnv = mirror the neighbouring parts (polished metal).
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { HorizontalBlurShader } from 'three/addons/shaders/HorizontalBlurShader.js';
import { VerticalBlurShader } from 'three/addons/shaders/VerticalBlurShader.js';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';

export const FOV = 24;                 // default camera, about a 56 mm lens on full frame: a wider one swells whatever is near
const REF = 290;                       // mm; lengths marked "x s" are given for a 290 mm subject and scale with s = size / REF

export const DEFAULTS = {
  // refined still
  samples: 192, skyLights: 4, skyShare: 0.75,   // skyShare: part of the environment diffuse that becomes shadowed light
  lens: 0.0013,                                // lens radius / focus distance; 0.0022 visibly blurred near prints
  pixelFilter: 0.75,                           // tent filter half-width, px
  sunSoft: 0.35,                               // tan(angle) of the key's disc (190 mm at 520 mm height)
  restDelay: 150,                              // ms of rest before baking / refining starts
  aoStill: 0.6,                                // AO strength in the refined still (real shadows do most of the work there)
  // moving frames
  msaa: 4, aoInMotion: true, aoBlend: 1.0, aoSamples: 16,
  aoRadius: null, aoThickness: null,           // mm; null = from the subject size (25 / 20 at 290 mm, about 11.5 / 9 at 80 mm)
  // light
  sun: 2.0, sunDir: [-90, 520, 140], fill: 0.25, env: 1.0, exposure: 1.0,
  wall: 0.26, wallUp: 0.30, floorBounce: 0.45,
  //      w   h   tint            power position (room radius 45; everything inside PMREM's far plane of 100)
  soft: [[26, 30, [1, 1, 1], 7.5, [-22, 30, -10]],       // key, high on one side: straight overhead every flat top seen from above mirrors it and goes pale grey
    [9, 34, [1, 0.97, 0.93], 7, [-36, 8, 16]],           // warm strip, front, -X side
    [12, 26, [0.92, 0.96, 1], 5, [28, 12, -28]],         // cool rim, rear left
    [12, 28, [1, 1, 1], 2.5, [34, 6, 22]],               // fill card, front left
    [26, 24, [1, 1, 1], 4, [-10, 13, 39]],             // large card in front, for upright faces
    [22, 24, [1, 1, 1], 3.2, [8, 13, -39]]],             // the same behind
  local: { near: null, floorBounce: 0.66, wall: 0.5, wallUp: 0.2, flags: [[0.45, 13, 0.03], [0.95, 5, 3.2], [2.45, 3, 0.05], [3.3, 15, 0.03], [3.85, 6, 3.0], [5.2, 9, 0.06]] }, // what polished metal sees beyond the parts (a light table with dark stands). near: mm, null = from the size of the mesh
  sunMap: 4096, skyMap: 2048, sunBlur: 1.1,    // sunBlur: mm (x s below 290 mm), softness of the single-sun shadow in moving frames
  // floor
  floorDirs: 256, floorRes: 2048, floorPerFrame: 24, floorStrength: 0.94, floorBlur: 0.9, // floorBlur: mm (x s below 290 mm)
  keyRun: [-0.16, 0.25], keySpread: 0.34, keyPart: 0.6,  // floor map: this share of the directions in the key cone, the rest a cosine sky
  contact: { height: 70, blur: 4, dark: 1.6, opacity: 0.8, res: 512 }, sunFloor: { light: 0.11, dark: 0.25 }, // preview while parts move
  dome: { light: { pool: '#cbccd1', outer: '#b4b6bb', horizon: '#bfc1c6', top: '#a4a6ac' }, dark: { pool: '#3c3d40', outer: '#1c1d1f', horizon: '#222325', top: '#151617' } },
  flat: { light: 0xeef1f5, dark: 0x15181d }, flatShadow: { light: 0.22, dark: 0.45 },
  grain: 0.006,                                // luminance, on top of 1 LSB of triangular dither
};
export const LITE = { samples: 32, skyLights: 2, skyMap: 1024, sunMap: 2048, floorDirs: 96, floorRes: 1024, floorPerFrame: 8, aoInMotion: false, msaa: 2 }; // touch devices

// ---------------------------------------------------------------- shader hook: scale the environment's DIFFUSE part at run time,
// and let directional lights 1..skyLights (the sampled studio) give diffuse light only (their reflection is in the environment map).
// A plain {x, y} object survives UniformsUtils.clone() by reference, so one write reaches every material.
const AMB = { x: 1, y: 0 };
let hooked = false;
function hookShaders() {
  if (hooked) return; hooked = true;
  const C = THREE.ShaderChunk, rep = (k, a, b) => { if (!C[k].includes(a)) throw new Error('studio: three.js shader hook not found in ' + k); C[k] = C[k].replace(a, b); };
  THREE.ShaderLib.physical.uniforms.studioAmb = { value: AMB };
  C.envmap_physical_pars_fragment = 'uniform vec2 studioAmb;\n' + C.envmap_physical_pars_fragment;
  rep('lights_fragment_maps', 'iblIrradiance += getIBLIrradiance( geometryNormal );', 'iblIrradiance += getIBLIrradiance( geometryNormal ) * studioAmb.x;');
  const k = 'lights_fragment_begin', i = C[k].indexOf('NUM_DIR_LIGHTS > 0'), call = 'RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );';
  if (i < 0 || !C[k].slice(i).includes(call)) throw new Error('studio: three.js shader hook not found in ' + k);
  C[k] = C[k].slice(0, i) + C[k].slice(i).replace(call, `#if defined( STANDARD ) && ( UNROLLED_LOOP_INDEX > 0 ) && ( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS )
		{ float skyNL = saturate( dot( geometryNormal, directLight.direction ) ); reflectedLight.directDiffuse += skyNL * directLight.color * BRDF_Lambert( material.diffuseColor ); }
		#else
		${call}
		#endif`);
  { const q = 'shadowmask_pars_fragment', m = /directionalLight = directionalLightShadows\[ i \];\s*shadow \*= [^;]*directionalShadowMap[^;]*;/; if (!m.test(C[q])) throw new Error('studio: three.js shader hook not found in ' + q);
    C[q] = C[q].replace(m, (x) => `#if UNROLLED_LOOP_INDEX == 0\n${x}\n#endif`); } // the ShadowMaterial floor follows the sun only
}
hookShaders(); // before any material compiles
// stripLights: what thin clear plastic mirrors (use as material.onBeforeCompile). The studio map is too coarse for it: on a nearly flat blade one texel grows to a visible block.
// So the room and ten strip lights are computed per pixel. The strips lie at constant height, because a blade's reflection runs up and
// down as the eye crosses its chord: that draws bright streaks along the blade, as in photos. (azimuth, sine of elevation, half sizes, level)
export const stripLights = (() => { const S = [[0.35, 0.93, 0.5, 0.012, 9], [1.4, 0.86, 0.42, 0.02, 6], [3.5, 0.83, 0.5, 0.010, 10], [5.6, 0.80, 0.4, 0.016, 8], [2.45, 0.66, 0.5, 0.022, 6], [4.55, 0.63, 0.42, 0.012, 9], [0.3, 0.60, 0.4, 0.018, 8], [1.4, 0.41, 0.5, 0.014, 8], [3.75, 0.38, 0.45, 0.024, 6], [5.75, 0.33, 0.4, 0.014, 8]].map((v) => v.map((x, i) => (i === 4 ? 0.6 * x : x).toFixed(3)));
  return (sh) => { const F = 'fragmentShader', a = '#include <envmap_physical_pars_fragment>', b = '#include <lights_fragment_maps>'; if (!sh[F].includes(a) || !sh[F].includes(b)) throw new Error('stripLights: hook not found');
    sh[F] = sh[F].replace(a, `${a}
vec3 stripRadiance(const in vec3 viewDir, const in vec3 normal, const in float rough) {
  vec3 d = inverseTransformDirection(reflect(-viewDir, normal), viewMatrix); float w = 0.001 + rough * 0.1 + fwidth(d.y), y = d.y * (inverseTransformDirection(viewDir, viewMatrix).y < 0.0 ? -1.0 : 1.0), az = atan(d.z, d.x), // seen from below, the strips are below too
     c = 0.15 + 0.12 * max(y, 0.0) + 0.3 * smoothstep(0.02, -0.3, y), q, s = 0.0; // atan jumps by a turn: never take its derivative
${S.map(([p, e, hw, h, l]) => `  q = abs(mod(az - ${p} + PI, PI2) - PI); s += ${l} * (1.0 - smoothstep(${hw}, ${hw} + 0.12, q)) * clamp(${h} / w, 0.0, 1.0) * (1.0 - smoothstep(max(${h} - w, 0.0), ${h} + w, abs(y - ${e})));`).join('\n')}
  float bend = length(fwidth(normal)) / max(length(fwidth(vViewPosition)), 1e-5); // 1 / radius in mm: tight fillets draw worms, not streaks
  return vec3(c + s * max(0.1, 1.0 / (1.0 + 300.0 * bend * bend))) * envMapIntensity; }`).replace(b, THREE.ShaderChunk.lights_fragment_maps.replaceAll('getIBLRadiance( geometryViewDir, geometryNormal,', 'stripRadiance( geometryViewDir, geometryNormal,')); }; })();
// A point light has no size, so on a mirror-smooth surface every light sample of the still drew its own dot (a honeycomb on the
// lens). Smooth surfaces take their highlight from the studio map, which already holds the softboxes; rough ones keep the direct light.
{ const C = THREE.ShaderChunk, k = 'lights_physical_pars_fragment';
  for (const [a, w] of [['reflectedLight.directSpecular += irradiance * BRDF_GGX(', 'material.roughness'], ['clearcoatSpecularDirect += ccIrradiance * BRDF_GGX_Clearcoat(', 'material.clearcoatRoughness']]) {
    if (!C[k].includes(a)) throw new Error('studio: three.js shader hook not found in ' + k); C[k] = C[k].replace(a, a.replace('+= ', `+= smoothstep( 0.12, 0.32, ${w} ) * `)); } }

// ---------------------------------------------------------------- moulded plastic
// k = light let through the wall: 0 for thick parts, 0.5-0.7 for walls about 1 mm thick (est.). Opaque on purpose: real thin
// walls glow, they are not glass. Start black plastic at 0x2a2b2e, not 0x1a1b1d. Extra keys go to MeshPhysicalMaterial.
// clone() loses both callbacks; copy them with keepHooks(src, clone).
export function mouldedPlastic({ color = 0x2a2b2e, k = 0, ...rest } = {}) {
  const m = new THREE.MeshPhysicalMaterial({ color, roughness: 0.42, metalness: 0, specularIntensity: 0.55, name: 'moulded plastic', ...rest });
  const K = Math.max(0, +k || 0); m.userData.k = K;
  if (K > 0) {
    m.onBeforeCompile = (sh) => {
      const a = '#include <lights_fragment_end>'; if (!sh.fragmentShader.includes(a)) throw new Error('mouldedPlastic: hook not found');
      sh.fragmentShader = sh.fragmentShader.replace(a, `${a}
  { vec3 through = pow(max(diffuseColor.rgb, vec3(0.0)), vec3(0.8)) * ${(0.5 * K).toFixed(3)}, back = vec3(0.0);
    #if defined(USE_ENVMAP) && defined(ENVMAP_TYPE_CUBE_UV)
      back += getIBLIrradiance(-geometryNormal) * studioAmb.x;
    #endif
    #if NUM_DIR_LIGHTS > 0
      #pragma unroll_loop_start
      for (int i = 0; i < NUM_DIR_LIGHTS; i ++) { back += directionalLights[ i ].color * saturate(0.2 - 0.8 * dot(geometryNormal, directionalLights[ i ].direction)); }
      #pragma unroll_loop_end
    #endif
    float rim = pow(1.0 - abs(dot(geometryNormal, geometryViewDir)), 2.0);
    reflectedLight.indirectDiffuse = reflectedLight.indirectDiffuse * ${(1 - 0.5 * Math.min(K, 1)).toFixed(3)} + back * through * RECIPROCAL_PI * (1.0 + 0.6 * rim); }`);
    };
    m.customProgramCacheKey = () => 'moulded' + K.toFixed(3);
  }
  return m;
}
export function keepHooks(src, clone) { clone.onBeforeCompile = src.onBeforeCompile; clone.customProgramCacheKey = src.customProgramCacheKey; return clone; }

// ---------------------------------------------------------------- the studio itself (reflections, and the source of the sampled light)
// under = 0..1, share of the light that comes from a copy of the studio below the model (turned about the x axis, as if the model
// had been laid on its back for the picture)
function buildEnvScene(P, under = 0) {
  const env = new THREE.Scene(), pos = new THREE.SphereGeometry(45, 48, 32), col = [], a = pos.attributes.position;
  const room1 = (y) => y > 0 ? P.wall + P.wallUp * y : P.wall + (P.floorBounce - P.wall) * Math.min(1, -y * 3), room = (y) => room1(y) * (1 - under) + room1(-y) * (y < 0 ? 0.55 : 1) * under; // darker behind the camera, or every black part under the model turns grey
  const soft = [...P.soft.map(([w, h, c, k, p]) => [w, h, c, k * (1 - 0.8 * under), p]), ...(under > 0 ? P.soft.map(([w, h, c, k, p]) => [w, h, c, k * under, [p[0], -p[1], -p[2]]]) : [])];
  for (let i = 0; i < a.count; i++) { const v = room(a.getY(i) / 45); col.push(v, v, v * 1.03); }
  pos.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  env.add(new THREE.Mesh(pos, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide })));
  const fall = (x, y) => 0.35 + 0.65 * Math.exp(-1.6 * (x * x + y * y)); // hot centre, 35 % at the rim, like a real softbox
  const cards = soft.map(([w, h, rgb, k, p]) => {
    const g = new THREE.PlaneGeometry(w, h, 12, 12), c = [], q = g.attributes.position;
    for (let i = 0; i < q.count; i++) { const f = k * fall(q.getX(i) / (w / 2), q.getY(i) / (h / 2)); c.push(rgb[0] * f, rgb[1] * f, rgb[2] * f); }
    g.setAttribute('color', new THREE.Float32BufferAttribute(c, 3));
    const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide }));
    m.position.set(...p); m.lookAt(0, 0, 0); m.updateMatrixWorld(); env.add(m);
    return { w, h, rgb, k, inv: m.matrixWorld.clone().invert() };
  });
  // radiance seen from the centre along unit vector d
  const o = new THREE.Vector3(), e = new THREE.Vector3();
  const radiance = (d) => {
    let best = Infinity, r = null;
    for (const s of cards) {
      o.set(0, 0, 0).applyMatrix4(s.inv); e.copy(d).transformDirection(s.inv);
      const t = -o.z / e.z; if (!(t > 0) || t >= best) continue;
      const x = (o.x + e.x * t) / (s.w / 2), y = (o.y + e.y * t) / (s.h / 2); if (Math.abs(x) > 1 || Math.abs(y) > 1) continue;
      best = t; const f = s.k * fall(x, y); r = s.rgb.map(c => c * f);
    }
    if (r) return r; const v = room(d.y); return [v, v, v * 1.03];
  };
  return { env, radiance };
}
// importance table over the sphere: sample(u, v) -> direction and the irradiance colour one directional light must carry
function buildSampler(radiance, under = 0) {
  const NU = 96, NV = 48, cells = [], rows = []; let total = 0; const d = new THREE.Vector3();
  for (let j = 0; j < NV; j++) {
    const y0 = 1 - 2 * j / NV, dy = 2 / NV, row = { cdf: [], sum: 0 };       // equal-area rows (uniform in y)
    for (let i = 0; i < NU; i++) {
      const y = y0 - dy / 2, r = Math.sqrt(1 - y * y), ph = (i + 0.5) / NU * 2 * Math.PI;
      let c = radiance(d.set(r * Math.cos(ph), y, r * Math.sin(ph))); if (y < 0) c = c.map(v => v * (0.8 + 0.2 * under)); // floor bounce: the floor is itself shadowed near the model (est.)
      const w = (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) * dy * 2 * Math.PI / NU; cells.push([c, w]); row.sum += w; row.cdf.push(row.sum);
    }
    total += row.sum; rows.push({ row, cum: total });
  }
  const find = (n, get, x) => { let i = 0; while (i < n - 1 && get(i) < x) i++; return i; };
  return (u, v, out) => {
    const x = u * total, j = find(NV, i => rows[i].cum, x), R = rows[j].row, fy = (x - (rows[j].cum - R.sum)) / R.sum;
    const z = v * R.sum, i = find(NU, q => R.cdf[q], z), lo = i ? R.cdf[i - 1] : 0, fx = (z - lo) / (R.cdf[i] - lo);
    const y = 1 - 2 * (j + fy) / NV, r = Math.sqrt(Math.max(0, 1 - y * y)), ph = (i + fx) / NU * 2 * Math.PI;
    const [c] = cells[j * NU + i], lum = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    out.dir.set(r * Math.cos(ph), y, r * Math.sin(ph)); out.col.setRGB(c[0], c[1], c[2], THREE.LinearSRGBColorSpace).multiplyScalar(total / lum); return out;
  };
}
// R2 low-discrepancy points; every sampled quantity walks the same well-spread set in its own shuffled order
const G1 = 0.7548776662466927, G2 = 0.5698402909980532;
const r2 = (i, out) => { out[0] = (0.5 + G1 * (i + 1)) % 1; out[1] = (0.5 + G2 * (i + 1)) % 1; return out; };
function shuffled(n, seed) { let s = seed * 7919 + 17; const a = Array.from({ length: n }, (_, i) => i); for (let i = n - 1; i > 0; i--) { s = (s * 1103515245 + 12345) % 2147483648; const j = s % (i + 1); [a[i], a[j]] = [a[j], a[i]]; } return a; }
const NOISE = 'float h12(vec2 p){ vec3 p3 = fract(vec3(p.xyx) * .1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }\nfloat grainAt(vec2 p){ return h12(p) + h12(p + 71.7) - 1.0; }\n';
const FSV = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';

// Q: { renderer, scene, camera, getGrid(), skip(o), aoAllowed(), refineAllowed(), focus(cam) }
//   skip(o): this mesh casts nothing (x-ray ghosts, noShadow parts). focus(cam): distance to what should be sharp.
export function installPhoto(Q, opts = {}) {
  const { renderer, scene } = Q;
  const lite = opts.lite ?? matchMedia('(pointer: coarse)').matches;
  const P = { ...DEFAULTS, ...(lite ? LITE : {}), ...opts, lite, fov: FOV };
  renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = P.exposure;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap; renderer.shadowMap.autoUpdate = false; // drawn only when asked

  // ---- environment and lights
  let sampleSky = null, under = 0; const studios = new Map(), junk = (e) => e.traverse(o => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); } }); // under -> { map, sampler }
  function useStudio(u) { // made when first needed, then kept
    if (!studios.has(u)) { const pm = new THREE.PMREMGenerator(renderer), { env, radiance } = buildEnvScene(P, u); studios.set(u, { rt: pm.fromScene(env, 0.02), sampler: buildSampler(radiance, u) }); junk(env); pm.dispose(); }
    const s = studios.get(u); scene.environment = s.rt.texture; sampleSky = s.sampler; under = u;
  }
  function buildEnv() { for (const s of studios.values()) s.rt.dispose(); studios.clear(); useStudio(under); }
  buildEnv(); scene.environmentIntensity = P.env;
  const SUN = new THREE.Vector3(...P.sunDir).normalize(), SUN0 = SUN.clone();
  const caster = (name, res) => { const l = new THREE.DirectionalLight(0xffffff, 0); l.name = name; l.castShadow = true; l.shadow.mapSize.set(res, res); l.shadow.autoUpdate = false; scene.add(l, l.target); return l; };
  const maxTex = renderer.capabilities.maxTextureSize;
  const sun = caster('sun', Math.min(P.sunMap, maxTex)); sun.intensity = P.sun;                              // directional light 0: the shader patch relies on that
  const sky = Array.from({ length: P.skyLights }, (_, i) => caster('sky' + i, Math.min(P.skyMap, maxTex)));  // lights 1..n, dark except in the refined still
  const fill = new THREE.DirectionalLight(0xdde6ff, P.fill); fill.position.set(250, 120, -200); scene.add(fill);

  // light level for a camera below the model, in five steps
  function lightFor(cam) {
    const c = subject.getCenter(_c), d = _p.setFromMatrixPosition(cam.matrixWorld).sub(c); if (cam.isOrthographicCamera) d.setFromMatrixColumn(cam.matrixWorld, 2);
    const el = Math.asin(Math.max(-1, Math.min(1, d.y / (d.length() || 1)))) * 57.3, x = Math.max(0, Math.min(1, (-el - 3) / 22)), u = Math.round(4 * x * x * (3 - 2 * x)) / 4;
    if (u === under) return; useStudio(u); const f = u > 0.5 ? -1 : 1; SUN.set(SUN0.x, f * SUN0.y, f * SUN0.z); sunBasis(); sun.intensity = P.sun * Math.abs(1 - 2 * u); fill.position.y = f * 120; sunMoved = true; localDirty = true;
  }

  // ---- floor: height reference for the app (ground.position.y) and shadow catcher for Fast and for moving parts
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial());
  ground.material.dispose(); ground.material = new THREE.ShadowMaterial({ opacity: 0.2, depthWrite: false });
  ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; ground.raycast = () => {}; ground.name = 'ground'; scene.add(ground);

  // ---- scene boxes. subject = the assembled model (sets every length); extent = what is visible now (sets shadow and floor areas)
  const subject = new THREE.Box3(), extent = new THREE.Box3(), own = new Set([ground]);
  let L = REF, s = 1, fine = 1, subjectSet = false;          // fine: scale of small softening lengths; never above 1, so a big scene keeps crisp contacts
  function setSubject(box) {
    if (!box || box.isEmpty()) return; subject.copy(box); subjectSet = true;
    const z = subject.getSize(new THREE.Vector3()); L = Math.max(z.x, z.z, z.y * 0.8); s = L / REF; fine = Math.min(1, s);
    const ar = P.aoRadius ?? 25 * Math.min(1, Math.pow(s, 0.6)); // crevices do not grow with the scene
    ao.updateGtaoMaterial({ radius: ar, thickness: P.aoThickness ?? ar * 0.8, distanceExponent: 2, scale: 1.5, samples: P.aoSamples, distanceFallOff: 1.0 });
    const c = subject.getCenter(new THREE.Vector3()), R = 1.14 * L; dome.material.uniforms.mid.value.set(c.x, c.z); dome.material.uniforms.R.value.set(Math.max(R * z.x / L, 0.75 * R), Math.max(R * z.z / L, 0.75 * R));
    ground.scale.set(20 * L, 20 * L, 1); ground.updateMatrixWorld();
    invalidate(true);
  }
  // near / far / zoom limits for a scene of this size
  function fitCamera(cam, controls) { cam.near = Math.max(0.2, 1.5 * s); cam.far = 30 * L; cam.updateProjectionMatrix(); if (controls) { controls.minDistance = 0.1 * L; controls.maxDistance = 14 * L; } }
  const _b = new THREE.Box3();
  function measure() {
    scene.updateMatrixWorld(); extent.makeEmpty();
    scene.traverseVisible(o => { if (!o.isMesh || own.has(o) || Q.skip(o)) return; const g = o.geometry; if (!g.boundingBox) g.computeBoundingBox(); extent.union(_b.copy(g.boundingBox).applyMatrix4(o.matrixWorld)); });
    if (extent.isEmpty()) extent.copy(subjectSet ? subject : _b.set(new THREE.Vector3(-150, -20, -150), new THREE.Vector3(150, 80, 150)));
    if (!subjectSet) setSubject(extent.clone());
  }
  // fit a directional light's shadow camera to the visible parts (their floor shadow lies inside the same outline)
  const _m = new THREE.Matrix4(), _x = new THREE.Vector3(), _y = new THREE.Vector3(), _z = new THREE.Vector3(), _p = new THREE.Vector3(), _c = new THREE.Vector3(), O = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0), sx = new THREE.Vector3(), sy = new THREE.Vector3();
  const sunBasis = () => { sx.crossVectors(UP, SUN).normalize(); sy.crossVectors(SUN, sx); }; sunBasis();
  function aim(light, dir, soft) {
    extent.getCenter(_c); _m.lookAt(dir, O, UP).extractBasis(_x, _y, _z);
    let hx = 0, hy = 0, hz = 0, floor = 0;
    for (let i = 0; i < 8; i++) {
      _p.set(i & 1 ? extent.max.x : extent.min.x, i & 2 ? extent.max.y : extent.min.y, i & 4 ? extent.max.z : extent.min.z);
      if (dir.y > 0.2) floor = Math.max(floor, (_p.y - ground.position.y) / dir.y - _p.clone().sub(_c).dot(_z));
      _p.sub(_c); hx = Math.max(hx, Math.abs(_p.dot(_x))); hy = Math.max(hy, Math.abs(_p.dot(_y))); hz = Math.max(hz, Math.abs(_p.dot(_z)));
    }
    const pad = 0.02 * L + soft, S = light.shadow, C = S.camera; hx += pad; hy += pad; hz += pad;
    C.left = -hx; C.right = hx; C.top = hy; C.bottom = -hy; C.near = 1; C.far = 1 + hz + Math.max(hz, floor + pad); C.updateProjectionMatrix();
    light.position.copy(_c).addScaledVector(_z, hz + 1); light.target.position.copy(_c); light.updateMatrixWorld(); light.target.updateMatrixWorld();
    const texel = 2 * Math.max(hx, hy) / S.mapSize.x;
    S.radius = Math.max(1.5, soft / texel); S.normalBias = Math.max(0.05 * Math.min(1, s), 0.9 * texel * S.radius * 0.5 + texel * 0.5); S.bias = -0.6 * texel * S.radius / C.far;
    S.needsUpdate = true; renderer.shadowMap.needsUpdate = true;
  }

  // ---- studio dome: a full-screen pass that follows each pixel's ray to the floor plane, so the light pool, the baked shadow and
  // the horizon belong to the world, for perspective and orthographic cameras alike
  const dome = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({ depthTest: false, depthWrite: false,
    uniforms: { c0: { value: new THREE.Color() }, c1: { value: new THREE.Color() }, hz: { value: new THREE.Color() }, tp: { value: new THREE.Color() }, gy: { value: 0 }, mid: { value: new THREE.Vector2() }, R: { value: new THREE.Vector2(330, 330) },
      map: { value: null }, area: { value: new THREE.Vector4(0, 0, 1, 1) }, k: { value: 0 }, un: { value: 0 }, ty: { value: 0 } },
    vertexShader: `varying vec3 vO, vD;
      void main(){ mat4 inv = inverse(projectionMatrix * viewMatrix); vec4 a = inv * vec4(position.xy, -1.0, 1.0), b = inv * vec4(position.xy, 1.0, 1.0);
      vO = a.xyz / a.w; vD = b.xyz / b.w - vO; gl_Position = vec4(position.xy, 0.0, 1.0); }`,
    fragmentShader: `uniform vec3 c0, c1, hz, tp; uniform float gy, k, un, ty; uniform vec2 mid, R; uniform vec4 area; uniform sampler2D map; varying vec3 vO, vD;
      vec3 untoe(vec3 c){ float m = min(c.r, min(c.g, c.b)); return c + (m < 0.04 ? sqrt(max(m, 0.0) / 6.25) - m : 0.04); } // inverse of the Neutral toe, which would turn dark stops navy
      void main(){ vec3 d = normalize(vD); vec3 c = mix(hz, tp, smoothstep(0.0, 0.75, abs(d.y))); float h = vO.y - gy;
      if (d.y < -1e-5 && h > 0.0) { vec2 q = vO.xz - d.xz * h / d.y, e = (q - mid) / R; float r = length(e);
        c = mix(mix(c0, c1, smoothstep(0.3, 2.6, r)), hz, smoothstep(2.0, 9.0, r));
        vec2 uv = (q - area.xy) / area.zw; vec2 f = smoothstep(vec2(0.0), vec2(0.1), 0.5 - abs(uv)); if (k > 0.0) c *= 1.0 - k * textureLod(map, vec2(uv.x + 0.5, 0.5 - uv.y), 0.0).r * f.x * f.y; }
      if (un > 0.0 && d.y > 1e-5 && ty > vO.y) { float r = length((vO.xz + d.xz * (ty - vO.y) / d.y - mid) / R); c = mix(c, mix(mix(c0, c1, smoothstep(0.5, 3.2, r)), hz, smoothstep(2.0, 9.0, r)), un); } // backdrop behind a model seen from below
      gl_FragColor = vec4(untoe(c), 1.0); }` }));
  dome.name = 'studio-dome'; dome.frustumCulled = false; dome.renderOrder = -1000; dome.raycast = () => {}; own.add(dome);

  // ---- contact shadow preview: used only while parts move (explode), until the floor map is baked
  const cs = new THREE.Group(); cs.name = 'contact-shadow';
  const rtA = new THREE.WebGLRenderTarget(P.contact.res, P.contact.res), rtB = rtA.clone();
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).rotateX(Math.PI / 2), new THREE.MeshBasicMaterial({ map: rtA.texture, opacity: P.contact.opacity, transparent: true, depthWrite: false, toneMapped: false }));
  plane.renderOrder = 1; plane.raycast = () => {}; cs.add(plane); own.add(plane);
  const csCam = new THREE.OrthographicCamera(); csCam.rotation.x = Math.PI / 2; cs.add(csCam);
  const depthMat = new THREE.MeshDepthMaterial(); depthMat.depthTest = depthMat.depthWrite = false;
  depthMat.onBeforeCompile = (sh) => { sh.fragmentShader = sh.fragmentShader.replace('gl_FragColor = vec4( vec3( 1.0 - fragCoordZ ), opacity );', `gl_FragColor = vec4( vec3( 0.0 ), ( 1.0 - fragCoordZ ) * ${P.contact.dark.toFixed(2)} );`); };
  const hb = new THREE.ShaderMaterial(HorizontalBlurShader), vb = new THREE.ShaderMaterial(VerticalBlurShader); hb.depthTest = vb.depthTest = false;
  const fsq = new FullScreenQuad();
  function pass(mat, rt) { fsq.material = mat; renderer.setRenderTarget(rt); fsq.render(renderer); }
  // run fn with only the shadow-casting parts visible, no background, transparent clear; fn(partial) gets the see-through meshes
  function castersOnly(fn) {
    const hid = [], partial = [];
    scene.traverseVisible(o => { if (own.has(o) || o === Q.getGrid?.() || o.isLine || o.isPoints || o.isSprite || (o.isMesh && Q.skip(o))) hid.push(o); else if (o.isMesh && o.userData.floorBlock !== undefined) partial.push(o); });
    const bg = scene.background, a = renderer.getClearAlpha(), rt = renderer.getRenderTarget(), ov = scene.overrideMaterial, mu = scene.matrixWorldAutoUpdate;
    for (const o of hid) o.visible = false; scene.background = null; renderer.setClearAlpha(0); scene.updateMatrixWorld(); scene.matrixWorldAutoUpdate = false;
    try { fn(partial); } finally { for (const o of hid) o.visible = true; for (const o of partial) o.visible = true; scene.background = bg; renderer.setClearAlpha(a); renderer.setRenderTarget(rt); scene.overrideMaterial = ov; scene.matrixWorldAutoUpdate = mu; }
  }
  function renderContact() {
    const c = extent.getCenter(new THREE.Vector3()), z = extent.getSize(new THREE.Vector3()), S = 1.5 * Math.max(z.x, z.z), H = P.contact.height * s;
    cs.position.set(c.x, ground.position.y + 0.1 * Math.min(1, s), c.z); plane.scale.set(S, -1, S);
    Object.assign(csCam, { left: -S / 2, right: S / 2, top: S / 2, bottom: -S / 2, near: 0, far: H }); csCam.updateProjectionMatrix(); cs.updateMatrixWorld(true); csCam.matrixWorldInverse.copy(csCam.matrixWorld).invert();
    castersOnly(() => { scene.overrideMaterial = depthMat; renderer.setRenderTarget(rtA); renderer.clear(); renderer.render(scene, csCam); });
    const rt = renderer.getRenderTarget();
    for (const b of [P.contact.blur * s / S, 0.4 * P.contact.blur * s / S]) { hb.uniforms.tDiffuse.value = rtA.texture; hb.uniforms.h.value = b; pass(hb, rtB); vb.uniforms.tDiffuse.value = rtB.texture; vb.uniforms.v.value = b; pass(vb, rtA); }
    renderer.setRenderTarget(rt);
  }

  // ---- floor light map: for each of N light directions the parts are projected along the ray onto the floor as a mask,
  // and the masks are averaged. Dark at contact, softer with height, independent of the view. Baked into a back buffer, then swapped.
  const F = { i: 0, n: P.floorDirs, dirty: true, valid: false, area: new THREE.Vector4(), preview: true };
  const mask = new THREE.WebGLRenderTarget(P.floorRes, P.floorRes, { format: THREE.RedFormat, depthBuffer: false, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
  let fFront = new THREE.WebGLRenderTarget(P.floorRes, P.floorRes, { type: THREE.HalfFloatType, format: THREE.RedFormat, depthBuffer: false }), fBack = fFront.clone();
  const maskMat = new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide, toneMapped: false, depthTest: false, depthWrite: false });
  const addBlend = { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, depthTest: false, depthWrite: false, transparent: true };
  const maskAdd = new THREE.ShaderMaterial({ ...addBlend, uniforms: { t: { value: mask.texture }, w: { value: 1 / F.n }, lod: { value: 1 } }, vertexShader: FSV, fragmentShader: 'uniform sampler2D t; uniform float w, lod; varying vec2 vUv; void main(){ gl_FragColor = vec4(textureLod(t, vUv, lod).r * w); }' });
  const fCam = new THREE.OrthographicCamera(); fCam.matrixAutoUpdate = false; fCam.matrixWorldAutoUpdate = false;
  const nKey = Math.round(F.n * P.keyPart), orderF = shuffled(F.n, 3), orderT = shuffled(F.n, 5), uv = [0, 0];
  function floorDir(i) {                                          // horizontal run per unit of height
    const j = orderF[i];
    if (j < nKey) { r2(j, uv); const r = P.keySpread * Math.sqrt(uv[0]), a = 2 * Math.PI * uv[1]; return [P.keyRun[0] + r * Math.cos(a), P.keyRun[1] + r * Math.sin(a)]; }
    r2(j - nKey, uv); const q = Math.sqrt(uv[0] * 0.86), t = q / Math.sqrt(1 - q * q), a = 2 * Math.PI * uv[1]; return [t * Math.cos(a), t * Math.sin(a)]; // cosine sky above 22 deg
  }
  function floorStep(n) {                                         // returns true when the map is complete
    if (!F.dirty) return true;
    const y0 = ground.position.y;
    if (F.i === 0) {
      const c = extent.getCenter(new THREE.Vector3()), z = extent.getSize(new THREE.Vector3()), pad = 0.9 * Math.max(0, extent.max.y - y0) + 0.22 * L;
      F.next = new THREE.Vector4(c.x, c.z, z.x + 2 * pad, z.z + 2 * pad); maskAdd.uniforms.lod.value = Math.max(0, Math.log2(Math.max(1, 2 * P.floorBlur * fine * P.floorRes / Math.max(F.next.z, F.next.w))));
    }
    const A = F.next, soft = Math.pow(2, maskAdd.uniforms.lod.value) / P.floorRes, hx = A.z / 2, hz = A.w / 2, H = Math.max(10, (extent.max.y - y0) * 1.1), ac = renderer.autoClear;
    castersOnly((partial) => {
      if (F.i === 0) { renderer.setRenderTarget(fBack); renderer.clear(); }
      scene.overrideMaterial = maskMat;
      for (const end = Math.min(F.n, F.i + n); F.i < end; F.i++) {
        const [kx, kz] = floorDir(F.i), t = (orderT[F.i] + 0.5) / F.n;
        for (const o of partial) o.visible = t < o.userData.floorBlock; // see-through parts block only a share of the directions
        r2(orderT[F.i], uv); const mx = A.x + (uv[0] - 0.5) * 1.5 * soft * A.z, mz = A.y + (uv[1] - 0.5) * 1.5 * soft * A.w; // sub-texel shift: without it contact edges showed the mip's blocks as dashes
        // floor hit of (x, y, z) with h = y - y0 is (x - kx h, z - kz h); u -> +x, v -> -z
        fCam.projectionMatrix.set(1 / hx, -kx / hx, 0, (kx * y0 - mx) / hx, 0, kz / hz, -1 / hz, (mz - kz * y0) / hz, 0, 1 / H, 0, -y0 / H, 0, 0, 0, 1); fCam.projectionMatrixInverse.copy(fCam.projectionMatrix).invert();
        renderer.setRenderTarget(mask); renderer.clear(); renderer.render(scene, fCam);
        renderer.autoClear = false; pass(maskAdd, fBack); renderer.autoClear = ac;
      }
    });
    if (F.i < F.n) return false;
    [fFront, fBack] = [fBack, fFront]; F.area.copy(A); F.dirty = false; F.valid = true; F.preview = false; return true;
  }

  // ---- composer
  const s2 = renderer.getDrawingBufferSize(new THREE.Vector2()).max(new THREE.Vector2(1, 1)), cur = s2.clone();
  const target = new THREE.WebGLRenderTarget(s2.x, s2.y, { type: THREE.HalfFloatType, samples: P.msaa });
  const composer = new EffectComposer(renderer, target), rp = new RenderPass(scene, Q.camera), ao = new GTAOPass(scene, Q.camera, s2.x, s2.y);
  ao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, rings: 2, samples: 16 });
  ao.gtaoMaterial.uniforms.uTurn = { value: new THREE.Vector2() };   // refined still: another noise offset per frame, so the AO grain averages out
  { const m = ao.gtaoMaterial, a = 'textureLod(tNoise, noiseUv, 0.0)'; if (!m.fragmentShader.includes(a)) throw new Error('studio: GTAO noise hook not found');
    m.fragmentShader = m.fragmentShader.replace(a, 'textureLod(tNoise, noiseUv + uTurn, 0.0)').replace('uniform sampler2D tNoise;', 'uniform sampler2D tNoise; uniform vec2 uTurn;'); }
  // out of the AO g-buffer: the floor, helpers, ghosts, and userData.noAO meshes (thin clear blades: their edges write bad normals,
  // which gives black dots along every edge)
  const aoHid = [];
  ao.overrideVisibility = () => { scene.traverseVisible(o => { if (own.has(o) || o === Q.getGrid?.() || o.isLine || o.isPoints || (o.isMesh && (o.userData.noAO || Q.skip(o)))) aoHid.push(o); }); for (const o of aoHid) o.visible = false; ao._bg = scene.background; scene.background = null; };
  ao.restoreVisibility = () => { for (const o of aoHid) o.visible = true; aoHid.length = 0; scene.background = ao._bg; };
  // ...but the AO of what lies BEHIND such a mesh would then be laid over it, so edges would show through even an opaque part of it.
  // After the denoise, wash the AO out where a noAO mesh is in front, by its own vertex alpha (no colour attribute = fully).
  const veil = new THREE.ShaderMaterial({ transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide, uniforms: { tZ: { value: null } },
    vertexShader: 'attribute vec4 color; varying float vA; void main(){ vA = color.a; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: 'uniform sampler2D tZ; varying float vA; void main(){ if (texelFetch(tZ, ivec2(gl_FragCoord.xy), 0).r < gl_FragCoord.z) discard; gl_FragColor = vec4(1.0, 1.0, 1.0, vA); }' });
  { const pass0 = ao.renderPass; ao.renderPass = function (r, mat, target, ...rest) {
    pass0.call(this, r, mat, target, ...rest); if (mat !== this.pdMaterial) return;
    const list = []; scene.traverseVisible(o => { if (o.isMesh && o.userData.noAO && !Q.skip(o)) list.push(o); }); if (!list.length) return;
    const ac = r.autoClear; r.autoClear = false; veil.uniforms.tZ.value = this.normalRenderTarget.depthTexture; r.setRenderTarget(target);
    for (const o of list) { const m = o.material; o.material = veil; try { r.render(o, this.camera); } finally { o.material = m; } }
    r.autoClear = ac;
  }; }
  const out = new OutputPass();
  out.uniforms.grain = { value: P.grain };
  { const m = out.material, a = m.fragmentShader; m.fragmentShader = a.replace('varying vec2 vUv;', 'varying vec2 vUv; uniform float grain;\n' + NOISE).replace(/#endif\s*}\s*$/, '#endif\n if (grain >= 0.0) gl_FragColor.rgb += grainAt(gl_FragCoord.xy) * (1.0 / 255.0 + grain); }');
    if (!m.fragmentShader.includes('grain >= 0.0')) throw new Error('studio: OutputPass grain hook not found'); }
  composer.addPass(rp); composer.addPass(ao); composer.addPass(out);

  // ---- drawing
  const lv = () => dark ? 0.62 : 1; // the lights go down with the backdrop, or the model seems to glow in the dark theme
  let quality = 'photo', dark = false, backdrop = null, shadowDirty = true, sunMoved = true;
  const k = () => dark ? 'dark' : 'light', grainNow = () => backdrop ? -1 : P.grain;
  function look() {                                               // what is in the scene for this quality / theme / state
    const photo = quality === 'photo', full = photo && !backdrop, pre = full && F.preview;
    scene.background = backdrop || (photo ? null : (flat[k()] ??= new THREE.Color(P.flat[k()])));
    const put = (o, on) => { if (on && !o.parent) scene.add(o); else if (!on && o.parent) scene.remove(o); }; put(dome, full); put(cs, pre);
    ground.material.visible = !backdrop && (!photo || pre); ground.material.opacity = photo ? P.sunFloor[k()] : P.flatShadow[k()];
    const u = dome.material.uniforms, d = P.dome[k()]; u.c0.value.set(d.pool); u.c1.value.set(d.outer); u.hz.value.set(d.horizon); u.tp.value.set(d.top);
    u.gy.value = ground.position.y; u.un.value = under; u.ty.value = extent.isEmpty() ? 50 : extent.max.y + 0.2 * L; u.map.value = fFront.texture; u.area.value.copy(F.area); u.k.value = F.valid && !F.preview ? P.floorStrength : 0;
  }
  const flat = {};
  function resizeTargets() { renderer.getDrawingBufferSize(s2); if (!s2.equals(cur)) { cur.copy(s2); composer.setPixelRatio(1); composer.setSize(s2.x, s2.y); } }
  resizeTargets();
  function baseLights() {
    AMB.x = 1; for (const l of sky) l.intensity = 0; scene.environmentIntensity = P.env * lv(); sun.intensity = P.sun * Math.abs(1 - 2 * under) * lv(); fill.intensity = P.fill * lv();
    if (shadowDirty) measure();
    if (shadowDirty || sunMoved) aim(sun, SUN, P.sunBlur * fine); shadowDirty = sunMoved = false;
  }
  function setCam(cam) {
    rp.camera = ao.camera = cam;
    const pc = cam.isPerspectiveCamera ? 1 : 0; for (const m of [ao.gtaoMaterial, ao.depthRenderMaterial]) if (m.defines.PERSPECTIVE_CAMERA !== pc) { m.defines.PERSPECTIVE_CAMERA = pc; m.needsUpdate = true; }
  }
  // one frame straight to the canvas. still = with AO even where moving frames go without
  function renderFrame(cam, still = true) {
    R.i = -1; lightFor(cam); baseLights(); look();
    if (quality !== 'photo') { renderer.setRenderTarget(null); renderer.render(scene, cam); return; }
    if (F.preview && !backdrop && F.contactDirty) { renderContact(); F.contactDirty = false; }
    resizeTargets(); setCam(cam); ao.enabled = still && Q.aoAllowed(); ao.blendIntensity = P.aoBlend; ao.gtaoMaterial.uniforms.uTurn.value.set(0, 0); out.uniforms.grain.value = grainNow();
    composer.render();
  }

  // ---- local reflections. Polished metal mirrors its neighbours and the table, not only the far studio:
  // that is where the black bands in photos come from. For each mesh whose material has userData.localEnv, the parts round it are
  // drawn into a small cube from its middle (its own part left out) and filtered like the studio map. Done at rest, one per call.
  const cubes = {}; // kept: three.js holds one texture per camera when clear plastic is in view, so cameras are reused, one per near plane
  let localDirty = true, localJobs = null; const cubeRT = new THREE.WebGLCubeRenderTarget(256, { type: THREE.HalfFloatType, generateMipmaps: false }), locals = new Map(), hall = {};
  function wire() { // the meshes that want a local map
    const l = new Map(); scene.traverse(o => { if (!o.isMesh || Array.isArray(o.material)) return; const d = o.material.userData; if (d.localEnv) { if (!l.has(o.material)) l.set(o.material, []); l.get(o.material).push(o); } }); return [...l];
  }
  function localStep() { // returns true while there is more to do
    if (localDirty) { localJobs = wire(); localDirty = false; }
    const job = localJobs?.pop(); if (!job) return false; const [mat, meshes] = job, box = new THREE.Box3(), part = Q.partOf?.(meshes[0]) || meshes[0];
    if (!part.visible) return localJobs.length > 0;
    for (const m of meshes) { m.geometry.boundingBox || m.geometry.computeBoundingBox(); box.union(_b.copy(m.geometry.boundingBox).applyMatrix4(m.matrixWorld)); }
    if (!hall[under]) { const e = hall[under] = buildEnvScene({ ...P, ...P.local }, under).env; // dark stands round the table: black bands on polished metal, as in photos (est.)
      for (const [az, w, k] of P.local.flags) { const pg = new THREE.PlaneGeometry(w, 46, 12, 1), pc = []; for (let i = 0; i < pg.attributes.position.count; i++) { const x = Math.abs(pg.attributes.position.getX(i)) / (w / 2), t = Math.max(0, Math.min(1, (1 - x) / 0.55)); pc.push(k, k, k * 1.05, t * t * (3 - 2 * t)); } // soft edges
        pg.setAttribute('color', new THREE.Float32BufferAttribute(pc, 4)); const f = new THREE.Mesh(pg, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, side: THREE.DoubleSide })); f.position.set(30 * Math.cos(az), -4, 30 * Math.sin(az)); f.lookAt(0, -4, 0); e.add(f); } }
    const far = cubes.far ??= new THREE.CubeCamera(1, 100, cubeRT), d = box.getSize(_p), nr = P.local.near ?? Math.max(0.05, Math.round(3 * Math.max(d.x, d.y, d.z)) / 10), near = cubes[nr + '/' + L] ??= new THREE.CubeCamera(nr, 6 * L, cubeRT); box.getCenter(near.position); far.updateMatrixWorld(); near.updateMatrixWorld();
    baseLights(); const vis = part.visible, ac = [renderer.autoClear, renderer.autoClearColor, renderer.autoClearDepth]; renderer.autoClear = renderer.autoClearColor = renderer.autoClearDepth = true;
    try { far.update(renderer, hall[under]); castersOnly((partial) => { part.visible = false; for (const o of partial) o.visible = false; renderer.autoClearColor = false; near.update(renderer, scene); }); }
    finally { part.visible = vis; [renderer.autoClear, renderer.autoClearColor, renderer.autoClearDepth] = ac; }
    const pm = new THREE.PMREMGenerator(renderer), rt = pm.fromCubemap(cubeRT.texture); pm.dispose(); locals.get(mat)?.dispose(); locals.set(mat, rt); mat.envMap = rt.texture; mat.envMapIntensity = P.env * (dark ? 0.45 : 1); renderer.setRenderTarget(null);
    return localJobs.length > 0;
  }

  // ---- refined still
  const R = { i: -1, n: P.samples, src: null, acc: null, first: null, order: null, focus: 1 };
  const accMat = new THREE.ShaderMaterial({ ...addBlend, uniforms: { t: { value: null } }, vertexShader: FSV,
    fragmentShader: 'uniform sampler2D t; varying vec2 vUv; void main(){ gl_FragColor = vec4(pow(max(texture2D(t, vUv).rgb, 0.0), vec3(2.2)), 1.0); }' });
  const showMat = new THREE.ShaderMaterial({ uniforms: { t: { value: null }, t0: { value: null }, f: { value: 1 }, n: { value: 1 }, grain: { value: P.grain } }, vertexShader: FSV, depthTest: false, depthWrite: false, toneMapped: false,
    fragmentShader: 'uniform sampler2D t, t0; uniform float f, n, grain; varying vec2 vUv;\n' + NOISE + `void main(){ vec3 c = mix(texture2D(t0, vUv).rgb, texture2D(t, vUv).rgb / n, f); c = pow(max(c, 0.0), vec3(1.0 / 2.2));
      if (grain >= 0.0) c += grainAt(gl_FragCoord.xy) * (1.0 / 255.0 + grain); gl_FragColor = vec4(c, 1.0); }` });
  function add(rt) { accMat.uniforms.t.value = composer.readBuffer.texture; const ac = renderer.autoClear; renderer.autoClear = false; pass(accMat, rt); renderer.autoClear = ac; } // OutputPass wrote, then swapped
  function clearRT(rt) { const a = renderer.getClearAlpha(); renderer.setClearAlpha(0); renderer.setRenderTarget(rt); renderer.clear(); renderer.setClearAlpha(a); }
  function offscreen() { composer.renderToScreen = false; try { composer.render(); } finally { composer.renderToScreen = true; } }
  const pool = [{}, {}], reuse = (i, c) => { const k = c.type, o = pool[i][k] ??= new c.constructor(); o.copy(c, false); o.matrixAutoUpdate = true; return o; };
  function refineStart(cam, n = P.samples, focus) {
    resizeTargets(); const w = s2.x, h = s2.y;
    if (!R.acc || R.acc.width !== w || R.acc.height !== h) {
      R.acc?.dispose(); R.first?.dispose(); const f32 = renderer.extensions.has('EXT_float_blend') && renderer.extensions.has('EXT_color_buffer_float'); // half float leaves faint contour bands
      R.acc = new THREE.WebGLRenderTarget(w, h, { type: f32 ? THREE.FloatType : THREE.HalfFloatType, depthBuffer: false, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
      R.first = new THREE.WebGLRenderTarget(w, h, { type: THREE.HalfFloatType, depthBuffer: false, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
    }
    if (R.n !== n || !R.order) { R.n = n; R.order = Array.from({ length: 3 + sky.length }, (_, j) => shuffled(n, 11 + j)); }
    cam.updateMatrixWorld(); R.src = reuse(0, cam); R.src.projectionMatrix.copy(cam.projectionMatrix); R.src.projectionMatrixInverse.copy(cam.projectionMatrixInverse); R.src.matrixWorld.copy(cam.matrixWorld);
    R.focus = focus ?? Q.focus?.(cam) ?? cam.position.distanceTo(subject.getCenter(_c)); R.i = 0;
    // the picture on screen now, kept so that the still fades in from it instead of starting from a handful of light samples
    lightFor(R.src); baseLights(); if (localDirty) { scene.updateMatrixWorld(); while (localStep()); } look(); setCam(R.src); ao.enabled = Q.aoAllowed(); ao.blendIntensity = P.aoBlend; ao.gtaoMaterial.uniforms.uTurn.value.set(0, 0); out.uniforms.grain.value = -1; offscreen();
    clearRT(R.first); add(R.first); clearRT(R.acc); renderer.setRenderTarget(null);
  }
  const smp = { dir: new THREE.Vector3(), col: new THREE.Color() }, sd = new THREE.Vector3(), tent = (u) => u < 0.5 ? Math.sqrt(2 * u) - 1 : 1 - Math.sqrt(2 - 2 * u);
  function refineStep(steps = 1, show = true) {                   // returns true while there is more to do
    if (R.i < 0 || R.i >= R.n) return false;
    const src = R.src, w = s2.x, h = s2.y, skyK = sky.length ? P.skyShare : 0;
    look(); ao.enabled = Q.aoAllowed(); out.uniforms.grain.value = -1;
    for (; steps > 0 && R.i < R.n; steps--, R.i++) {
      const at = (d) => r2(R.order[d][R.i], uv), cam = reuse(1, src), e = cam.projectionMatrix.copy(src.projectionMatrix).elements; let lx = 0, ly = 0;
      at(0); const jx = tent(uv[0]) * 2 * P.pixelFilter / w, jy = tent(uv[1]) * 2 * P.pixelFilter / h;
      if (cam.isPerspectiveCamera) {                              // thin lens: shift the eye, shear so the focus plane stays put
        at(1); const lr = P.lens * R.focus * Math.sqrt(uv[0]), a = 2 * Math.PI * uv[1]; lx = lr * Math.cos(a); ly = lr * Math.sin(a);
        e[8] += jx - e[0] * lx / R.focus; e[9] += jy - e[5] * ly / R.focus;
      } else { e[12] += jx; e[13] += jy; }
      cam.projectionMatrixInverse.copy(cam.projectionMatrix).invert(); cam.matrixAutoUpdate = false;
      cam.matrix.copy(src.matrixWorld); cam.matrix.setPosition(_p.setFromMatrixPosition(src.matrixWorld).addScaledVector(_x.setFromMatrixColumn(src.matrixWorld, 0), lx).addScaledVector(_y.setFromMatrixColumn(src.matrixWorld, 1), ly)); cam.updateMatrixWorld(true);
      at(2); const r = P.sunSoft * Math.sqrt(uv[0]), a = 2 * Math.PI * uv[1]; aim(sun, sd.copy(SUN).addScaledVector(sx, r * Math.cos(a)).addScaledVector(sy, r * Math.sin(a)).normalize(), 0.2 * fine);
      sky.forEach((l, j) => { at(3 + j); sampleSky(uv[0], uv[1], smp); l.color.copy(smp.col); l.intensity = 0.95 * P.env * lv() * skyK / sky.length; aim(l, smp.dir, 0.5 * fine); }); // 0.95: the share IBL loses to specular
      AMB.x = 1 - skyK; ao.gtaoMaterial.uniforms.uTurn.value.set((R.i * 2 % 5) / 5, (R.i * 3 % 5) / 5); ao.blendIntensity = skyK ? P.aoStill : P.aoBlend;
      setCam(cam); offscreen(); add(R.acc);
    }
    AMB.x = 1; for (const l of sky) l.intensity = 0; sunMoved = true; setCam(Q.camera);
    if (show && (R.i >= R.n || R.i % 4 < 2)) { const x = R.i / R.n, u = showMat.uniforms; u.t.value = R.acc.texture; u.t0.value = R.first.texture; u.n.value = R.i; u.f.value = Math.min(1, x * x * (3 - 2 * x)); u.grain.value = grainNow(); pass(showMat, null); }
    renderer.setRenderTarget(null); return R.i < R.n;
  }
  // everything at once, for the harness: bake the floor, accumulate, show. focus: mm from the camera
  function renderRefined(cam, { samples = P.samples, focus } = {}) {
    if (quality !== 'photo') { renderFrame(cam); return; }
    baseLights(); if (!backdrop) floorStep(F.n); refineStart(cam, samples, focus); while (refineStep(16)); st.phase = 'rest'; st.dirty = true;
  }

  // ---- render on demand. App: call tick() once per animation frame, invalidate() whenever the picture changed.
  const st = { dirty: true, last: 0, phase: 'rest', beat: 0, cam: new THREE.Matrix4(), proj: new THREE.Matrix4(), frames: 0 };
  // partsChanged: something moved, appeared or changed its shadow -> shadow map and floor map are redone. Any call cancels a running still.
  function invalidate(partsChanged = false) { st.dirty = true; st.last = performance.now(); st.phase = 'rest'; R.i = -1; if (partsChanged) { shadowDirty = localDirty = true; F.dirty = true; F.i = 0; F.contactDirty = true; } }
  // moving: the camera (or anything else) is in motion. exploding: parts travel, so the baked floor is wrong and the preview shadow
  // takes over. spinning: rotors turn; the baked floor stays (soft enough) and is redone at the end. Returns true if labels need a redraw.
  // A quarter of a pixel is the threshold: OrbitControls' damping tail would otherwise keep restarting the still for seconds.
  const moved = (a, b) => { const x = a.elements, y = b.elements; for (let i = 0; i < 16; i++) if (Math.abs(x[i] - y[i]) > (i >= 12 && i < 15 ? 0.04 * s : 4e-5)) return true; return false; };
  function tick(cam, { moving = false, exploding = false, spinning = false } = {}) {
    cam.updateMatrixWorld();
    if (moved(st.cam, cam.matrixWorld) || !st.proj.equals(cam.projectionMatrix)) { st.cam.copy(cam.matrixWorld); st.proj.copy(cam.projectionMatrix); moving = true; }
    if (moving || exploding || spinning) invalidate(exploding || spinning);
    if (exploding) F.preview = true;
    const photo = quality === 'photo';
    if (st.dirty) { renderFrame(cam, !(moving || exploding || spinning) || P.aoInMotion); st.dirty = false; st.frames++; st.phase = photo ? 'rest' : 'done'; return true; }
    if (st.phase === 'done' || performance.now() - st.last < P.restDelay) return false;
    st.frames++;
    if (st.phase === 'rest') {
      if (F.dirty && !backdrop) { if (floorStep(P.floorPerFrame)) renderFrame(cam, true); return false; }
      if (localDirty || localJobs?.length) { localStep(); return false; }
      if (Q.refineAllowed ? Q.refineAllowed() : true) { refineStart(cam); st.phase = 'refine'; } else { if (!P.aoInMotion) renderFrame(cam, true); st.phase = 'done'; }
      return false;
    }
    const now = performance.now(), quick = now - st.beat < 21; st.beat = now; // two frames per animation frame while the machine keeps up
    if (!refineStep(quick ? 2 : 1)) st.phase = 'done';
    return false;
  }
  renderer.domElement.addEventListener('webglcontextrestored', () => { buildEnv(); F.valid = false; F.preview = true; invalidate(true); });

  setSubject(new THREE.Box3(new THREE.Vector3(-145, 0, -145), new THREE.Vector3(145, 80, 145))); subjectSet = false;

  return {
    P, ground, sun, sky, fill, dome, composer, ao,
    setQuality(q) { quality = q === 'fast' ? 'fast' : 'photo'; invalidate(true); }, get quality() { return quality; },
    setTheme(d) { dark = !!d; localDirty = true; invalidate(); },
    setBackdrop(c) { backdrop = c == null ? null : new THREE.Color(c); invalidate(); }, // plain colour, no floor, no grain (cut-outs)
    // for tuning by eye: change settings of the running studio (light, dome, floor strength, lens ...); sizes and sample counts are fixed at start
    relight(o = {}) { Object.assign(P, o); SUN0.set(...P.sunDir).normalize(); SUN.copy(SUN0); sunBasis(); under = 0; for (const k in hall) { junk(hall[k]); delete hall[k]; } buildEnv(); scene.environmentIntensity = P.env; sun.intensity = P.sun; fill.intensity = P.fill; renderer.toneMappingExposure = P.exposure; invalidate(true); },
    setSubject, fitCamera, invalidate, tick, renderFrame, renderRefined, refineStart, refineStep, floorStep,
    markShadowDirty() { invalidate(true); },
    get refined() { return st.phase === 'done' && !st.dirty; },   // true once nothing more will be drawn
    get stats() { return { frames: st.frames, phase: st.phase, step: R.i, floor: F.dirty ? F.i : F.n, size: L, extent: extent.clone(), aoRadius: ao.gtaoMaterial.uniforms.radius.value }; },
  };
}
