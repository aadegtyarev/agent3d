// The column of round buttons over the model, in place of the library's toolbar (hidden by
// CSS in page.html): the view, the cut, the list of bodies, the axes; "Take apart" of layers.js joins it.
const ICONS = {
  view: '<path d="M21 8 12 3 3 8v8l9 5 9-5Z"/><path d="m3 8 9 5 9-5M12 13v8"/>',
  cut: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>',
  parts: '<path d="m12 2 10 5-10 5L2 7Z"/><path d="m2 12 10 5 10-5M2 17l10 5 10-5"/>',
  apart: '<path d="M12 2v20M2 12h20m-14-7 4-3 4 3m0 14-4 3-4-3M5 8l-3 4 3 4m14-8 3 4-3 4"/>',
  axes: '<path d="M5 19V4M5 19h15M5 19l6-6"/>',
};
const VIEWS = [["iso", "Isometric"], ["top", "Top"], ["bottom", "Bottom"], ["front", "Front"],
  ["rear", "Back"], ["left", "Left"], ["right", "Right"]];
const tool = (icon, title, onclick) => {
  const button = Object.assign(document.createElement("button"), { title, onclick });
  button.setAttribute("aria-label", title);
  button.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" ` +
    `stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[icon]}</svg>`;
  return button;
};

let fade, look = 0, shown = !narrow(), tab = "tree", axes = false;
const column = document.getElementById("tools");
const sync = () => {
  cut.classList.toggle("on", shown && tab === "clip");
  parts.classList.toggle("on", shown && tab === "tree");
  axesButton.classList.toggle("on", axes);
};
// A narrow screen shows one panel over the model and a second tap of its button closes it;
// a wide one keeps the list beside the model.
const panel = (name) => () => {
  shown = narrow() && shown && tab === name ? false : true;
  tab = name;
  viewer.showToolsPanel(shown);
  if (shown) viewer.setActiveTab(name);
  sync();
};
const turn = tool("view", "View: Isometric (tap for the next)", () => {
  look = (look + 1) % VIEWS.length;
  viewer.setView(VIEWS[look][0]);
  ownView = true;
  turn.title = `View: ${VIEWS[look][1]} (tap for ${VIEWS[(look + 1) % VIEWS.length][1]})`;
  turn.setAttribute("aria-label", turn.title);
  const name = document.getElementById("name");
  name.textContent = VIEWS[look][1];
  name.classList.remove("faded");
  clearTimeout(fade);
  fade = setTimeout(() => name.classList.add("faded"), 2000);
});
const cut = tool("cut", "Cut", panel("clip"));
const parts = tool("parts", "Parts", panel("tree"));
const axesButton = tool("axes", "Axes and grid", () => {
  axes = !axes;
  viewer.setAxes(axes);
  viewer.setGrid("grid", axes);
  sync();
});
column.prepend(turn, cut, parts, axesButton);
sync();
