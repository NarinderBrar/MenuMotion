import * as THREE from "./node_modules/three/build/three.module.js";

const params = new URLSearchParams(location.search);
const seed = Number(params.get("seed") ?? 42) >>> 0;
const width = Number(params.get("width") ?? 640);
const height = Number(params.get("height") ?? 360);
let state = seed;
function random() {
  state = (Math.imul(1664525, state) + 1013904223) >>> 0;
  return state / 4294967296;
}

const renderer = new THREE.WebGLRenderer({
  antialias: false,
  preserveDrawingBuffer: true,
});
renderer.setPixelRatio(1);
renderer.setSize(width, height);
renderer.setClearColor(0x101827);
document.body.append(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 100);
camera.position.set(0, 3, 11);
camera.lookAt(0, 0, 0);
scene.add(new THREE.HemisphereLight(0xffffff, 0x334466, 2));
const light = new THREE.DirectionalLight(0xffffff, 3);
light.position.set(3, 5, 4);
scene.add(light);
const grid = new THREE.GridHelper(10, 20, 0x54708e, 0x263b52);
grid.position.y = -1.6;
scene.add(grid);
const geometry = new THREE.SphereGeometry(0.13, 12, 8);
const particles = Array.from({ length: 48 }, () => {
  const mesh = new THREE.Mesh(
    geometry,
    new THREE.MeshStandardMaterial({
      color: new THREE.Color().setHSL(random(), 0.65, 0.6),
      roughness: 0.65,
    }),
  );
  scene.add(mesh);
  return {
    mesh,
    radius: 0.6 + random() * 3.3,
    phase: random() * Math.PI * 2,
    speed: 0.3 + random() * 0.7,
    height: random() * 2 - 1,
  };
});

// Every position is derived from the initial seed and absolute time.
window.__seek = (t) => {
  if (!Number.isFinite(t) || t < 0)
    throw new Error("Time must be finite and nonnegative");
  for (const p of particles) {
    const angle = p.phase + t * p.speed;
    p.mesh.position.set(
      Math.cos(angle) * p.radius,
      p.height + Math.sin(angle * 2) * 0.3,
      Math.sin(angle) * p.radius * 0.55,
    );
  }
  renderer.render(scene, camera);
  renderer.getContext().finish();
};
const gl = renderer.getContext();
const debug = gl.getExtension("WEBGL_debug_renderer_info");
window.__captureInfo = {
  seed,
  width,
  height,
  three: THREE.REVISION,
  renderer: debug
    ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL)
    : gl.getParameter(gl.RENDERER),
  vendor: debug
    ? gl.getParameter(debug.UNMASKED_VENDOR_WEBGL)
    : gl.getParameter(gl.VENDOR),
};
window.__chapters = [
  { id: "initial", time: 0 },
  { id: "orbit", time: 1.5 },
  { id: "later", time: 4 },
];
window.__seek(0);
window.__ready = true;
