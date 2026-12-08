// Zinnography: weighted feed, lazy loading, filters (mirrored in the URL), banner fade, preview.

/* ---------- config ---------- */

// Weight 1 gets `smallest`, weight 10 gets `largest` (percent of the feed's width, for a 3:2 landscape).
// The first band whose minScreen <= window.innerWidth is used.
const SIZES = [
  { minScreen: 1100, smallest: 15, largest: 60 }, // desktop
  { minScreen: 700, smallest: 22, largest: 70 }, // tablet
  { minScreen: 0, smallest: 33, largest: 100 }, // phone
];

const feed = document.getElementById("feed");
const figures = [...feed.querySelectorAll("figure")];
const empty = document.querySelector(".feed-empty");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

/* ---------- sizing ---------- */

function applyWidths(visible) {
  const band = SIZES.find((b) => b.minScreen <= window.innerWidth) ?? SIZES.at(-1);
  const cs = getComputedStyle(feed);
  const inner = feed.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  for (const fig of visible) {
    const weight = Math.min(10, Math.max(1, Number.parseInt(fig.dataset.weight, 10) || 5));
    const percent = band.smallest + ((band.largest - band.smallest) * (weight - 1)) / 9;
    const img = fig.querySelector(".frame img");
    // Weight sets area, not width: `percent` is the width of a 3:2 landscape, and every other
    // shape is scaled to cover the same area (a 2:3 portrait is that landscape turned on its side).
    const shape = Math.sqrt(img.getAttribute("width") / img.getAttribute("height") / 1.5) || 1;
    // round down so a row never overflows; cap for shapes wider than 3:2
    const width = Math.min(inner, Math.floor((inner * percent * shape) / 100));
    fig.style.width = `${width}px`;
    img.sizes = `${width}px`;
  }
}

/* ---------- packing ---------- */

// Slide each photo straight up until it rests on a photo above it (or the feed top).
function pack(visible) {
  feed.style.height = "";
  for (const fig of visible) fig.style.transform = "";

  const cs = getComputedStyle(feed);
  const feedTop = feed.getBoundingClientRect().top + feed.clientTop;
  const floor = parseFloat(cs.paddingTop);
  const settled = []; // { left, right, bottom } of placed photos
  let lowest = floor;
  const moves = [];

  for (const fig of visible) {
    const r = fig.getBoundingClientRect();
    let top = floor;
    for (const p of settled) {
      const overlapsSideways = p.right > r.left + 1 && p.left < r.right - 1;
      if (overlapsSideways && p.bottom > top) top = p.bottom;
    }
    const bottom = top + r.height;
    settled.push({ left: r.left, right: r.right, bottom });
    lowest = Math.max(lowest, bottom);
    moves.push([fig, Math.round(top - (r.top - feedTop))]);
  }

  for (const [fig, shift] of moves) fig.style.transform = `translateY(${shift}px)`;
  feed.style.height = `${Math.ceil(lowest + parseFloat(cs.paddingBottom))}px`;
}

/* ---------- layout ---------- */

function layout() {
  const visible = figures.filter((fig) => !fig.hidden);
  applyWidths(visible);
  pack(visible);
  empty.hidden = visible.length > 0;
  refreshLazy(visible);
}

let lastWidth = window.innerWidth;
let resizeQueued = false;
window.addEventListener("resize", () => {
  if (resizeQueued) return;
  resizeQueued = true;
  requestAnimationFrame(() => {
    resizeQueued = false;
    // Phones fire resize when the URL bar hides or shows; only a width change needs a re-pack.
    if (window.innerWidth === lastWidth) return;
    lastWidth = window.innerWidth;
    layout();
  });
});

/* ---------- lazy loading ---------- */

function load(fig) {
  const img = fig.querySelector(".frame img");
  fig.dataset.requested = "true";
  const done = () => fig.classList.add("loaded"); // on error too, so the placeholder stays
  img.addEventListener("load", done, { once: true });
  img.addEventListener("error", done, { once: true });
  img.srcset = img.dataset.srcset; // `sizes` was already set by applyWidths
  img.src = img.dataset.src;
}

const observer = new IntersectionObserver(
  (entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      observer.unobserve(entry.target);
      load(entry.target);
    }
  },
  { rootMargin: "100% 0px" },
);

function refreshLazy(visible) {
  observer.disconnect();
  for (const fig of visible) if (!fig.dataset.requested) observer.observe(fig);
}

/* ---------- filters ---------- */

const filters = document.querySelector(".filters");
const toggle = filters.querySelector(".filters-toggle");
const panel = filters.querySelector(".filters-panel");
const form = panel;
const favoriteBox = form.elements.favorite;
const groups = [...form.querySelectorAll(".filter-group")];

function readState() {
  const fields = new Map();
  for (const group of groups) {
    const boxes = [...group.querySelectorAll("input")];
    fields.set(boxes[0].name, new Set(boxes.filter((b) => b.checked).map((b) => b.value)));
  }
  return { favorite: favoriteBox.checked, fields };
}

function matches(fig, state) {
  if (state.favorite && fig.dataset.favorite !== "true") return false;
  for (const [field, wanted] of state.fields) {
    if (wanted.size === 0) continue;
    const value = fig.getAttribute(`data-f-${field}`);
    if (value === null || !wanted.has(value)) return false;
  }
  return true;
}

function updateBadges(state) {
  let total = 0;
  groups.forEach((group, i) => {
    const count = [...state.fields.values()][i].size;
    total += count;
    const badge = group.querySelector(".filter-group-count");
    badge.textContent = `(${count})`;
    badge.hidden = count === 0;
  });
  const badge = toggle.querySelector(".filters-count");
  badge.textContent = String(total);
  badge.hidden = total === 0;
}

function applyFilters({ fromUser }) {
  const state = readState();
  for (const fig of figures) fig.hidden = !matches(fig, state);
  updateBadges(state);
  if (fromUser) writeUrl(state);
  layout();
  // Don't leave a visitor staring at empty banner below a feed that just shrank.
  if (fromUser && feed.getBoundingClientRect().top < 0) {
    window.scrollTo({
      top: feed.getBoundingClientRect().top + window.scrollY,
      behavior: reducedMotion.matches ? "auto" : "smooth",
    });
  }
}

form.addEventListener("change", () => applyFilters({ fromUser: true }));
// `reset` fires before the boxes change, so apply on the next frame.
form.addEventListener("reset", () => requestAnimationFrame(() => applyFilters({ fromUser: true })));

function setPanel(open) {
  panel.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
}
toggle.addEventListener("click", () => setPanel(panel.hidden));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !panel.hidden) {
    setPanel(false);
    toggle.focus();
  }
});

// A click outside the panel only closes it; it must not also open a photo's preview.
let swallowClick = false;
document.addEventListener(
  "pointerdown",
  (e) => {
    swallowClick = !panel.hidden && !filters.contains(e.target);
    if (swallowClick) setPanel(false);
  },
  true,
);
document.addEventListener(
  "click",
  (e) => {
    if (!swallowClick) return;
    swallowClick = false;
    e.stopPropagation();
    e.preventDefault();
  },
  true,
);

/* ---------- URL state ---------- */

// Canonical order: favorite first, then groups and values in menu order. Default view = no "?".
function writeUrl(state) {
  const params = new URLSearchParams();
  if (!state.favorite) params.append("favorite", "false");
  for (const [field, wanted] of state.fields) {
    for (const box of form.querySelectorAll(`input[name="${field}"]`)) {
      if (wanted.has(box.value)) params.append(field, box.value);
    }
  }
  const query = params.toString();
  history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
}

// Unknown parameters and values are ignored; they drop out the next time the URL is written.
function readUrl() {
  const params = new URLSearchParams(location.search);
  favoriteBox.checked = params.get("favorite") !== "false";
  for (const group of groups) {
    for (const box of group.querySelectorAll("input")) {
      box.checked = params.getAll(box.name).includes(box.value);
    }
  }
}

/* ---------- banner title ---------- */

// The title and scroll hint fade out as the feed slides over them, so nothing peeks through holes.
const banner = document.querySelector(".banner");
let fadeQueued = false;
function fadeTitle() {
  fadeQueued = false;
  const progress = Math.min(1, Math.max(0, window.scrollY / (window.innerHeight * 0.35)));
  banner.style.setProperty("--fade", String(1 - progress));
}
window.addEventListener(
  "scroll",
  () => {
    if (fadeQueued) return;
    fadeQueued = true;
    requestAnimationFrame(fadeTitle);
  },
  { passive: true },
);

/* ---------- preview ---------- */

const dialog = document.querySelector(".preview");
const dialogImg = dialog.querySelector("img");
const dialogCaption = dialog.querySelector(".caption");
const dialogMeta = dialog.querySelector(".meta");
const dialogPrevious = dialog.querySelector(".previous");
const dialogNext = dialog.querySelector(".next");
let current; // the figure in the preview

// The photo `offset` places from the current one, among those the filters show. None past either end.
function neighbour(offset) {
  const visible = figures.filter((f) => !f.hidden);
  return visible[visible.indexOf(current) + offset];
}

function openPreview(fig) {
  current = fig;
  const img = fig.querySelector(".frame img");
  // The width it will really be shown at; a tall photo is limited by height, not width.
  const ratio = img.width / img.height;
  const shown = Math.min(window.innerWidth * 0.92, 1500, window.innerHeight * 0.78 * ratio);
  dialogImg.sizes = `${Math.round(shown)}px`;
  dialogImg.srcset = img.dataset.srcset;
  dialogImg.src = img.dataset.src;
  dialogImg.alt = img.alt;
  dialogCaption.textContent = fig.querySelector("figcaption").textContent.trim();
  dialogMeta.textContent = fig.querySelector(".meta").textContent.trim();
  dialogPrevious.hidden = !neighbour(-1);
  dialogNext.hidden = !neighbour(1);
  // For script/serve's local editor, which follows along; nothing on the live site listens.
  dialog.dispatchEvent(new CustomEvent("preview-show", { detail: fig }));
  if (!dialog.open) {
    dialog.showModal();
    dialog.focus(); // not the first arrow, which would get a focus ring on the next key press
  }
}

function step(offset) {
  const fig = neighbour(offset);
  if (fig) openPreview(fig);
}

for (const fig of figures) {
  fig.tabIndex = 0;
  fig.setAttribute("role", "button");
  fig.addEventListener("click", () => openPreview(fig));
  fig.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openPreview(fig);
    }
  });
}
for (const [button, offset] of [
  [dialogPrevious, -1],
  [dialogNext, 1],
]) {
  button.addEventListener("click", (e) => {
    e.stopPropagation(); // a click anywhere else in the preview closes it
    step(offset);
  });
}
// On the document: hiding an arrow at the end of the feed takes the focus out of the dialog.
document.addEventListener("keydown", (e) => {
  if (!dialog.open) return;
  if (e.key === "ArrowLeft") step(-1);
  if (e.key === "ArrowRight") step(1);
});
dialog.addEventListener("click", () => dialog.close());
// Closing hands focus back to the photo, which would keep a focus ring; let go of it.
dialog.addEventListener("close", () => document.activeElement?.blur());

/* ---------- debug ---------- */

function syncDebug() {
  document.body.classList.toggle("debug", location.hash === "#debug");
}
window.addEventListener("hashchange", syncDebug);

/* ---------- start ---------- */

syncDebug();
fadeTitle();
readUrl();
applyFilters({ fromUser: false });
feed.classList.add("ready");
