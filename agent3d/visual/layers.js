// The panels under the viewer: layers of a property, findings, verified paths.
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

// Marks: numbered dots that follow the model, their texts in the panel. They
// stand where the parts are assembled: shown only with the findings, and not
// while parts are apart.
let marks = [], moved_apart = false;
function goTo(at) {
  ownView = true;
  viewer.setCameraTarget(at);
  viewer.setCameraZoom(Math.max(viewer.getCameraZoom(), 2));
  viewer.update(true);
}

// The colour of a result: red stops, amber waits for a decision. "accepted" is
// decided: grey, folded, not counted.
const RED = ["blocked", "exceeded", "failed"];
const hue = (result) => (result === "accepted" ? "#666666"
  : RED.includes(result) ? "#c81e1e" : "#9a5b00");

// Under a layer: the findings of its case and those of no case; its own peak
// gives way to a finding at the same place, which has the reason.
function listed(layer) {
  const findings = DATA.findings
    .filter((found) => !layer || !found.case || found.case === layer.case)
    .map((found) => ({ ...found, colour: hue(found.result) }))
    .sort((a, b) => RED.includes(b.result) - RED.includes(a.result));
  const peaks = (layer?.marks || [])
    .filter((peak) => !findings.some((found) => `${found.at}` === `${peak.at}`))
    .map((peak) => ({ ...peak, colour: "#000000" }));
  return [...peaks, ...findings];
}

// The dots of all red findings would do; an amber one comes with its row.
let tapped, layerShown = false;  // layerShown: a layer of a property colours the bodies
function lightPair() {
  Object.values(bodies()).forEach((group) => light(group));
  if (!layerShown) tintBodies();
  tapped?.bodies?.forEach((id) => named(id) && light(named(id), CHOSEN));
  viewer.update(true);
}

function row(mark) {
  const item = element("li", { title: mark.text }, element("span", { textContent: mark.text }));
  item.style.color = mark.colour;
  item.onclick = () => {
    item.classList.toggle("whole");  // a long finding is cut to three lines
    tapped = mark;
    lightPair();
    hint.hidden = !moved_apart;  // the places are those of the assembled product
    if (mark.at && !moved_apart) goTo(mark.at);
  };
  return item;
}

const hint = element("b", { hidden: true,
  textContent: "Parts are apart: \"Assemble all\" first, then the row shows its place." });

function dot(mark, number, finding) {
  if (!mark.at) return;
  const node = element("div", { className: "mark", textContent: number, title: mark.text,
    hidden: true });
  node.style.background = mark.colour;
  node.onclick = () => goTo(mark.at);
  document.body.append(node);
  marks.push({ dot: node, mark, at: mark.at, finding,
    always: finding || mark.colour === "#000000" });
}

// The dots of the findings of the opened body only: hundreds of dots are not a picture.
function dotsOf(group) {
  marks.filter((one) => one.finding).forEach((one) => one.dot.remove());
  marks = marks.filter((one) => !one.finding);
  group?.items.forEach((mark, i) => dot(mark, i + 1, true));
}

// One line per body with findings: its count and its worst result; a tap flies to the body
// and opens its findings, one level down.
const WORST = ["blocked", "exceeded", "failed", "unknown", "at_risk"];
const rank = (result) => (WORST.includes(result) ? WORST.indexOf(result) : WORST.length);
function byBody(waiting) {
  const groups = new Map();
  for (const mark of waiting) {
    for (const id of mark.bodies?.length ? mark.bodies : [""]) {
      if (!groups.has(id)) groups.set(id, { body: id, items: [] });
      groups.get(id).items.push(mark);
    }
  }
  return [...groups.values()]
    .map((group) => ({ ...group, worst: group.items.map((m) => m.result).sort((a, b) => rank(a) - rank(b))[0] }))
    .sort((a, b) => rank(a.worst) - rank(b.worst) || b.items.length - a.items.length);
}

function bodyRow(group) {
  const details = element("ol", { hidden: true }, ...group.items.map(row));
  const line = element("div", { className: "bodyline" },
    element("b", { textContent: group.body || "not of one body" }),
    element("span", { textContent: `${group.items.length} · ${group.worst}` }));
  const item = element("li", { className: "bodyrow" }, line, details);
  item.style.color = hue(group.worst);
  line.onclick = () => {
    details.hidden = !details.hidden;
    dotsOf(details.hidden ? null : group);
    tapped = group.body && named(group.body) ? { bodies: [group.body] } : undefined;
    lightPair();
    hint.hidden = !moved_apart;
    const box = group.body && boxes()[group.body.replaceAll("/", "|")];
    if (box && !moved_apart) goTo(box[0].map((low, i) => (low + box[1][i]) / 2));
  };
  return item;
}

// The bodies with a finding that waits, in the colour of its worst one, while the take-apart
// panel does not colour them itself.
const TINT = { red: 0xd32f2f, amber: 0xf0a000 };
function tintBodies() {
  const take = document.getElementById("take");
  if (take && !take.hidden) return;
  const waiting = DATA.findings.filter((one) => one.result && one.result !== "accepted");
  for (const group of byBody(waiting)) {
    const body = group.body && named(group.body);
    if (body) light(body, RED.includes(group.worst) ? TINT.red : TINT.amber);
  }
}

// The findings numbered, the peaks of a layer apart, the accepted folded;
// returns how many wait for a decision.
function showMarks(list, peaks, folded, layer) {
  marks.forEach((mark) => mark.dot.remove());
  marks = [];
  const all = listed(layer), accepted = all.filter((mark) => mark.result === "accepted");
  const waiting = all.filter((mark) => mark.result && mark.result !== "accepted");
  list.replaceChildren(...byBody(waiting).map(bodyRow));
  peaks.replaceChildren(...all.filter((mark) => !mark.result)
    .map((mark) => { dot(mark, "▲"); return row(mark); }));
  folded.hidden = !accepted.length;
  folded.replaceChildren(element("summary", {}, `Accepted (${accepted.length})`),
    element("ul", {}, ...accepted.map(row)));
  return waiting.length;
}

function placeMarks(panel) {
  const canvas = viewer.renderer.domElement.getBoundingClientRect();
  const camera = viewer.rendered.camera.getCamera();
  for (const { dot, at, mark, always } of marks) {
    const p = viewer.vector3(...at).project(camera);
    dot.hidden = panel.hidden || moved_apart || !(always || mark === tapped) || Math.abs(p.x) > 1 || Math.abs(p.y) > 1;
    dot.style.left = `${canvas.left + (p.x + 1) / 2 * canvas.width}px`;
    dot.style.top = `${canvas.top + (1 - p.y) / 2 * canvas.height}px`;
  }
  requestAnimationFrame(() => placeMarks(panel));
}

function layerSwitch(layers, choose) {
  const select = element("select", {}, element("option", {}, "material colours"),
    ...layers.map((layer) => element("option", {}, layer.title)));
  select.onchange = () => choose(layers[select.selectedIndex - 1]);
  return select;
}

// A button of the bar at the bottom and its panel; one panel is open at a time.
const docked = [];
function dock(label, id, changed) {
  const box = element("div", { id, className: "panel", hidden: true });
  const button = element("button", { textContent: label });
  button.onclick = () => open(box.hidden ? box : null);
  docked.push({ box, button, changed });
  document.body.append(box);
  (document.getElementById("bar") || document.body.appendChild(element("div", { id: "bar" })))
    .append(button);
  return { box, button };
}

function open(box) {
  for (const one of docked) {
    one.box.hidden = one.box !== box;
    one.button.classList.toggle("on", !one.box.hidden);
    one.changed?.();
  }
}

// The library's button that pulls all bodies apart: its slider lies under a
// panel and the marks would stay behind, so the panels close. Nothing of ours
// places the bodies then.
document.addEventListener("click", (event) => {
  if (!event.target.closest(".tcv_button_explode")
      || viewer.state.get("animationMode") !== "explode") return;
  docked.forEach(({ box, button }) => { box.hidden = true; button.classList.remove("on"); });
});

function findingsPanel() {
  const layers = DATA.layers || [];
  if (!layers.length && !DATA.findings.length && !DATA.notes.length) return;
  const { box, button } = dock("Findings", "over", () => {
    hint.hidden = true;
    if (box.hidden && tapped) { tapped = undefined; lightPair(); } else if (!layerShown) tintBodies();
  });
  const list = element("ol"), peaks = element("ul"), folded = element("details"), legend = element("div");
  const choose = (layer) => {
    Object.values(bodies()).forEach((group) => light(group));  // paint the own material
    Object.entries(bodies()).forEach(([id, group]) => paint(group, layer, layer?.bodies[id]));
    layerShown = !!layer;
    if (!layerShown) tintBodies();
    legend.replaceChildren(...scale(layer));
    const waiting = showMarks(list, peaks, folded, layer);
    button.textContent = waiting ? `Findings (${waiting})` : "Findings";  // 0 would read as "all is well"
    viewer.update(true);
  };
  const select = layerSwitch(layers, choose);
  if (layers.length) box.append(select, legend);
  const unmeasured = new Set(DATA.paths.flatMap((path) => path.to_measure || [])).size;
  if (unmeasured) box.append(element("small", {}, `${unmeasured} bodies to measure`));
  box.append(hint, peaks, list, folded, ...DATA.notes.map((note) => element("small", {}, note)));
  select.selectedIndex = layers.length ? 1 : 0;
  choose(layers[0]);
  placeMarks(box);
}

function takePanel() {
  const orders = DATA.paths.filter((path) => path.held);
  const others = DATA.paths.filter((path) => !path.held);
  const unchecked = DATA.unchecked || [];  // an order that nobody has checked is not drawn
  if (!DATA.paths.length && !unchecked.length) return;
  let apart;
  const { box } = dock("Take apart", "take", () => apart?.draw());
  if (orders.length) apart = takeApart(orders, box);
  unchecked.forEach((one) => box.append(element("div", {},
    `The order of ${one.state} is not checked: `, element("code", {}, one.command), `, ${one.about}.`)));
  if (others.length) box.append(otherMoves(others));
  return apart;
}

let apart;
try {
  apart = takePanel();
  findingsPanel();
} catch (error) {  // the panels reach inside the viewer: say so, do not vanish
  document.body.append(element("div", { className: "panel" },
    `Layers and checks failed: ${error.message}. The model itself is shown.`));
  throw error;
}
