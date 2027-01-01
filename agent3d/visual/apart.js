// "Take apart": one slider over the order of disassembly, for the whole product
// or for the tapped body; under it the project's own moves.
const CHOSEN = 0x1565ff, IN_THE_WAY = 0xd00000;
const GAP_MM = 4;  // between bodies that are out

// Bodies at their places but those of `places` {body: [x, y, z, quaternion]};
// `hide` unseen.
function arrange(hide = [], places = {}) {
  viewer.setExplode(false);  // it moves the same bodies and would put them back
  Object.values(bodies()).forEach((group) => {
    group.visible = true;
    group.position.set(0, 0, 0);
    group.quaternion.set(0, 0, 0, 1);
    light(group);
  });
  hide.forEach((id) => { const group = named(id); if (group) group.visible = false; });
  for (const [id, [x, y, z, ...turn]] of Object.entries(places)) {
    named(id)?.position.set(x, y, z);
    if (turn.length) named(id)?.quaternion.set(...turn);
  }
}

// The body in another colour, or its own again. Its material stays the one the
// viewer hides, makes transparent and cuts.
function light({ front }, colour) {
  const material = front.material;
  if (front.own) {
    material.color.copy(front.own.color);
    material.vertexColors = front.own.vertexColors;
  } else if (colour === undefined) return;
  front.own = colour === undefined ? null
    : { color: material.color.clone(), vertexColors: material.vertexColors };
  if (colour !== undefined) {
    material.color.setHex(colour);
    material.vertexColors = false;
  }
  material.needsUpdate = true;
}

// Step `at` of a path of the project: earlier moves are done, later not begun.
function pose(path, at) {
  const places = {};
  for (const move of path?.moves || []) {
    const done = Math.max(0, Math.min(at, move.poses.length - 1));
    at -= move.poses.length - 1;
    move.bodies.forEach((id) => { places[id] = move.poses[done]; });
  }
  arrange(path?.hide, places);
  moved_apart = +otherSlider.value > 0;
  viewer.update(true);
}

let otherSlider = { value: 0 };  // back to 0 when the order places the bodies
function otherMoves(paths) {
  const ways = element("select", {}, element("option", {}, "as assembled"),
    ...paths.map((path) => element("option", {}, path.title)));
  const slider = otherSlider = element("input", { type: "range", min: 0, value: 0, disabled: true });
  let path;
  ways.onchange = () => {
    path = paths[ways.selectedIndex - 1];
    slider.max = path?.moves.reduce((sum, move) => sum + move.poses.length - 1, 0) || 0;
    slider.value = 0;
    slider.disabled = !path;
    pose(path, 0);
  };
  slider.oninput = () => pose(path, +slider.value);
  return element("details", {}, element("summary", {}, "Other moves"), ways, slider);
}

// The box of every drawn body where it stands assembled.
function boxes() {
  return Object.fromEntries(Object.entries(bodies()).map(([id, group]) => {
    const geometry = group.front.geometry;
    geometry.computeBoundingBox();
    const { min, max } = geometry.boundingBox;
    return [id, [[min.x, min.y, min.z], [max.x, max.y, max.z]]];
  }));
}

// The part of the canvas that the panel leaves free, [[left, right], [bottom,
// top]] in its own units from -1 to 1: above the panel, or beside it.
function free(panel) {
  const canvas = viewer.renderer.domElement.getBoundingClientRect();
  const box = panel.getBoundingClientRect();
  const roof = 1 - (2 * 50) / canvas.height;  // the tree's buttons
  return box.left - canvas.left > canvas.width / 3
    ? [[-0.95, (2 * (box.left - canvas.left)) / canvas.width - 1], [-0.95, roof]]
    : [[-0.95, 0.95], [1 - (2 * (box.top - canvas.top)) / canvas.height, roof]];
}

// Where the bodies that are seen lie on the canvas, in the same form.
function extent(camera) {
  const all = boxes(), seen = [];
  for (const [id, group] of Object.entries(bodies())) {
    if (!group.visible || !group.front.material.visible) continue;  // a step, the tree
    const corners = shifted(all[id], group.position.toArray());
    for (let i = 0; i < 8; i++) {
      seen.push(viewer.vector3(...[0, 1, 2].map((a) => corners[(i >> a) & 1][a])).project(camera));
    }
  }
  return ["x", "y"].map((a) => [Math.min(...seen.map((p) => p[a])), Math.max(...seen.map((p) => p[a]))]);
}

// Show all that is seen beside the panel, never nearer than at first: after the
// slider is let go, and not once the person has set the view.
let ownView = false, home;
function fit(panel) {
  if (ownView) return;
  if (!moved_apart) {
    viewer.setCameraTarget(home.target);
    viewer.setCameraZoom(home.zoom);
    return viewer.update(true);
  }
  const camera = viewer.rendered.camera.getCamera();
  const seen = extent(camera), room = free(panel);
  if (!Number.isFinite(seen[0][0])) return;  // nothing is seen
  const middle = (range) => (range[0] + range[1]) / 2, length = (range) => range[1] - range[0];
  const scale = Math.min(length(room[0]) / length(seen[0]), length(room[1]) / length(seen[1]),
    home.zoom / viewer.getCameraZoom());
  const [x, y] = [0, 1].map((a) => middle(seen[a]) - middle(room[a]) / scale);
  const depth = viewer.vector3(...viewer.getCameraTarget()).project(camera).z;
  viewer.setCameraTarget(viewer.vector3(x, y, depth).unproject(camera).toArray());
  viewer.setCameraZoom(viewer.getCameraZoom() * scale);
  viewer.update(true);
}

// The state: the order in use, what is out, the tapped body and its track.
function takeApart(orders, box) {
  let moves, steps, drawn, gone, held, hide, out, off, chosen, way;
  const head = element("b"), line = element("div"), title = element("small");
  const slider = element("input", { type: "range", min: 0, value: 0 });
  const back = element("button", { textContent: "◀ Back" });
  const forward = element("button", { textContent: "Forward ▶" });
  const all = element("button", { textContent: "Assemble all" });
  const names = (ids) => (ids.length > 1 ? `${ids[0]} +${ids.length - 1}` : ids[0]);
  const list = (ids) => (ids.length > 4 ? `${ids.slice(0, 3).join(", ")} and ${ids.length - 3} more` : ids.join(", "));
  // The last move that takes the body: of one in a group, out of the group.
  const moveOf = (id) => moves.findLastIndex((move) => move.bodies.includes(id));

  function draw() {
    const { at, current } = place(moves, off, way, +slider.value);
    otherSlider.value = 0;
    moved_apart = at.some((done) => done > 0);
    arrange(box.hidden && !moved_apart ? [] : hide, moved(moves, at));
    if (!box.hidden && chosen !== undefined && named(chosen)) {
      light(named(chosen), CHOSEN);
      if (moveOf(chosen) < 0) held[chosen]?.forEach((id) => named(id) && light(named(id), IN_THE_WAY));
    }
    say(at, current);
    all.hidden = !moved_apart;
    viewer.update(true);
  }

  function say(at, current) {
    const gone = offAt(moves, at);
    head.textContent = chosen === undefined
      ? (gone.size ? `${gone.size} of ${moves.length} steps apart` : "Assembled. Tap a part, or drag")
      : `${chosen}: ${about(gone)}`;
    const [k, taken] = current || [];
    line.textContent = current
      ? `step ${k + 1} of ${moves.length}: ${names(moves[k].bodies)}${taken ? "" : ", back in"}`
        + (moves[k].snapped ? ", a snap gives" : "")
      : "";
  }

  // What to say of the chosen body, as the slider stands.
  function about(gone) {
    const i = moveOf(chosen);
    if (i < 0) {
      return held[chosen] ? stuck(held[chosen])
        : out[chosen] ? `left out of the order (${out[chosen]})` : "stays, the rest comes off it";
    }
    const earlier = [...way.left, ...way.right].filter(([k, taken]) => taken && k !== i).map(([k]) => k);
    const group = moves[i].within.filter((id) => id !== chosen);
    const first = earlier.map((k) => (inside(moves, i, k) ? `its group (${list(group)})` : names(moves[k].bodies)));
    if (gone.has(i) !== off.has(i)) {
      if (!gone.has(i)) return "back in place";
      const others = earlier.filter((k) => !inside(moves, i, k)).map((k) => names(moves[k].bodies));
      const carried = earlier.some((k) => inside(moves, i, k)) ? ", which came off first" : "";
      return `out${group.length ? ` of its group (${list(group)})${carried}` : ""}`
        + (others.length ? `; before it: ${others.length > 3 ? `${others.length} others` : others.join(", ")}` : "");
    }
    const said = before(first, off.has(i));
    const others = moves[i].bodies.filter((id) => id !== chosen);
    return held[chosen] ? `comes off only together with ${names(others)}; ${said}` : said;
  }

  // The moves that go before, in at most two lines.
  function before(first, out) {
    if (!first.length) return out ? "drag left to put it back" : "nothing to take off first";
    const said = first.length > 3 ? `${first.length} others, the last: ${first.slice(-2).join(", ")}`
      : first.join(", ");
    return `first ${said}${out ? " off" : ""}`;
  }

  function stuck(by) {
    const more = by.length > 2 ? ` and ${by.length - 2} more` : "";
    const way = by.length ? `: ${by.slice(0, 2).join(", ")}${more} ${by.length > 1 ? "are" : "is"} in the way` : "";
    return `does not come off${way}`;
  }

  // Where the parked stop goes by the order the moves are really made in: what
  // was taken out early steps further out of the way of a later one.
  function park() {
    const made = [...(way?.left || []), ...(way?.right || [])].filter(([, taken]) => taken);
    const order = new Set([...gone, ...made.map(([k]) => k), ...steps.keys()]);
    moves = spread(steps, drawn, GAP_MM, [...order]);
  }

  // What is out now stays out; the slider starts again from here.
  function select(id) {
    if (way) {
      off = offAt(moves, place(moves, off, way, +slider.value).at);
      const made = [...way.left, ...way.right].filter(([, taken]) => taken).map(([k]) => k);
      gone = [...new Set([...gone, ...made])].filter((k) => off.has(k));  // as they left
    }
    chosen = id;
    const i = id === undefined ? -1 : moveOf(id);
    way = i >= 0 ? track(moves, off, i)
      : id === undefined ? track(moves, off) : { left: [], right: [] };
    park();
    slider.max = span(moves, way.left) + span(moves, way.right);
    // a body chosen where it stands is shown out, the way it went; the rest from here
    slider.value = i >= 0 && !off.has(i) ? slider.max : span(moves, way.left);
    slider.disabled = back.disabled = forward.disabled = +slider.max === 0;
    if (i >= 0) settle(); else draw();
  }

  function use(order) {
    ({ moves, held, hide, out } = stepsOf(order));
    steps = moves;
    arrange();  // boxes are taken where the bodies stand assembled
    drawn = Object.fromEntries(Object.entries(boxes()).filter(([id]) => !hide.includes(id)));
    off = new Set();
    gone = [];
    way = undefined;
    title.textContent = order.title;
    select();
  }

  function settle() { draw(); fit(box); }
  const step = (to) => { if (to !== undefined) { slider.value = to; settle(); } };
  back.onclick = () => step(stops(moves, way).filter((v) => v < +slider.value).pop());
  forward.onclick = () => step(stops(moves, way).find((v) => v > +slider.value));
  all.onclick = () => { off = new Set(); gone = []; way = undefined; select(); ownView = false; fit(box); };
  slider.oninput = draw;
  slider.onchange = () => fit(box);
  const which = element("select", { hidden: orders.length < 2 },
    ...orders.map((order) => element("option", {}, order.title.split(":")[0])));  // the verdict is below
  which.onchange = () => use(orders[which.selectedIndex]);
  box.append(which, head, slider, line,
    element("div", { className: "buttons" }, back, forward, all), title);
  home = { zoom: viewer.getCameraZoom(), target: viewer.getCameraTarget() };
  use(orders[0]);
  return {
    tap: (id) => { if (!box.hidden && id !== chosen) select(id); },
    draw,
  };
}
