// board3d/materials.js: the textures drawn on canvases (flagstones, wall blocks, rock, wood), the shared materials
// (M), and the small mesh helpers every builder uses: box, cyl and clear (empty a group, freeing what is not
// shared). Split out of board3d.js (issue #77). The painted floor and wall pictures are in dungeon.js.

import * as THREE from "three";
import { dungeon, MAX_ANISOTROPY } from "./core.js";

// ---------- Procedural textures (canvas) ----------
function rng(seed) {                      // mulberry32: the same stones every time
  let a = seed >>> 0;
  return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}
function canvasTex(w, h, draw, repeat) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  draw(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = MAX_ANISOTROPY;
  if (repeat) { t.wrapS = t.wrapT = THREE.RepeatWrapping; }
  return t;
}
// One floor square: four worn flagstones with mortar, and a darker groove at the square's edge so squares can
// still be counted.
function flagstones(base, seed) {
  return canvasTex(256, 256, (g, w, h) => {
    const r = rng(seed);
    g.fillStyle = "#2a221d"; g.fillRect(0, 0, w, h);
    const cut = 128 + (r() - .5) * 30, cutY = 128 + (r() - .5) * 30;
    const stones = [[6, 6, cut - 4, cutY - 4], [cut + 2, 6, w - 6, cutY + 10], [6, cutY + 2, cut + 12, h - 6], [cut + 16, cutY + 14, w - 6, h - 6]];
    for (const [x0, y0, x1, y1] of stones) {
      const c = new THREE.Color(base).offsetHSL(0, 0, (r() - .5) * .08);
      g.fillStyle = "#" + c.getHexString();
      g.beginPath(); g.roundRect(x0, y0, x1 - x0, y1 - y0, 10); g.fill();
      for (let i = 0; i < 260; i++) {
        g.fillStyle = r() < .5 ? "rgba(0,0,0,.10)" : "rgba(255,255,255,.07)";
        g.fillRect(x0 + r() * (x1 - x0), y0 + r() * (y1 - y0), 2 + r() * 4, 2 + r() * 4);
      }
      if (r() < .5) {                                     // a crack
        g.strokeStyle = "rgba(20,14,10,.55)"; g.lineWidth = 1.5; g.beginPath();
        let px = x0 + (x1 - x0) * r(), py = y0 + 4;
        g.moveTo(px, py);
        for (let i = 0; i < 5; i++) { px += (r() - .5) * 30; py += (y1 - y0) / 5; g.lineTo(px, py); }
        g.stroke();
      }
    }
    g.strokeStyle = "rgba(10,8,6,.85)"; g.lineWidth = 6; g.strokeRect(0, 0, w, h);
  });
}
// Stone blocks for the walls: one unit long, half a unit tall (repeated up the wall).
const brick = canvasTex(256, 128, (g, w, h) => {
  const r = rng(7);
  g.fillStyle = "#3a302a"; g.fillRect(0, 0, w, h);
  const rows = 3, rh = h / rows;
  for (let i = 0; i < rows; i++) {
    let x = i % 2 ? -40 : 0;
    while (x < w) {
      const bw = 70 + r() * 40;
      const c = new THREE.Color("#8a7d70").offsetHSL(0, (r() - .5) * .05, (r() - .5) * .12);
      g.fillStyle = "#" + c.getHexString();
      g.beginPath(); g.roundRect(x + 2, i * rh + 2, bw - 4, rh - 4, 4); g.fill();
      for (let j = 0; j < 90; j++) {
        g.fillStyle = r() < .5 ? "rgba(0,0,0,.12)" : "rgba(255,255,255,.08)";
        g.fillRect(x + r() * bw, i * rh + r() * rh, 2 + r() * 3, 2 + r() * 3);
      }
      x += bw;
    }
  }
}, true);
const roughRock = canvasTex(128, 128, (g, w, h) => {
  const r = rng(3);
  g.fillStyle = "#2c2628"; g.fillRect(0, 0, w, h);
  for (let i = 0; i < 700; i++) {
    g.fillStyle = r() < .5 ? "rgba(0,0,0,.25)" : "rgba(255,255,255,.06)";
    g.fillRect(r() * w, r() * h, 2 + r() * 6, 2 + r() * 6);
  }
}, true);
const woodTex = canvasTex(128, 128, (g, w, h) => {
  const r = rng(11);
  g.fillStyle = "#6b4426"; g.fillRect(0, 0, w, h);
  for (let i = 0; i < 40; i++) {
    g.strokeStyle = r() < .5 ? "rgba(30,15,5,.35)" : "rgba(255,220,170,.10)";
    g.lineWidth = 1 + r() * 2; g.beginPath();
    const y = r() * h; g.moveTo(0, y); g.bezierCurveTo(w / 3, y + (r() - .5) * 8, 2 * w / 3, y + (r() - .5) * 8, w, y + (r() - .5) * 6);
    g.stroke();
  }
  g.strokeStyle = "rgba(20,10,4,.7)"; g.lineWidth = 3;
  for (const x of [w / 3, 2 * w / 3]) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); }
}, true);

// ---------- Materials and shared geometry ----------
const M = {
  room: new THREE.MeshStandardMaterial({ map: flagstones("#b8a98f", 1), roughness: .92 }),
  corridor: new THREE.MeshStandardMaterial({ map: flagstones("#7d766c", 2), roughness: .95 }),
  wall: new THREE.MeshStandardMaterial({ map: brick, roughness: .9 }),
  wallTop: new THREE.MeshStandardMaterial({ color: "#5d524a", roughness: .95 }),
  post: new THREE.MeshStandardMaterial({ map: brick, color: "#cfc5bb", roughness: .9 }),
  rock: new THREE.MeshStandardMaterial({ map: roughRock, roughness: 1 }),
  wood: new THREE.MeshStandardMaterial({ map: woodTex, roughness: .8 }),
  darkWood: new THREE.MeshStandardMaterial({ map: woodTex, color: "#7a6a60", roughness: .8 }),
  iron: new THREE.MeshStandardMaterial({ color: "#3d3d42", roughness: .5, metalness: .7 }),
  gold: new THREE.MeshStandardMaterial({ color: "#c9a14a", roughness: .35, metalness: .8 }),
  stone: new THREE.MeshStandardMaterial({ color: "#8d867e", roughness: .9 }),
  darkStone: new THREE.MeshStandardMaterial({ color: "#5c5650", roughness: .95 }),
  cloth: new THREE.MeshStandardMaterial({ color: "#4a2f63", roughness: 1 }),
  red: new THREE.MeshStandardMaterial({ color: "#7a1f24", roughness: .9 }),
  pit: new THREE.MeshStandardMaterial({ color: "#050403", roughness: 1 }),
  pitWall: new THREE.MeshStandardMaterial({ map: roughRock, color: "#6a5a50", roughness: 1 }),
  fire: new THREE.MeshStandardMaterial({ color: "#ff8a2a", emissive: "#ff6a10", emissiveIntensity: 2.2 }),
  trap: new THREE.MeshBasicMaterial({ color: "#e0602a", transparent: true, opacity: .75, depthWrite: false }),
  ring: new THREE.MeshBasicMaterial({ color: "#e8c25a", transparent: true, opacity: .95, depthWrite: false }),
  base: new THREE.MeshStandardMaterial({ color: "#1d1a18", roughness: .6 }),
};

// A torch's flame glow (issue #58): a soft round spot, white-hot in the middle and orange at the rim, drawn
// additively. Its colour is brighter than white, so in full graphics the bloom (post.js) spreads it into a halo;
// in light graphics it is just the glow. One material for every flame: each flickers by its size (dungeon.js).
function glowTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d"), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  gr.addColorStop(0, "rgba(255,244,214,1)");
  gr.addColorStop(.25, "rgba(255,180,90,.85)");
  gr.addColorStop(.6, "rgba(255,110,30,.25)");
  gr.addColorStop(1, "rgba(255,80,10,0)");
  g.fillStyle = gr;
  g.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
const FLAME = new THREE.SpriteMaterial({ map: glowTexture(), color: new THREE.Color(2.4, 1.6, 1.0), transparent: true,
                                         blending: THREE.AdditiveBlending, depthWrite: false });

const unitBox = new THREE.BoxGeometry(1, 1, 1);
// A box mesh: size (sx, sy, sz), standing on y0, centered on (x, z).
function box(mat, sx, sy, sz, x, y0, z, parent, shadow = true) {
  const m = new THREE.Mesh(unitBox, mat);
  m.scale.set(sx, sy, sz);
  m.position.set(x, y0 + sy / 2, z);
  m.castShadow = shadow; m.receiveShadow = true;
  (parent || dungeon).add(m);
  return m;
}
function cyl(mat, r, h, x, y0, z, parent, seg = 14) {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat);
  m.position.set(x, y0 + h / 2, z);
  m.castShadow = true; m.receiveShadow = true;
  parent.add(m);
  return m;
}

function disposeObject(root) {
  const seenGeo = new Set(), seenMat = new Set(), seenTex = new Set();
  root.traverse(o => {
    if (o.isInstancedMesh && typeof o.dispose === "function") o.dispose();
    if (o.geometry && o.geometry !== unitBox && !o.userData.shared && !seenGeo.has(o.geometry)) {
      seenGeo.add(o.geometry);
      o.geometry.dispose();
    }
    if (o.userData.ownMat && o.material) {
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      for (const mat of mats) {
        if (o.userData.ownTex && mat.map && !seenTex.has(mat.map)) {
          seenTex.add(mat.map);
          mat.map.dispose();
        }
        if (!seenMat.has(mat)) {
          seenMat.add(mat);
          mat.dispose();
        }
      }
    }
    if (o.userData.ownMat && o.customDepthMaterial && !seenMat.has(o.customDepthMaterial)) {
      seenMat.add(o.customDepthMaterial);
      o.customDepthMaterial.dispose();
    }
  });
}

function clear(group) {
  for (const c of [...group.children]) {
    group.remove(c);
    disposeObject(c);
  }
}

export { box, brick, canvasTex, clear, cyl, disposeObject, FLAME, M, rng, unitBox };
