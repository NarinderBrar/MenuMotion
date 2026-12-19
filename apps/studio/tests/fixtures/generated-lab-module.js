export default function createLab(api) {
  const scene = new api.THREE.Scene();
  const camera = new api.THREE.PerspectiveCamera(45, 600 / 360, 0.1, 100);
  camera.position.z = 5;
  const light = new api.THREE.AmbientLight(0xffffff, 2);
  scene.add(light);
  const geometry = new api.THREE.BoxGeometry(1, 1, 1);
  const material = new api.THREE.MeshStandardMaterial({ color: 0x3da5ff });
  const mesh = new api.THREE.Mesh(geometry, material);
  scene.add(mesh);
  const renderer = new api.THREE.WebGLRenderer({ antialias: true });
  renderer.setSize(600, 360);
  api.root.appendChild(renderer.domElement);

  const inputs = {};
  let current = {};
  let spinning = true;
  let angle = 0;

  for (const param of api.params) {
    const label = document.createElement("label");
    label.textContent = param.label + " (" + param.unit + ")";
    const input = document.createElement(
      param.widget === "select" ? "select" : "input",
    );
    if (param.widget !== "select") {
      input.type =
        param.widget === "toggle"
          ? "checkbox"
          : param.widget === "number" || param.widget === "stepper"
            ? "number"
            : "range";
      input.min = String(param.min);
      input.max = String(param.max);
      input.step = String(param.step ?? 1);
    } else {
      for (const optionValue of param.options) {
        const option = document.createElement("option");
        option.value = String(optionValue);
        option.textContent = String(optionValue);
        input.appendChild(option);
      }
    }
    input.value = String(param.default);
    current[param.id] = param.default;
    input.addEventListener("input", () => {
      current[param.id] = Number(input.value);
      api.onChange({ ...current });
    });
    label.appendChild(input);
    api.root.appendChild(label);
    inputs[param.id] = input;
  }

  const spin = document.createElement("button");
  spin.type = "button";
  spin.textContent = "Pause spin";
  spin.addEventListener("click", () => {
    spinning = !spinning;
    spin.textContent = spinning ? "Pause spin" : "Resume spin";
    api.onChange({ ...current });
  });
  api.root.appendChild(spin);

  function frame() {
    if (spinning) angle += 0.01;
    mesh.rotation.y = angle;
    renderer.render(scene, camera);
    requestAnimationFrame(frame);
  }
  frame();

  return {
    controls() {
      return [
        { id: "a", kind: "parameter", label: "Amplitude" },
        { id: "k", kind: "parameter", label: "Rate" },
        { id: "t", kind: "parameter", label: "Time" },
        { id: "spin", kind: "view", label: "Pause spin" },
      ];
    },
    update(values) {
      current = { ...values };
      for (const param of api.params) {
        if (inputs[param.id])
          inputs[param.id].value = String(current[param.id]);
      }
      const output = api.evaluate(current).y;
      mesh.scale.set(1, output, 1);
    },
    outputs() {
      return { y: mesh.scale.y };
    },
    dispose() {
      geometry.dispose();
      material.dispose();
      renderer.dispose();
    },
  };
}
