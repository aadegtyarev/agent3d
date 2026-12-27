// The panel over the viewer: layers of a property, findings, verified paths.
// It only shows DATA: nothing is computed here but colours.
const element = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const bodies = () => Object.fromEntries(Object.entries(viewer.rendered.nestedGroup.groups)
  .filter(([, group]) => group.front).map(([key, group]) => [key.split("/").pop(), group]));
const named = (id) => bodies()[id.replaceAll("/", "|")];  // "/" is the tree's
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
// three.js takes the colours of vertices as linear light.
const linear = (c) => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;

function colour(layer, value) {
  const low_end = layer.bottom || 0;
  const share = Math.max((value - low_end) / (layer.top - low_end || 1), 0);
  if (share > 1 && layer.over) return rgb(layer.over).map(linear);
  const at = Math.min(share, 1) * (layer.stops.length - 1);
  const low = rgb(layer.stops[Math.floor(at)]), high = rgb(layer.stops[Math.ceil(at)]);
  return low.map((c, i) => linear(c + (high[i] - c) * (at % 1)));
}

const unpack = (Kind, text) =>
  new Kind(Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer);

// A surface of a field replaces the CAD triangles of the front of its body;
// cuts, hiding and the caps stay those of the viewer.
// Every triangle gets its own corners, so sharp edges stay sharp.
function surfaceGeometry(cad, surface, values, layer) {
  const geometry = new cad.constructor(), Attribute = cad.attributes.position.constructor;
  const xyz = unpack(Float32Array, surface.xyz), tri = unpack(Uint32Array, surface.tri);
  const v = unpack(Float32Array, values);
  const corners = new Float32Array(tri.length * 3), colours = new Float32Array(tri.length * 3);
  tri.forEach((vertex, i) => {
    corners.set(xyz.subarray(3 * vertex, 3 * vertex + 3), 3 * i);
    colours.set(colour(layer, v[vertex]), 3 * i);
  });
  geometry.setAttribute("position", new Attribute(corners, 3));
  geometry.setAttribute("color", new Attribute(colours, 3));
  geometry.computeVertexNormals();
  // The highlight shader of the viewer reads an integer number of the face.
  const ids = cad.attributes.componentId;
  if (ids) {
    const zeros = new Attribute(new ids.array.constructor(tri.length), 1);
    zeros.gpuType = ids.gpuType;
    geometry.setAttribute("componentId", zeros);
  }
  return geometry;
}

// The lights of the viewer are bright: without this the colours of a layer
// look paler than on its scale.
const SHADE = 0.6;
const originals = new Map();
function paint(group, layer, entry) {
  const mesh = group.front, material = mesh.material;
  if (!originals.has(group)) {
    originals.set(group, [mesh.geometry, material.color.clone(), material.metalness]);
  }
  const [geometry, own, metalness] = originals.get(group);
  if (mesh.geometry !== geometry) mesh.geometry.dispose();
  mesh.geometry = geometry;
  material.color.copy(own);
  material.vertexColors = false;
  material.metalness = layer ? 0 : metalness;
  if (entry?.surface) {
    mesh.geometry = surfaceGeometry(geometry, DATA.surfaces[entry.surface], entry.v, layer);
    material.color.setScalar(SHADE);
    material.vertexColors = true;
  } else if (entry) {
    material.color.setRGB(...colour(layer, entry.v).map((c) => c * SHADE));
  } else if (layer) {
    material.color.set("#b8b8b8").multiplyScalar(SHADE);
  }
  material.needsUpdate = true;
}

function scale(layer) {
  if (!layer) return [];
  const bar = element("div", { className: "bar" });
  bar.style.background = `linear-gradient(to right, ${layer.stops})`;
  const low = layer.bottom || 0;
  const ticks = [0, 0.5, 1].map((share) =>
    element("span", {}, `${+(low + share * (layer.top - low)).toPrecision(3)}`));
  const swatch = (hex, text) => element("span", { className: "swatch" },
    element("i", { style: `background:${hex}` }), text);
  return [element("div", {}, layer.unit), bar, element("div", { className: "ticks" }, ...ticks),
    element("div", {}, ...(layer.over ? [swatch(layer.over, "above the limit")] : []),
      swatch("#b8b8b8", layer.none || "no field")), element("small", {}, layer.note || "")];
}

// Marks: numbered dots that follow the model, their texts in the panel.
let marks = [];
function goTo(at) {
  viewer.setCameraTarget(at);
  viewer.setCameraZoom(Math.max(viewer.getCameraZoom(), 2));
  viewer.update(true);
}

// Under a layer: the findings of its case and those of no case; its own peak
// gives way to a finding at the same place, which has the reason.
function listed(layer) {
  const findings = DATA.findings
    .filter((found) => !layer || !found.case || found.case === layer.case)
    .map((found) => ({ ...found, colour: "#d62020" }));
  const peaks = (layer?.marks || [])
    .filter((peak) => !findings.some((found) => `${found.at}` === `${peak.at}`))
    .map((peak) => ({ ...peak, colour: "#000000" }));
  return [...peaks, ...findings];
}

function row(mark) {
  const item = element("li", { title: mark.text }, element("span", { textContent: mark.text }));
  item.style.color = mark.colour;
  item.onclick = () => {
    item.classList.toggle("whole");  // a long finding is cut to three lines
    if (mark.at) goTo(mark.at);
  };
  return item;
}

// One dot for one place, with the number of its first row.
function dot(mark, number) {
  if (!mark.at || marks.some((one) => `${one.at}` === `${mark.at}`)) return;
  const node = element("div", { className: "mark", textContent: number, title: mark.text });
  node.style.background = mark.colour;
  node.onclick = () => goTo(mark.at);
  document.body.append(node);
  marks.push({ dot: node, at: mark.at });
}

function showMarks(list, layer) {
  marks.forEach((mark) => mark.dot.remove());
  marks = [];
  list.replaceChildren(...listed(layer).map((mark, i) => {
    dot(mark, i + 1);
    return row(mark);
  }));
}

function placeMarks() {
  const canvas = viewer.renderer.domElement.getBoundingClientRect();
  const camera = viewer.rendered.camera.getCamera();
  for (const { dot, at } of marks) {
    const p = viewer.vector3(...at).project(camera);
    dot.hidden = Math.abs(p.x) > 1 || Math.abs(p.y) > 1;
    dot.style.left = `${canvas.left + (p.x + 1) / 2 * canvas.width}px`;
    dot.style.top = `${canvas.top + (1 - p.y) / 2 * canvas.height}px`;
  }
  requestAnimationFrame(placeMarks);
}

// Step `at` of a path: earlier moves are done, later ones not yet begun.
function pose(path, at) {
  viewer.setExplode(false);  // it moves the same bodies and would put them back
  const shown = bodies();
  Object.values(shown).forEach((group) => {
    group.visible = true;
    group.position.set(0, 0, 0);
    group.quaternion.set(0, 0, 0, 1);
  });
  (path?.hide || []).forEach((id) => { const group = named(id); if (group) group.visible = false; });
  for (const move of path?.moves || []) {
    const [x, y, z, ...turn] = move.poses[Math.max(0, Math.min(at, move.poses.length - 1))];
    move.bodies.forEach((id) => {
      named(id)?.position.set(x, y, z);
      named(id)?.quaternion.set(...turn);
    });
    at -= move.poses.length - 1;
  }
  viewer.update(true);
}

function layerSwitch(layers, choose) {
  const select = element("select", {}, element("option", {}, "material colours"),
    ...layers.map((layer) => element("option", {}, layer.title)));
  select.onchange = () => choose(layers[select.selectedIndex - 1]);
  return select;
}

function pathControls() {
  const ways = element("select", {}, element("option", {}, "as assembled"),
    ...DATA.paths.map((path) => element("option", {}, path.title)));
  const slider = element("input", { type: "range", min: 0, value: 0, disabled: true });
  let path;
  ways.onchange = () => {
    path = DATA.paths[ways.selectedIndex - 1];
    slider.max = path?.moves.reduce((sum, move) => sum + move.poses.length - 1, 0) || 0;
    slider.value = 0;
    slider.disabled = !path;
    pose(path, 0);
  };
  slider.oninput = () => pose(path, +slider.value);
  return [ways, slider];
}

function panel() {
  const layers = DATA.layers || [];
  if (!layers.length && !DATA.findings.length && !DATA.paths.length && !DATA.notes.length) return;
  const box = element("details", { id: "over", open: !narrow() && window.innerHeight > 500 },
    element("summary", {}, "Layers and checks"));
  const list = element("ol"), legend = element("div");
  const choose = (layer) => {
    Object.entries(bodies()).forEach(([id, group]) => paint(group, layer, layer?.bodies[id]));
    legend.replaceChildren(...scale(layer));
    showMarks(list, layer);
    viewer.update(true);
  };
  const select = layerSwitch(layers, choose);
  if (layers.length) box.append(select, legend);
  if (DATA.paths.length) box.append(...pathControls());
  box.append(list, ...DATA.notes.map((note) => element("small", {}, note)));
  document.body.append(box);
  select.selectedIndex = layers.length ? 1 : 0;
  choose(layers[0]);
  requestAnimationFrame(placeMarks);
}

try {
  panel();
} catch (error) {  // the panel reaches inside the viewer: say so, do not vanish
  document.body.append(element("div", { id: "over" },
    `Layers and checks failed: ${error.message}. The model itself is shown.`));
  throw error;
}
