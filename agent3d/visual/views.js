// The row of views, DATA.views of page.py. A view sets the eyes of the tree, so
// the tree shows it and a step of taking apart (group.visible) never brings a
// hidden body back.
let ghosts = [];  // paths of the see-through bodies
const groupAt = (path) => viewer.rendered.nestedGroup.groups[path];
const eyes = (paths, on) => paths.forEach((path) => viewer.setState(path, on ? [1, 1] : [0, 0]));

// Faces and outlines fade: a housing with vents would else hide with lines.
function seeThrough({ front, edgeMaterial }, on) {
  for (const [material, opacity] of [[front.material, 0.15], [edgeMaterial, 0.3]]) {
    if (!material) continue;
    material.transparent = on;
    material.opacity = on ? opacity : 1;
    material.depthWrite = !on;
    material.needsUpdate = true;
  }
}

function show({ off = [], ghost = [] }) {
  ghosts = [];
  for (const [path, group] of Object.entries(viewer.rendered.nestedGroup.groups)) {
    if (!group.front) continue;
    const id = path.split("/").pop();
    eyes([path], !off.includes(id));
    seeThrough(group, ghost.includes(id));
    if (ghost.includes(id)) ghosts.push(path);
  }
  viewer.update(true);
}

// A tap goes through the see-through bodies to what is behind; where nothing
// is, it takes them.
function pickThrough(pick) {
  const aside = ghosts.filter((path) => groupAt(path).front.material.visible);
  eyes(aside, false);
  pick();
  eyes(aside, true);
  if (!picked && aside.length) pick();
}

if (DATA.views.length) {
  const row = element("div", { id: "views" });
  row.append(...DATA.views.map((view, i) => {
    const button = element("button", { textContent: view.title, className: i ? "" : "on" });
    button.onclick = () => {
      show(view);
      document.getElementById("name").textContent = view.note || "";
      [...row.children].forEach((one) => one.classList.toggle("on", one === button));
    };
    return button;
  }));
  document.body.append(row);
}
