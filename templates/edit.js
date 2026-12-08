// The local editor that script/serve adds to the feed page. Never part of the built site.

const TOKEN = document.querySelector('meta[name="edit-token"]').content;
const RETURN_KEY = "zinnography-edit-return";
const dialog = document.querySelector(".preview");
const saved = {}; // photo id -> the values on disk
const current = {}; // photo id -> the values in the form
let fields = [];
let shown; // id of the photo in the preview
let latest = 0;
let checkTimer;
let hideTimer;
let rebuilt = false; // the feed behind the preview is out of date
let lastSaved = "";
let queue = Promise.resolve();

/* ---------- banner ---------- */

const banner = document.createElement("div");
banner.hidden = true;
banner.setAttribute("role", "status");
banner.addEventListener("click", (e) => e.stopPropagation()); // inside the preview, a click closes it

function flash(ok, lines) {
  const text = document.createElement("div");
  for (const line of lines) {
    const p = document.createElement("p");
    p.textContent = line;
    text.append(p);
  }
  const mark = document.createElement("span");
  mark.textContent = ok ? "✓" : "✕";
  mark.setAttribute("aria-hidden", "true");
  banner.replaceChildren(mark, text);
  if (!ok) {
    const close = document.createElement("button");
    close.type = "button";
    close.textContent = "×";
    close.setAttribute("aria-label", "Dismiss");
    close.addEventListener("click", () => {
      banner.hidden = true;
    });
    banner.append(close);
  }
  banner.className = `edit-banner ${ok ? "ok" : "bad"}`;
  // An open preview makes the rest of the page inert, so the banner has to live inside it.
  (dialog.open ? dialog : document.body).append(banner);
  banner.hidden = false;
  clearTimeout(hideTimer);
  if (ok) {
    hideTimer = setTimeout(() => {
      banner.hidden = true;
    }, 2000);
  }
}

/* ---------- server ---------- */

async function post(path, body) {
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Token": TOKEN },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(response.statusText);
    return await response.json();
  } catch (error) {
    flash(false, ["Lost contact with script/serve. Nothing was saved."]);
    throw error;
  }
}

const dirty = () =>
  Object.keys(current).filter((id) => JSON.stringify(current[id]) !== JSON.stringify(saved[id]));

// Save every changed photo and rebuild. Runs one at a time, so quick steps can't overlap.
function apply() {
  queue = queue
    .then(async () => {
      const changed = dirty();
      if (!changed.length) return;
      // A copy, so an edit made while the save is in flight still counts as unsaved.
      const sent = Object.fromEntries(changed.map((id) => [id, structuredClone(current[id])]));
      const result = await post("/edit/apply", sent);
      for (const id of result.saved) saved[id] = sent[id];
      // A value just saved joins the menus, but never under a box that is being typed in.
      if (shown)
        for (const f of fields)
          if (f.choices && document.activeElement !== form.elements[f.name]) choose(f);
      const problems = Object.entries(result.errors).flatMap(([id, byField]) =>
        Object.entries(byField).map(([field, reason]) => `${id} · ${field}: ${reason}`),
      );
      if (result.build)
        problems.push(`The build failed, so the feed is unchanged: ${result.build}`);
      else if (result.saved.length) rebuilt = true;
      const n = result.saved.length;
      lastSaved = `Saved ${n} photo${n === 1 ? "" : "s"}`;
      if (problems.length)
        flash(false, [`Saved ${n} of ${changed.length} changed photos`, ...problems]);
      else flash(true, [lastSaved]);
    })
    .catch(() => {}); // post() has already said what went wrong
  return queue;
}

// Move a photo and its sidecar to the stash, then show the next photo (or the previous, or none).
function remove(id) {
  queue = queue
    .then(async () => {
      const result = await post("/edit/delete", id);
      if (result.error) {
        flash(false, [`${id} was not deleted: ${result.error}`]);
        return;
      }
      delete saved[id]; // any unsaved edit to it goes too
      delete current[id];
      lastSaved = `Deleted ${id}`;
      if (result.build)
        flash(false, [lastSaved, `The build failed, so the feed is unchanged: ${result.build}`]);
      else {
        rebuilt = true;
        flash(true, [lastSaved]);
      }
      const fig = document.getElementById(`p-${id}`);
      const visible = [...document.querySelectorAll("#feed figure:not([hidden])")];
      const at = visible.indexOf(fig);
      const to = visible[at + 1] ?? visible[at - 1];
      fig.hidden = true; // the feed still holds it until the reload on close
      if (to) to.click();
      else dialog.close();
    })
    .catch(() => {}); // post() has already said what went wrong
}

/* ---------- form ---------- */

const form = document.createElement("form");
form.className = "edit";
form.autocomplete = "off";
const title = document.createElement("h2");
form.append(title);
form.addEventListener("click", (e) => e.stopPropagation()); // a click in the preview closes it
form.addEventListener("keydown", (e) => e.stopPropagation()); // arrows move the cursor, not the photo
form.addEventListener("submit", (e) => {
  e.preventDefault();
  apply();
});

function paint(errors = {}) {
  for (const { name } of fields) {
    const input = form.elements[name];
    input.classList.toggle("invalid", name in errors);
    input.setAttribute("aria-invalid", name in errors);
    document.getElementById(`edit-error-${name}`).textContent = errors[name] ?? "";
  }
}

// Live check of the photo on screen. A slow answer for an older edit is dropped.
async function check() {
  const id = shown;
  const mine = ++latest;
  const errors = await post("/edit/check", { [id]: current[id] });
  if (mine === latest && id === shown) paint(errors[id]);
}

const NEW = "\0"; // the value of the "new…" item; no field can hold it

// Show a field's menu when the menu has its value, else its text box.
function choose({ name, choices, open }) {
  const input = form.elements[name];
  const pick = document.getElementById(`edit-pick-${name}`);
  const value = current[shown][name];
  // Values saved since the page loaded go last; a reload puts them in order.
  const listed = new Set(choices);
  if (open) for (const values of Object.values(saved)) listed.add(values[name]);
  listed.delete("");
  const items = [...listed].map((v) => new Option(v));
  if (open) items.unshift(new Option("—", ""));
  if (open) items.push(new Option("new…", NEW));
  pick.replaceChildren(...items);
  const found = listed.has(value) || (open && value === "");
  pick.value = value;
  input.value = value; // an abandoned "new…" leaves the box empty
  pick.hidden = !found;
  input.hidden = found;
  pick.previousElementSibling.htmlFor = (found ? pick : input).id;
}

function fill() {
  title.textContent = shown;
  undo.hidden = !undoable.has(shown);
  for (const field of fields) {
    const input = form.elements[field.name];
    if (field.kind === "bool") input.checked = current[shown][field.name];
    else input.value = current[shown][field.name];
    if (field.choices) choose(field);
  }
  paint();
  check();
}

function buildForm() {
  for (const field of fields) {
    const { name, kind, description } = field;
    const box = document.createElement("div");
    box.className = "field";
    const label = document.createElement("label");
    label.htmlFor = `edit-${name}`;
    label.textContent = name;
    const input = document.createElement("input");
    input.id = `edit-${name}`;
    input.name = name;
    input.type = kind === "bool" ? "checkbox" : "text";
    if (kind === "int") input.inputMode = "numeric";
    input.setAttribute("aria-describedby", `edit-error-${name}`);
    input.addEventListener("input", () => {
      current[shown][name] = kind === "bool" ? input.checked : input.value;
      clearTimeout(checkTimer);
      checkTimer = setTimeout(check, 200);
    });
    const hint = document.createElement("small");
    hint.textContent = description;
    const error = document.createElement("p");
    error.className = "error";
    error.id = `edit-error-${name}`;
    const pick = document.createElement("select");
    pick.id = `edit-pick-${name}`;
    pick.addEventListener("input", () => {
      if (pick.value === NEW) {
        pick.hidden = true;
        input.hidden = false;
        input.value = ""; // the field keeps its value until something is typed
        label.htmlFor = input.id;
        input.focus();
        return;
      }
      input.value = pick.value;
      input.dispatchEvent(new Event("input"));
    });
    // Leaving the text box empty brings the menu back.
    if (field.choices)
      input.addEventListener("blur", () => {
        if (shown && !input.value) choose(field);
      });
    box.append(label, field.choices ? pick : kind === "bool" ? " " : "", input, hint, error);
    form.append(box);
  }
  const button = document.createElement("button");
  button.type = "submit";
  button.textContent = "Apply";
  const bin = document.createElement("button");
  bin.type = "button";
  bin.className = "delete";
  bin.textContent = "Delete";
  bin.addEventListener("click", () => {
    question.textContent = `Are you sure? This moves photo ${shown} and its sidecar to stash/.`;
    confirmBox.showModal();
  });
  scissors.type = "button";
  scissors.textContent = "Crop…";
  scissors.addEventListener("click", startCrop);
  undo.type = "button";
  undo.textContent = "Undo crop";
  undo.addEventListener("click", () => reshape("/edit/undo", shown, "Restored"));
  form.append(button, " ", scissors, " ", undo, bin, confirmBox);
  dialog.append(area, bar);
  dialog.append(form);
}

/* ---------- "are you sure?" ---------- */

// Lives in the form, so its clicks and keys don't reach the preview either.
const confirmBox = document.createElement("dialog");
confirmBox.className = "edit-confirm";
const question = document.createElement("p");
const yes = document.createElement("button");
yes.type = "button";
yes.className = "delete";
yes.textContent = "Delete";
yes.addEventListener("click", () => {
  confirmBox.close();
  remove(shown);
});
const no = document.createElement("button");
no.type = "button";
no.textContent = "Cancel";
no.autofocus = true; // so a stray Enter cancels
no.addEventListener("click", () => confirmBox.close());
confirmBox.append(question, yes, no);

/* ---------- crop, turn and straighten ---------- */

const img = dialog.querySelector("img");
const SMALLEST = 0.02; // of the photo's width or height
let box; // [left, top, right, bottom], as shares of the turned photo's bounding box
let turns = 0; // quarter turns clockwise
let drag;
let undoable = new Set(); // ids of the photos with a crop to undo
const undo = document.createElement("button");
const scissors = document.createElement("button"); // opens crop mode; greyed out while it is open

const area = document.createElement("div"); // lies over the turned photo's bounding box
area.className = "crop-area";
const frame = document.createElement("div");
frame.className = "crop-box";
for (const edges of ["lt", "t", "rt", "l", "r", "lb", "b", "rb"]) {
  const handle = document.createElement("i");
  handle.dataset.edges = edges;
  frame.append(handle);
}
area.append(frame);
area.addEventListener("click", (e) => e.stopPropagation());

const bar = document.createElement("div");
bar.className = "crop-bar";
bar.innerHTML = `
  <button type="button" data-do="left" aria-label="Turn left">↺ 90°</button>
  <button type="button" data-do="right" aria-label="Turn right">↻ 90°</button>
  <span>Straighten</span>
  <button type="button" data-do="less" aria-label="Tilt 0.1° left">−</button>
  <input type="range" min="-15" max="15" step="0.1" value="0" aria-label="Straighten">
  <button type="button" data-do="more" aria-label="Tilt 0.1° right">+</button>
  <label><input type="text" inputmode="decimal" aria-label="Degrees">°</label>
  <button type="button" data-do="crop">Apply</button>
  <button type="button" data-do="cancel">Cancel</button>`;
const tilt = bar.querySelector('[type="range"]');
const degrees = bar.querySelector('[type="text"]');
const cropping = () => document.body.classList.contains("cropping");
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);

// Show the turn and tilt on the photo, and lay the area and the box over it.
function draw() {
  const w = img.offsetWidth;
  const h = img.offsetHeight;
  const turn = ((turns * 90 + Number(tilt.value)) * Math.PI) / 180;
  const cos = Math.abs(Math.cos(turn));
  const sin = Math.abs(Math.sin(turn));
  const bw = w * cos + h * sin;
  const bh = w * sin + h * cos;
  const scale = Math.min(1, w / bw, h / bh); // the turned photo stays inside the space it had
  img.style.transform = `rotate(${turn}rad) scale(${scale})`;
  area.style.left = `${img.offsetLeft + (w - bw * scale) / 2}px`;
  area.style.top = `${img.offsetTop + (h - bh * scale) / 2}px`;
  area.style.width = `${bw * scale}px`;
  area.style.height = `${bh * scale}px`;
  const [left, top, right, bottom] = box.map((share) => `${share * 100}%`);
  frame.style.inset = `${top} calc(100% - ${right}) calc(100% - ${bottom}) ${left}`;
  degrees.value = Number(tilt.value).toFixed(1);
}

// Reset the box to the largest one of the photo's own shape that avoids the empty corners a tilt
// leaves. With no tilt that is the whole photo.
function fit() {
  const w = turns % 2 ? img.offsetHeight : img.offsetWidth;
  const h = turns % 2 ? img.offsetWidth : img.offsetHeight;
  const angle = (Math.abs(tilt.value) * Math.PI) / 180;
  const bw = w * Math.cos(angle) + h * Math.sin(angle);
  const bh = w * Math.sin(angle) + h * Math.cos(angle);
  const share = (angle ? 0.995 : 1) * Math.min(w / bw, h / bh); // a hair inside, for rounding
  const x = (share * w) / bw / 2;
  const y = (share * h) / bh / 2;
  box = [0.5 - x, 0.5 - y, 0.5 + x, 0.5 + y];
  draw();
}

function startCrop() {
  turns = 0;
  tilt.value = 0;
  document.body.classList.add("cropping");
  scissors.disabled = true;
  fit();
}

function stopCrop() {
  document.body.classList.remove("cropping");
  scissors.disabled = false;
  img.style.transform = "";
}

// Crop the photo on screen, or undo its last crop. The page then reloads, since its shape changed.
async function reshape(path, body, done) {
  const id = shown;
  await apply();
  if (dirty().length) return; // the reload would throw that edit away; apply() has said what is wrong
  queue = queue
    .then(async () => {
      const result = await post(path, body);
      if (result.error) flash(false, [`${id} was not changed: ${result.error}`]);
      else if (result.build)
        flash(false, [
          `${done} ${id}, but the build failed, so the feed is unchanged: ${result.build}`,
        ]);
      else {
        const back = { id, message: `${done} ${id}`, open: true };
        sessionStorage.setItem(RETURN_KEY, JSON.stringify(back));
        location.reload();
      }
    })
    .catch(() => {}); // post() has already said what went wrong
}

bar.addEventListener("click", (e) => {
  e.stopPropagation();
  const act = e.target.dataset.do;
  // One save for the turn, the tilt and the box.
  if (act === "crop")
    reshape("/edit/crop", { id: shown, turns, angle: Number(tilt.value), box }, "Cropped");
  if (act === "cancel") stopCrop();
  if (act === "less" || act === "more") {
    if (act === "less") tilt.stepDown();
    else tilt.stepUp();
    fit();
  }
  if (act === "left" || act === "right") {
    turns = (turns + (act === "left" ? 3 : 1)) % 4;
    fit();
  }
});
tilt.addEventListener("input", fit);
// Typed degrees take effect on Enter or on leaving the box; the slider keeps them within its range.
degrees.addEventListener("change", () => {
  tilt.value = Number.parseFloat(degrees.value) || 0;
  fit();
});
window.addEventListener("resize", () => {
  if (cropping()) draw();
});

// Drag a handle to move its edges, or the box itself to move all of it.
frame.addEventListener("pointerdown", (e) => {
  frame.setPointerCapture(e.pointerId);
  drag = { edges: e.target.dataset.edges ?? "", x: e.clientX, y: e.clientY, box };
});
frame.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const dx = (e.clientX - drag.x) / area.offsetWidth;
  const dy = (e.clientY - drag.y) / area.offsetHeight;
  let [left, top, right, bottom] = drag.box;
  if (!drag.edges) {
    const x = clamp(dx, -left, 1 - right);
    const y = clamp(dy, -top, 1 - bottom);
    box = [left + x, top + y, right + x, bottom + y];
  } else {
    if (drag.edges.includes("l")) left = clamp(left + dx, 0, right - SMALLEST);
    if (drag.edges.includes("r")) right = clamp(right + dx, left + SMALLEST, 1);
    if (drag.edges.includes("t")) top = clamp(top + dy, 0, bottom - SMALLEST);
    if (drag.edges.includes("b")) bottom = clamp(bottom + dy, top + SMALLEST, 1);
    box = [left, top, right, bottom];
  }
  draw();
});
for (const done of ["pointerup", "pointercancel"])
  frame.addEventListener(done, () => {
    drag = undefined;
  });

// While cropping, a stray click or arrow key must not close the preview or change the photo.
dialog.addEventListener(
  "click",
  (e) => {
    if (cropping() && (e.target === dialog || e.target === img)) e.stopImmediatePropagation();
  },
  true,
);
dialog.addEventListener("keydown", (e) => {
  if (cropping() && e.key.startsWith("Arrow")) e.stopPropagation();
});

/* ---------- the Edit pill ---------- */

const editing = () => document.body.classList.contains("editing");
const pill = document.createElement("button");
pill.type = "button";
pill.className = "filters-toggle edit-toggle";
pill.textContent = "Edit";

function setEditing(on) {
  document.body.classList.toggle("editing", on);
  pill.setAttribute("aria-pressed", String(on));
  localStorage.setItem("zinnography-edit", on ? "on" : "off");
}
pill.addEventListener("click", () => setEditing(!editing()));

const filtersToggle = document.querySelector(".filters-toggle");
const row = document.createElement("div");
row.className = "edit-row";
filtersToggle.before(row);
row.append(pill, filtersToggle);

/* ---------- following the preview ---------- */

dialog.addEventListener("preview-show", (e) => {
  stopCrop();
  if (!editing()) return;
  if (shown) apply(); // leaving a photo saves it
  shown = e.detail.dataset.id;
  fill();
});

dialog.addEventListener("close", async () => {
  stopCrop();
  if (!banner.hidden) document.body.append(banner);
  const left = shown;
  shown = undefined;
  if (!left) return;
  await apply();
  // Reload to show the rebuilt feed, unless that would throw away an edit that couldn't be saved.
  if (rebuilt && !dirty().length) {
    sessionStorage.setItem(RETURN_KEY, JSON.stringify({ id: left, message: lastSaved }));
    location.reload();
  }
});

window.addEventListener("beforeunload", (event) => {
  if (dirty().length) event.preventDefault();
});

/* ---------- start ---------- */

const data = await (await fetch("/edit/data")).json();
fields = data.fields;
undoable = new Set(data.undo);
for (const [id, values] of Object.entries(data.photos)) {
  saved[id] = values;
  current[id] = structuredClone(values);
}
buildForm();
setEditing(localStorage.getItem("zinnography-edit") !== "off");

// Back from a rebuild: return to the photo that was open, and say what was saved.
const back = JSON.parse(sessionStorage.getItem(RETURN_KEY) ?? "null");
sessionStorage.removeItem(RETURN_KEY);
if (back) {
  const fig = document.getElementById(`p-${back.id}`);
  fig?.scrollIntoView({ block: "center" });
  if (back.open && fig && !fig.hidden) fig.click(); // a crop: show how it came out
  flash(true, [back.message]);
}
