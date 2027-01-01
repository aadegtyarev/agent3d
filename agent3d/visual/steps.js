// The order of disassembly as the page uses it: pure functions, no viewer.
// A move is {bodies, poses, after, within}: `within` names the group that must
// be out, whose own move these bodies then leave; its travel adds to it. "off" is a set of numbers of moves
// whose bodies are out; a track is {left, right}: the moves that the slider
// makes from the present state to one side and to the other, [number, out].

// The one reader of the steps that findings.py gives: names become the page's.
function stepsOf(order) {
  const key = (id) => id.replaceAll("/", "|");  // "/" is the tree's
  return {
    moves: order.moves.map((move) =>
      ({ ...move, bodies: move.bodies.map(key), after: move.after.map(key),
        within: (move.within || []).map(key) })),
    held: Object.fromEntries(Object.entries(order.held || {}).map(([id, by]) =>
      [key(id), by.map(key)])),
    hide: order.hide.map(key),
    out: Object.fromEntries(Object.entries(order.left_out || {}).map(([id, why]) => [key(id), why])),
  };
}

const last = (move) => move.poses.length - 1;

// Does move i take bodies out of the group that move k takes, or one inside it?
const inside = (moves, i, k) => i !== k && moves[i].within?.length > 0
  && moves[i].within.every((id) => moves[k].bodies.includes(id));

// The earlier moves that move i waits for, directly or not: those of the bodies
// in its way, and of the group it leaves.
function needs(moves, i, found = new Set()) {
  for (let k = 0; k < i; k++) {
    if (!found.has(k) && (inside(moves, i, k)
        || moves[k].bodies.some((id) => moves[i].after.includes(id)))) {
      found.add(k);
      needs(moves, k, found);
    }
  }
  return found;
}

const missing = (moves, off, i) =>
  [...needs(moves, i)].filter((k) => !off.has(k)).sort((a, b) => a - b);

// Put move i back, `out` being what is off and then what is off after it: what
// it waits for and was put back meanwhile comes off first.
function back(moves, out, i) {
  const list = missing(moves, out, i).map((k) => [k, true]);
  list.forEach(([k]) => out.add(k));
  out.delete(i);
  return [...list, [i, false]];
}

// Put everything back: the last one out goes in first.
function assembly(moves, off) {
  const out = new Set(off), list = [];
  while (out.size) list.push(...back(moves, out, Math.max(...out)));
  return list;
}

// Of move i: take it out, what it waits for first; or put it back, a group with
// what has left it going in before. Of the whole (no i): to the left back to
// assembled, to the right all apart.
function track(moves, off, i) {
  if (i === undefined) {
    const rest = moves.map((_, k) => k).filter((k) => !off.has(k));
    return { left: assembly(moves, off), right: rest.map((k) => [k, true]) };
  }
  if (!off.has(i)) {
    return { left: [], right: [...missing(moves, off, i), i].map((k) => [k, true]) };
  }
  const out = new Set(off);
  const parts = [...off].filter((k) => inside(moves, k, i)).sort((a, b) => b - a);
  return { left: [...parts, i].flatMap((k) => back(moves, out, k)), right: [] };
}

const span = (moves, list) => list.reduce((sum, [k]) => sum + last(moves[k]), 0);

// The slider values where a move ends.
function stops(moves, { left, right }) {
  const present = span(moves, left), found = [present];
  left.reduce((at, [k]) => (found.unshift(at - last(moves[k])), at - last(moves[k])), present);
  right.reduce((at, [k]) => (found.push(at + last(moves[k])), at + last(moves[k])), present);
  return found;
}

// The pose of every move at a slider value, and the move being made there.
function place(moves, off, way, value) {
  const at = moves.map((move, k) => (off.has(k) ? last(move) : 0));
  let rest = value - span(moves, way.left), current;
  const list = rest > 0 ? way.right : way.left;
  rest = Math.abs(rest);
  for (const [k, out] of list) {
    const done = Math.min(rest, last(moves[k]));
    if (done <= 0) break;
    at[k] = out ? done : last(moves[k]) - done;
    current = [k, out];
    rest -= done;
  }
  return { at, current };
}

// A move left half way goes to the nearer end.
const offAt = (moves, at) =>
  new Set(moves.map((_, k) => k).filter((k) => at[k] > last(moves[k]) / 2));

// A box is [[x, y, z], [x, y, z]], its lowest and highest corner.
const shifted = (box, by) => box.map((corner) => corner.map((c, a) => c + by[a]));

// How far boxes that move as one must go on along `way` (one axis, 1 or -1) to
// stand clear of the others.
function beyond(boxes, [axis, sign], others, gap) {
  let far = 0, again = true;
  const along = [0, 0, 0];
  while (again) {
    again = false;
    along[axis] = sign * far;
    for (const box of boxes) {
      const [low, high] = shifted(box, along);
      for (const other of others) {
        if ([0, 1, 2].every((a) => low[a] < other[1][a] + gap - 1e-6 && high[a] > other[0][a] - gap + 1e-6)) {
          const more = sign > 0 ? other[1][axis] + gap - low[axis] : high[axis] - other[0][axis] + gap;
          far += more;
          along[axis] = sign * far;
          [low[axis], high[axis]] = [low[axis] + sign * more, high[axis] + sign * more];
          again = true;
        }
      }
    }
  }
  return far;
}

// Where each body is: the travel of all the moves that take it, added up.
function moved(moves, at) {
  const found = {};
  moves.forEach((move, k) => {
    if (!at[k]) return;
    for (const id of move.bodies) {
      found[id] = (found[id] || [0, 0, 0]).map((c, a) => c + move.poses[at[k]][a]);
    }
  });
  return found;
}

const around = (a, b) => [a[0].map((c, i) => Math.min(c, b[0][i])), a[1].map((c, i) => Math.max(c, b[1][i]))];

// The poses of a move, gone on by `far` along its last direction.
function further(move, [axis, sign], far) {
  if (!far) return move;
  const end = move.poses[last(move)];
  return { ...move, poses: [...move.poses, ...Array.from({ length: 10 }, (_, i) =>
    end.map((c, a) => (a === axis ? c + (sign * far * (i + 1)) / 10 : c)))] };
}

const direction = (move) => {
  const end = move.poses[last(move)], step = end.map((c, a) => c - move.poses[last(move) - 1][a]);
  const axis = [1, 2].reduce((best, a) => (Math.abs(step[a]) > Math.abs(step[best]) ? a : best), 0);
  return [axis, Math.sign(step[axis])];
};

// Each move goes on, after its checked way and in its last direction, until
// where it stops is clear of what still stands and of the whole way of every
// later move: an exploded view, what leaves first ends furthest, and nothing
// is driven through. A group and what leaves it (`within`) is a view of its own,
// and the group stops with room for all of it. `order`: the numbers of the
// moves as they are made. boxes: {body: box} of the drawn bodies; to be seen
// only, nothing is judged.
function spread(moves, boxes, gap, order = moves.map((_, k) => k)) {
  const level = (move) => `${move.within || []}`;
  const gone = {}, taken = [];  // the bodies that left a level before a move
  for (const k of order) {
    taken[k] = gone[level(moves[k])] || [];
    gone[level(moves[k])] = [...taken[k], ...moves[k].bodies];
  }
  const found = [...moves], later = {};  // {level: [{bodies, box}]} on the ways of later moves
  for (const k of [...order].reverse()) {
    const move = moves[k], mine = move.bodies.filter((id) => boxes[id]);
    if (!mine.length) continue;
    // The room that leaving what is inside will take, carried along.
    const room = Object.entries(later).filter(([, ways]) =>
      ways[0].group.length && ways[0].group.every((id) => move.bodies.includes(id)))
      .flatMap(([, ways]) => ways.map((way) => way.box));
    const here = [...mine.map((id) => boxes[id]), ...room];
    const scope = move.within?.length ? move.within.filter((id) => boxes[id]) : Object.keys(boxes);
    const others = [...scope.filter((id) => !mine.includes(id) && !taken[k].includes(id)).map((id) => boxes[id]),
      ...(later[level(move)] || []).filter((way) => !way.bodies.some((id) => mine.includes(id)))
        .map((way) => way.box)];
    const end = move.poses[last(move)], [axis, sign] = direction(move);
    const far = sign ? beyond(here.map((box) => shifted(box, end)), [axis, sign], others, gap) : 0;
    found[k] = further(move, [axis, sign], far);
    const stop = found[k].poses[last(found[k])];
    const corners = [...move.poses, ...(far ? [stop] : [])];
    const boxesOfWay = [...corners.slice(1).flatMap((pose, i) => mine.map((id) =>
      around(shifted(boxes[id], corners[i]), shifted(boxes[id], pose)))),
      ...room.map((box) => shifted(box, stop))];
    (later[level(move)] ||= []).push(...boxesOfWay.map((box) =>
      ({ box, bodies: mine, group: move.within || [] })));
  }
  return found;
}

if (typeof module !== "undefined") {
  module.exports = { stepsOf, inside, needs, track, span, stops, place, offAt, beyond, spread, moved };
}
