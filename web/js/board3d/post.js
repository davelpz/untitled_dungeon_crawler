// board3d/post.js: how a frame reaches the screen (issue #58, #135 step 3). In full graphics the scene goes
// through three's node post-processing: a soft glow (bloom) on whatever is brighter than white, which is the
// torch flames, the fireplace and the glowing gems, then a vignette that darkens the edges of the picture. Light
// graphics draw the scene straight to the canvas, as before, because the glow's extra passes are what a slow
// graphics chip cannot spare.
//
// What it owns: the RenderPipeline and its settings (GLOW, VIGNETTE). What it does not own: what is bright (the
// flames in dungeon.js, the materials in materials.js and furniture.js) or the lighting (core.js, lights.js).

import * as THREE from "three";
import { float, mix, pass, screenUV, smoothstep } from "three/tsl";
import { bloom } from "three/addons/tsl/display/BloomNode.js";
import { camera, opt, renderer, scene } from "./core.js";

// The glow: strength (how bright), radius (0 tight to 1 wide) and threshold (how bright a pixel must be to glow,
// before tone mapping: 1 is white, so ordinary lit surfaces stay crisp and only light sources glow).
const GLOW = { strength: 0.5, radius: 0.45, threshold: 1.1 };   // Dave, 14 Dec: halo 10% down; only light sources glow
// The vignette: full brightness out to `inner` (distance from the centre, the picture's half width being 0.5),
// fading to `edge` of it by `outer`.
const VIGNETTE = { inner: 0.32, outer: 0.85, edge: 0.55 };

let pipeline = null;                      // made at the first full-graphics frame
let glowing = false;                      // whether the last frame went through the glow (for b3d.stats and tests)
function makePipeline() {
  const scenePass = pass(scene, camera);
  const color = scenePass.getTextureNode("output");
  const glow = bloom(color, GLOW.strength, GLOW.radius, GLOW.threshold);
  const shade = mix(float(VIGNETTE.edge), float(1), smoothstep(VIGNETTE.outer, VIGNETTE.inner, screenUV.sub(0.5).length()));
  const p = new THREE.RenderPipeline(renderer);
  p.outputNode = color.add(glow).mul(shade);   // tone mapping and sRGB come after, in the pipeline's output step
  return p;
}

// Draw one frame (board3d.js draw).
function present() {
  glowing = opt.gfx !== "light";
  if (!glowing) { renderer.render(scene, camera); return; }
  if (!pipeline) pipeline = makePipeline();
  pipeline.render();
}
const isGlowing = () => glowing;

export { isGlowing, present };
