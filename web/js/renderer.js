// renderer.js: which way the 3D board draws (issue #135 step 6): WebGPU, the browser's newer way to the graphics
// card, or WebGL 2, the one every browser has. Both run the same three.js renderer class, scene and materials.
//
// What it owns: the choice ("auto", "webgpu", "webgl"), kept in this browser (localStorage "bs.renderer"; set on the
// Settings screen, js/board/settings.js), and working out what it means here. What it does not own: making the
// renderer (board3d/core.js, once, when the 3D view loads, which is why a new choice needs a reload). The small
// renderers of the portraits and the title screen stay on WebGL 2: they have nothing to gain.
//
// auto: WebGPU when this computer offers it on a real graphics card, else WebGL 2. Browsers offer WebGPU only to
// https pages and to the computer's own address (127.0.0.1), so another computer at home that opens the board by the
// server's address gets WebGL 2.

const RENDERERS = [["auto", "Auto"], ["webgpu", "WebGPU"], ["webgl", "WebGL 2"]];
const KEY = "bs.renderer";
function rendererChoice() {
  let v = null;
  try { v = localStorage.getItem(KEY); } catch (e) { /* private mode: nothing kept */ }
  return RENDERERS.some(([id]) => id === v) ? v : "auto";
}
function setRendererChoice(v) { try { localStorage.setItem(KEY, v); } catch (e) { /* private mode */ } }

// Whether to draw with WebGL 2 (three.js's forceWebGL). Asking for WebGPU on a computer without it is safe: three.js
// falls back to WebGL 2 itself. Auto also turns down a software adapter, which WebGL 2 on the graphics card beats.
async function wantsWebGL() {
  const choice = rendererChoice();
  if (choice !== "auto") return choice === "webgl";
  try {
    const adapter = navigator.gpu ? await navigator.gpu.requestAdapter() : null;
    return !adapter || !!(adapter.info && adapter.info.isFallbackAdapter);
  } catch (e) { return true; }
}

export { rendererChoice, RENDERERS, setRendererChoice, wantsWebGL };
