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

// Remove a photo and its sidecar for good, then move to the next photo (or the previous, or out).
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

function fill() {
  title.textContent = shown;
  for (const { name, kind } of fields) {
    const input = form.elements[name];
    if (kind === "bool") input.checked = current[shown][name];
    else input.value = current[shown][name];
  }
  paint();
  check();
}

function buildForm() {
  for (const { name, kind, description } of fields) {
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
    box.append(label, kind === "bool" ? " " : "", input, hint, error);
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
    question.textContent = `Are you sure? This deletes photo ${shown} and its sidecar for good.`;
    confirmBox.showModal();
  });
  form.append(button, bin, confirmBox);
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
  if (!editing()) return;
  if (shown) apply(); // leaving a photo saves it
  shown = e.detail.dataset.id;
  fill();
});

dialog.addEventListener("close", async () => {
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
  document.getElementById(`p-${back.id}`)?.scrollIntoView({ block: "center" });
  flash(true, [back.message]);
}
