// board3d/models.js: loading the 3D models listed in models.json (figures, furniture, board pieces, decor) and
// sizing copies of them: piece() for a board piece, baseBox() for where a figure's base is. Every loaded model
// asks for a rebuild (board3d.js build). What is drawn with them is in dungeon.js, furniture.js, dressing.js and
// figures.js. Split out of board3d.js (issue #77).

import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { BASE_MAX_R, BASE_SLICE, BOARD_PIECES, DECOR_MODELS, FIGURE_MODELS, FURNITURE_MODELS, opt, report } from "./core.js";
import { modelReady } from "./portraits.js";
import { build } from "./board3d.js";

// The 3D models, loaded once: each is scaled to its height in FIGURE_MODELS, with its lowest point on the
// floor and its base centered on the square. The base is found from the vertices in the bottom few percent
// of the model, not from the whole bounding box, so a sword or a cloak sticking out does not pull the figure
// off center.
// Clones share the geometry and textures (userData.shared keeps clear() from disposing them).
const models = {};
const furnModels = {};                    // type -> {root, size, center}: furniture models, before fitting
const pieces = {};                        // name -> {root, size, center}: board pieces (BOARD_PIECES)
const decorModels = {};                   // id -> {root, size, center}: room dressing (DECOR_MODELS)
function loadAssetGroup(loader, names, dir, target) {
  for (const t of names) {
    const url = `models/${dir}/${t}.glb`;
    loader.load(url, gltf => {
      const root = gltf.scene;
      root.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(root, true);
      root.traverse(o => { if (o.isMesh) { o.castShadow = opt.gfx !== "light"; o.receiveShadow = true; o.userData.shared = true; } });
      target[t] = { root, size: box.getSize(new THREE.Vector3()), center: box.getCenter(new THREE.Vector3()) };
      build();
    }, undefined, err => { report("Could not load " + url + ": " + (err.message || err)); });
  }
}

function loadModels() {
  const loader = new GLTFLoader();
  for (const [id, { height }] of Object.entries(FIGURE_MODELS)) {
    const url = "models/" + id + ".glb";
    loader.load(url, gltf => {
      const root = gltf.scene;
      root.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(root, true);
      const foot = baseBox(root, box.min.y + (box.max.y - box.min.y) * BASE_SLICE);
      const baseW = Math.max(foot.max.x - foot.min.x, foot.max.z - foot.min.z);
      const k = Math.min(height / (box.max.y - box.min.y), 2 * BASE_MAX_R / baseW);
      const wrap = new THREE.Group();
      root.scale.setScalar(k);
      root.position.set(-(foot.min.x + foot.max.x) / 2 * k, -box.min.y * k, -(foot.min.z + foot.max.z) / 2 * k);
      root.traverse(o => { if (o.isMesh) { o.castShadow = opt.gfx !== "light"; o.receiveShadow = true; o.userData.shared = true; } });
      wrap.add(root);
      wrap.userData.baseR = baseW * k / 2;
      models[id] = wrap;
      build();
      modelReady(id, true);
    }, undefined, err => { modelReady(id, false); report("Could not load " + url + ": " + (err.message || err)); });
  }
  loadAssetGroup(loader, Object.keys(FURNITURE_MODELS), "furniture", furnModels);
  loadAssetGroup(loader, BOARD_PIECES, "board", pieces);
  loadAssetGroup(loader, Object.keys(DECOR_MODELS), "decor", decorModels);
}

// A copy of a board piece sized to sx by sy by sz (x, height, z), centred on the origin with its bottom at y 0.
// keep: keep the model's proportions, as large as fits in that box.
function piece(t, sx, sy, sz, keep = false) {
  const { root, size, center } = pieces[t];
  let kx = sx / size.x, ky = sy / size.y, kz = sz / size.z;
  if (keep) kx = ky = kz = Math.min(kx, ky, kz);
  const m = root.clone();
  m.scale.set(kx, ky, kz);
  m.position.set(-center.x * kx, -(center.y - size.y / 2) * ky, -center.z * kz);
  return m;
}

// The box around every vertex below height yCut: the model's base.
function baseBox(root, yCut) {
  const foot = new THREE.Box3(), v = new THREE.Vector3();
  root.traverse(o => {
    if (!o.isMesh) return;
    const pos = o.geometry.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      v.fromBufferAttribute(pos, i).applyMatrix4(o.matrixWorld);
      if (v.y < yCut) foot.expandByPoint(v);
    }
  });
  return foot;
}

export { decorModels, furnModels, loadModels, models, piece, pieces };
