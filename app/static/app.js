"use strict";

// ---------------------------------------------------------------- state
const state = {
  exams: [],          // library listing
  exam: null,         // currently open exam (split data from the server)
  editing: false,
  drawing: false,
  selected: null,     // {kind: "ex"|"stem", key, idx} in edit mode
  basket: loadBasket(),
  settings: { library_dir: "", export_parent: "" },
  students: [],                 // [{id, name, homework_count, last_homework}]
  studentId: loadStudentId(),   // who the homework is for
  given: new Map(),             // "examId|label" -> {first, last, times} for that student
};

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, v);
  }
  for (const kid of kids) if (kid != null) n.append(kid);
  return n;
};

// ---------------------------------------------------------------- api
async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function toast(msg, ms = 2600) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), ms);
}

// ---------------------------------------------------------------- basket (kept in this browser)
function loadBasket() {
  try { return JSON.parse(localStorage.getItem("bac.basket") || "[]"); } catch { return []; }
}
function saveBasket() {
  try { localStorage.setItem("bac.basket", JSON.stringify(state.basket)); } catch { /* private mode */ }
}
const basketIndex = (examId, label) =>
  state.basket.findIndex((b) => b.exam_id === examId && b.label === label);

function toggleBasket(label) {
  const ex = state.exam;
  const i = basketIndex(ex.id, label);
  if (i >= 0) state.basket.splice(i, 1);
  else {
    const g = givenInfo(ex.id, label);
    if (g && !confirm(`${currentStudentName()} already received ${label} on ${fmtDate(g.last)}` +
                      `${g.times > 1 ? ` (${g.times} times)` : ""}.\nAdd it again?`)) return;
    state.basket.push({ exam_id: ex.id, label, exam: ex.short || ex.title, rev: ex.rev });
  }
  saveBasket();
  renderBasket();
  renderBoxes();
}

// ---------------------------------------------------------------- students
function loadStudentId() {
  try { return Number(localStorage.getItem("bac.student")) || null; } catch { return null; }
}
function saveStudentId() {
  try { localStorage.setItem("bac.student", state.studentId ? String(state.studentId) : ""); } catch { /* private mode */ }
}
function currentStudentName() {
  const s = state.students.find((x) => x.id === state.studentId);
  return s ? s.name : "";
}
const givenKey = (examId, label) => `${examId}|${label}`;
const givenInfo = (examId, label) => state.given.get(givenKey(examId, label)) || null;

function fmtDate(iso) {
  if (!iso) return "";
  const [d] = iso.split("T");
  const [y, m, day] = d.split("-");
  return `${day}.${m}.${y}`;
}

async function loadStudents() {
  try {
    state.students = (await api("GET", "/api/students")).students;
  } catch (e) {
    toast("Could not load students: " + e.message, 4000);
  }
  if (state.studentId && !state.students.some((s) => s.id === state.studentId)) {
    state.studentId = null;
    saveStudentId();
  }
  renderStudentSelect();
}

function renderStudentSelect() {
  const sel = $("studentSelect");
  sel.replaceChildren(el("option", { value: "" }, state.students.length ? "— choose a student —" : "— add a student first —"));
  for (const s of state.students) sel.append(el("option", { value: String(s.id) }, s.name));
  sel.value = state.studentId ? String(state.studentId) : "";
  sel.classList.toggle("unset", !state.studentId);
}

async function loadGiven() {
  state.given = new Map();
  if (state.studentId) {
    try {
      const res = await api("GET", `/api/students/${state.studentId}/given`);
      for (const g of res.given) state.given.set(givenKey(g.exam_id, g.label), g);
    } catch (e) {
      toast("Could not load the homework history: " + e.message, 4000);
    }
  }
  renderBoxes();
  renderBasket();
  renderLibrary();
}

async function selectStudent(id) {
  state.studentId = id || null;
  saveStudentId();
  renderStudentSelect();
  await loadGiven();
}

function renderBasket() {
  const list = $("basketList");
  list.replaceChildren();
  state.basket.forEach((b, i) => {
    const src = `/api/exams/${b.exam_id}/exercise/${encodeURIComponent(b.label)}.png?rev=${b.rev || 0}`;
    const img = el("img", { src, alt: `${b.exam} ${b.label}`, title: "Show in exam", loading: "lazy" });
    img.addEventListener("error", () => item.classList.add("missing"));
    img.addEventListener("click", () => openExam(b.exam_id, b.label));
    const g = givenInfo(b.exam_id, b.label);
    const item = el("li", { class: "bitem" },
      el("div", { class: "bitem-head" },
        el("div", { class: "bitem-title" }, el("b", {}, b.label), "  ", el("span", { class: "muted" }, b.exam)),
        el("div", { class: "bitem-actions" },
          el("button", { title: "Move up", "aria-label": "Move up", onclick: () => moveItem(i, -1) }, "↑"),
          el("button", { title: "Move down", "aria-label": "Move down", onclick: () => moveItem(i, 1) }, "↓"),
          el("button", { title: "Remove", "aria-label": "Remove", onclick: () => removeItem(i) }, "✕"),
        )),
      g ? el("div", { class: "given-tag" }, `Already given to ${currentStudentName()} on ${fmtDate(g.last)}`) : null,
      img);
    list.append(item);
  });
  $("basketCount").textContent = state.basket.length;
  $("basketEmpty").hidden = state.basket.length > 0;
  $("clearBasket").hidden = state.basket.length === 0;
  const needStudent = state.basket.length > 0 && !state.studentId;
  $("exportBtn").disabled = state.basket.length === 0 || !state.studentId;
  $("exportHint").hidden = !needStudent;
  $("exportHint").textContent = "Choose who this homework is for (above).";
}
function moveItem(i, d) {
  const j = i + d;
  if (j < 0 || j >= state.basket.length) return;
  [state.basket[i], state.basket[j]] = [state.basket[j], state.basket[i]];
  saveBasket(); renderBasket(); renderBoxes();
}
function removeItem(i) {
  state.basket.splice(i, 1);
  saveBasket(); renderBasket(); renderBoxes();
}

// ---------------------------------------------------------------- library
async function loadLibrary() {
  try {
    const data = await api("GET", "/api/exams");
    state.exams = data.exams;
    $("libDir").textContent = data.library_dir;
    $("libDir").title = data.library_dir;
    renderLibrary();
  } catch (e) {
    toast("Could not read the exams folder: " + e.message, 5000);
  }
}

// How much of an exam the selected student has received.
// null when no student is selected or the exam was never opened (exercises unknown).
function examProgress(x) {
  if (!state.studentId || !x.labels || !x.labels.length) return null;
  const given = x.labels.filter((l) => state.given.has(givenKey(x.id, l))).length;
  return { given, total: x.labels.length, done: given === x.labels.length };
}

function loadHideDone() {
  try { return localStorage.getItem("bac.hideDone") === "1"; } catch { return false; }
}
function saveHideDone(on) {
  try { localStorage.setItem("bac.hideDone", on ? "1" : "0"); } catch { /* private mode */ }
}

function renderLibrary() {
  const q = $("filter").value.trim().toLowerCase();
  const hideBox = $("hideDone");
  hideBox.disabled = !state.studentId;
  $("hideDoneLabel").title = state.studentId
    ? `Hide exams whose exercises were all given to ${currentStudentName()}`
    : "Choose a student first";
  const hideDone = hideBox.checked && Boolean(state.studentId);

  const nav = $("examList");
  nav.replaceChildren();
  const matching = state.exams.filter((x) =>
    !q || (x.title + " " + x.rel_path).toLowerCase().includes(q));
  const shown = hideDone ? matching.filter((x) => !(examProgress(x) || {}).done) : matching;
  const hidden = matching.length - shown.length;
  if (!shown.length) {
    const msg = !state.exams.length ? "No PDF files in this folder."
      : hidden ? `All ${hidden} matching exam${hidden > 1 ? "s are" : " is"} finished for ${currentStudentName()}.`
      : "No exam matches the filter.";
    nav.append(el("p", { class: "muted small", style: "padding: 8px" }, msg));
    return;
  }
  // While filtering, every folder with a match is shown open.
  nav.append(renderTreeNode(buildTree(shown), 0, Boolean(q)));
  if (hidden) {
    nav.append(el("p", { class: "muted small hidden-note" },
      `${hidden} finished exam${hidden > 1 ? "s" : ""} hidden.`));
  }
}

// ---- folder tree
// node = { name, path, exams: [], folders: Map<name, node>, count, done }
function buildTree(exams) {
  const mk = (name, path) => ({ name, path, exams: [], folders: new Map(), count: 0, done: 0 });
  const root = mk("", "");
  for (const x of exams) {
    const done = (examProgress(x) || {}).done ? 1 : 0;
    let node = root;
    node.count++; node.done += done;
    if (x.folder) {
      for (const part of x.folder.split("/")) {
        const path = node.path ? `${node.path}/${part}` : part;
        if (!node.folders.has(part)) node.folders.set(part, mk(part, path));
        node = node.folders.get(part);
        node.count++; node.done += done;
      }
    }
    node.exams.push(x);
  }
  return root;
}

const INDENT = 14; // px per level

function renderTreeNode(node, depth, forceOpen) {
  const frag = document.createDocumentFragment();
  const who = currentStudentName();
  // Files of this folder first, then its sub-folders.
  const exams = [...node.exams].sort((a, b) => a.rel_path.localeCompare(b.rel_path, undefined, { numeric: true }));
  for (const x of exams) {
    const cur = state.exam && state.exam.id === x.id;
    const p = examProgress(x);
    let badge = null;
    if (p && p.done) {
      badge = el("span", { class: "given-badge done-badge", title: `All ${p.total} exercises given to ${who}` }, "✓ Done");
    } else if (p && p.given) {
      badge = el("span", { class: "given-badge", title: `${p.given} of ${p.total} exercises given to ${who}` }, `✓${p.given}/${p.total}`);
    }
    frag.append(el("button", {
      class: "exam-item" + (cur ? " current" : "") + (p && p.done ? " done" : ""), title: x.rel_path,
      style: `padding-left: ${8 + depth * INDENT + 16}px`,
      onclick: () => openExam(x.id),
    }, el("i", { class: "dot " + x.status }), el("span", { class: "name" }, x.title), badge));
  }
  const folders = [...node.folders.values()].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  for (const f of folders) {
    const open = forceOpen || isFolderOpen(f.path);
    const allDone = state.studentId && f.done === f.count;
    const countText = state.studentId && f.done ? `${f.done}/${f.count}` : String(f.count);
    const countTitle = state.studentId
      ? `${f.done} of ${f.count} exams finished for ${who}`
      : `${f.count} exam${f.count > 1 ? "s" : ""}`;
    frag.append(el("button", {
      class: "tree-folder" + (allDone ? " done" : ""), title: f.path, "aria-expanded": String(open),
      style: `padding-left: ${8 + depth * INDENT}px`,
      onclick: () => { setFolderOpen(f.path, !open); renderLibrary(); },
    }, el("span", { class: "caret" }, open ? "▾" : "▸"),
       el("span", { class: "folder-icon", "aria-hidden": "true" }, "📁"),
       el("span", { class: "name" }, f.name),
       el("span", { class: "folder-count" + (allDone ? " done-badge" : ""), title: countTitle },
         allDone ? `✓ ${countText}` : countText)));
    if (open) {
      const kids = el("div", { class: "tree-children", role: "group" });
      kids.append(renderTreeNode(f, depth + 1, forceOpen));
      frag.append(kids);
    }
  }
  return frag;
}

// Which folders are open is remembered in this browser.
function loadOpenFolders() {
  try { return new Set(JSON.parse(localStorage.getItem("bac.openFolders") || "[]")); } catch { return new Set(); }
}
const openFolders = loadOpenFolders();
function isFolderOpen(path) { return openFolders.has(path); }
function setFolderOpen(path, open) {
  if (open) openFolders.add(path); else openFolders.delete(path);
  try { localStorage.setItem("bac.openFolders", JSON.stringify([...openFolders])); } catch { /* private mode */ }
}
// Open every folder on the way to an exam (e.g. when it is opened from the homework list).
function revealExam(id) {
  const x = state.exams.find((e) => e.id === id);
  if (!x || !x.folder) return;
  const parts = x.folder.split("/");
  for (let i = 1; i <= parts.length; i++) setFolderOpen(parts.slice(0, i).join("/"), true);
}

// ---------------------------------------------------------------- exam view
async function openExam(id, scrollToLabel) {
  if (state.exam && state.exam.id === id) {
    if (scrollToLabel) scrollToExercise(scrollToLabel);
    return;
  }
  try {
    $("examTitle").textContent = "Loading…";
    const exam = await api("GET", `/api/exams/${id}`);
    setExam(exam);
    renderPages();
    if (scrollToLabel) setTimeout(() => scrollToExercise(scrollToLabel), 300);
    // its status may have changed from "new"
    const row = state.exams.find((x) => x.id === id);
    if (row) {
      row.status = exam.edited ? "edited" : exam.needs_check ? "check" : "ok";
      row.labels = exam.exercises.map((e) => e.label);
    }
    revealExam(id);
    renderLibrary();
  } catch (e) {
    $("examTitle").textContent = "Could not open this exam";
    toast(e.message, 5000);
  }
}

function setExam(exam) {
  state.exam = exam;
  state.selected = null;
  $("examTitle").textContent = exam.title;
  $("examSub").textContent = `${exam.exercises.length} exercises · ${exam.pages.length} page${exam.pages.length > 1 ? "s" : ""}` +
    (exam.edited ? " · corrected by hand" : "");
  $("tools").hidden = false;
  const w = $("warnings");
  if (exam.warnings && exam.warnings.length) {
    w.replaceChildren(el("b", {}, "Please check this split: "), exam.warnings.join(" · "));
    w.hidden = false;
  } else w.hidden = true;
  // keep thumbnails in the basket fresh
  let changed = false;
  for (const b of state.basket) if (b.exam_id === exam.id && b.rev !== exam.rev) { b.rev = exam.rev; changed = true; }
  if (changed) { saveBasket(); renderBasket(); }
  updateHint();
}

function renderPages() {
  const wrap = $("pages");
  wrap.replaceChildren();
  state.exam.pages.forEach((p, i) => {
    const img = el("img", { src: `/api/exams/${state.exam.id}/page/${i}.png`, alt: `Page ${i + 1}`, draggable: "false" });
    const overlay = el("div", { class: "overlay", "data-page": i });
    overlay.addEventListener("pointerdown", (e) => onOverlayDown(e, i));
    const page = el("div", { class: "page", style: `aspect-ratio: ${p.w} / ${p.h}` }, img, overlay);
    wrap.append(page);
  });
  wrap.classList.toggle("editing", state.editing);
  renderBoxes();
}

function sortedExercises() {
  return [...state.exam.exercises].sort((a, b) => {
    const pa = a.pieces[0], pb = b.pieces[0];
    return pa.page - pb.page || pa.y0 - pb.y0;
  });
}

function renderBoxes() {
  if (!state.exam) return;
  const overlays = document.querySelectorAll(".overlay");
  overlays.forEach((o) => o.replaceChildren());
  const add = (piece, kind, key, idx, chipText, pickText) => {
    const ov = overlays[piece.page];
    if (!ov) return;
    const picked = kind === "ex" && basketIndex(state.exam.id, key) >= 0;
    const given = kind === "ex" ? givenInfo(state.exam.id, key) : null;
    const sel = state.selected && state.selected.kind === kind && state.selected.key === key && state.selected.idx === idx;
    const box = el("div", { class: `box ${kind === "stem" ? "stem" : ""} ${picked ? "picked" : ""} ${given ? "given" : ""} ${sel ? "selected" : ""}` });
    box.dataset.kind = kind; box.dataset.key = key; box.dataset.idx = idx;
    position(box, piece);
    const row1 = el("span", { class: "row1" }, chipText);
    const givenNote = given
      ? el("span", { class: "given-note" }, `Given ${fmtDate(given.last)}${given.times > 1 ? ` ·${given.times}×` : ""}`)
      : null;
    const chip = el("div", { class: "chip" }, row1, givenNote, pickText ? el("span", { class: "pick" }, pickText) : null);
    if (state.editing) {
      chip.title = "Double-click to rename";
      chip.addEventListener("dblclick", (e) => { e.stopPropagation(); renameBox(kind, key); });
      row1.append(el("button", { class: "del", title: "Delete this box", "aria-label": "Delete box",
        onpointerdown: (e) => e.stopPropagation(),
        onclick: (e) => { e.stopPropagation(); deletePiece(kind, key, idx); } }, "×"));
      for (const h of ["n", "s", "e", "w", "nw", "ne", "sw", "se"]) {
        const hd = el("div", { class: "handle", "data-h": h });
        hd.addEventListener("pointerdown", (e) => startDrag(e, kind, key, idx, h));
        box.append(hd);
      }
      box.addEventListener("pointerdown", (e) => startDrag(e, kind, key, idx, "move"));
    } else if (kind === "ex") {
      box.title = (given ? `Already given to ${currentStudentName()} on ${fmtDate(given.last)}. ` : "") +
                  (picked ? "Click to remove from homework" : "Click to add to homework");
      box.addEventListener("click", () => toggleBasket(key));
    } else {
      box.title = `Shared text of Subiectul ${key}: exported above each of its exercises`;
    }
    box.append(chip);
    ov.append(box);
  };
  for (const ex of state.exam.exercises) {
    const n = basketIndex(state.exam.id, ex.label);
    ex.pieces.forEach((p, i) => {
      const more = ex.pieces.length > 1 ? ` ${i + 1}/${ex.pieces.length}` : "";
      add(p, "ex", ex.label, i, ex.label + more, n >= 0 ? `✓ ex${n + 1}` : null);
    });
  }
  for (const [sec, pieces] of Object.entries(state.exam.stems || {})) {
    pieces.forEach((p, i) => add(p, "stem", sec, i, "Stem"));
  }
}

function position(node, p) {
  const pg = state.exam.pages[p.page];
  node.style.left = (p.x0 / pg.w) * 100 + "%";
  node.style.top = (p.y0 / pg.h) * 100 + "%";
  node.style.width = ((p.x1 - p.x0) / pg.w) * 100 + "%";
  node.style.height = ((p.y1 - p.y0) / pg.h) * 100 + "%";
}

function scrollToExercise(label) {
  const box = document.querySelector(`.box[data-kind="ex"][data-key="${CSS.escape(label)}"]`);
  if (box) box.scrollIntoView({ behavior: "smooth", block: "center" });
}

function updateHint() {
  const h = $("hint");
  if (!state.exam) { h.hidden = true; return; }
  if (state.drawing) h.textContent = "Drag on the page to draw a new box. Press Esc to cancel.";
  else if (state.editing) h.textContent = "Drag a box to move it, drag its handles to resize it. Double-click a label to rename. Changes are saved automatically.";
  else { h.hidden = true; return; }
  h.hidden = false;
}

// ---------------------------------------------------------------- editing
function pieceRef(kind, key, idx) {
  if (kind === "stem") return state.exam.stems[key][idx];
  return state.exam.exercises.find((e) => e.label === key).pieces[idx];
}

function startDrag(e, kind, key, idx, handle) {
  if (!state.editing || e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  state.selected = { kind, key, idx };
  document.querySelectorAll(".box.selected").forEach((b) => b.classList.remove("selected"));
  const box = e.target.closest(".box");
  box.classList.add("selected");
  const piece = pieceRef(kind, key, idx);
  const pg = state.exam.pages[piece.page];
  const rect = box.parentElement.getBoundingClientRect();
  const k = pg.w / rect.width; // page units per screen pixel
  const start = { ...piece }, sx = e.clientX, sy = e.clientY;
  const MIN = 6;
  const clampX = (v) => Math.max(0, Math.min(pg.w, v));
  const clampY = (v) => Math.max(0, Math.min(pg.h, v));
  const move = (ev) => {
    const dx = (ev.clientX - sx) * k, dy = (ev.clientY - sy) * k;
    if (handle === "move") {
      const w = start.x1 - start.x0, h = start.y1 - start.y0;
      piece.x0 = Math.max(0, Math.min(pg.w - w, start.x0 + dx)); piece.x1 = piece.x0 + w;
      piece.y0 = Math.max(0, Math.min(pg.h - h, start.y0 + dy)); piece.y1 = piece.y0 + h;
    } else {
      if (handle.includes("n")) piece.y0 = Math.min(clampY(start.y0 + dy), piece.y1 - MIN);
      if (handle.includes("s")) piece.y1 = Math.max(clampY(start.y1 + dy), piece.y0 + MIN);
      if (handle.includes("w")) piece.x0 = Math.min(clampX(start.x0 + dx), piece.x1 - MIN);
      if (handle.includes("e")) piece.x1 = Math.max(clampX(start.x1 + dx), piece.x0 + MIN);
    }
    position(box, piece);
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    if (JSON.stringify(start) !== JSON.stringify(piece)) save();
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
}

function onOverlayDown(e, pageNo) {
  if (!state.drawing || e.button !== 0 || e.target !== e.currentTarget) return;
  e.preventDefault();
  const ov = e.currentTarget;
  const rect = ov.getBoundingClientRect();
  const pg = state.exam.pages[pageNo];
  const k = pg.w / rect.width;
  const x0 = (e.clientX - rect.left) * k, y0 = (e.clientY - rect.top) * k;
  const draft = el("div", { class: "draft" });
  ov.append(draft);
  let piece = { page: pageNo, x0, y0, x1: x0, y1: y0 };
  const norm = () => ({ page: pageNo, x0: Math.min(piece.x0, piece.x1), x1: Math.max(piece.x0, piece.x1),
                        y0: Math.min(piece.y0, piece.y1), y1: Math.max(piece.y0, piece.y1) });
  const move = (ev) => {
    piece.x1 = Math.max(0, Math.min(pg.w, (ev.clientX - rect.left) * k));
    piece.y1 = Math.max(0, Math.min(pg.h, (ev.clientY - rect.top) * k));
    position(draft, norm());
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    draft.remove();
    const p = norm();
    if (p.x1 - p.x0 < 10 || p.y1 - p.y0 < 6) return;
    // default: full content width, like the automatic boxes
    const label = askLabel("Name of this exercise (e.g. II.1). Use an existing name to add this box to that exercise:", suggestLabel());
    if (!label) return;
    const ex = state.exam.exercises.find((x) => x.label === label);
    if (ex) ex.pieces.push(p);
    else state.exam.exercises.push({ label, stem: null, pieces: [p] });
    setDrawing(false);
    save();
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
}

function suggestLabel() {
  const labels = new Set(state.exam.exercises.map((e) => e.label));
  for (const s of ["I", "II", "III", "IV"]) for (let n = 1; n <= 9; n++) {
    if (!labels.has(`${s}.${n}`)) return `${s}.${n}`;
  }
  return "";
}

function askLabel(msg, def) {
  const v = (prompt(msg, def) || "").trim();
  if (!v) return null;
  if (/[\/\\?#%]/.test(v)) { toast("Please don't use / \\ ? # % in names."); return null; }
  return v.slice(0, 20);
}

function renameBox(kind, key) {
  if (kind === "stem") { toast("Stems are named after their section."); return; }
  const v = askLabel("New name for this exercise:", key);
  if (!v || v === key) return;
  if (state.exam.exercises.some((e) => e.label === v)) { toast(`There is already an exercise called ${v}.`); return; }
  state.exam.exercises.find((e) => e.label === key).label = v;
  const i = basketIndex(state.exam.id, key);
  if (i >= 0) { state.basket[i].label = v; saveBasket(); }
  save();
}

function deletePiece(kind, key, idx) {
  if (kind === "stem") {
    const arr = state.exam.stems[key];
    arr.splice(idx, 1);
    if (!arr.length) {
      delete state.exam.stems[key];
      state.exam.exercises.forEach((e) => { if (e.stem === key) e.stem = null; });
    }
  } else {
    const ex = state.exam.exercises.find((e) => e.label === key);
    ex.pieces.splice(idx, 1);
    if (!ex.pieces.length) {
      state.exam.exercises = state.exam.exercises.filter((e) => e !== ex);
      const i = basketIndex(state.exam.id, key);
      if (i >= 0) { state.basket.splice(i, 1); saveBasket(); renderBasket(); }
    }
  }
  state.selected = null;
  save();
}

let saveTimer = null;
function save() {
  renderBoxes();
  clearTimeout(saveTimer);
  const exam = state.exam;
  saveTimer = setTimeout(async () => {
    try {
      const fresh = await api("PUT", `/api/exams/${exam.id}`, { exercises: exam.exercises, stems: exam.stems || {} });
      if (state.exam && state.exam.id === fresh.id) {
        // keep local objects (a drag may be in progress); refresh metadata only
        state.exam.rev = fresh.rev; state.exam.edited = true; state.exam.warnings = []; state.exam.needs_check = false;
        setExam(state.exam);
      }
      const row = state.exams.find((x) => x.id === exam.id);
      if (row) { row.status = "edited"; row.labels = fresh.exercises.map((e) => e.label); renderLibrary(); }
    } catch (e) {
      toast("Could not save: " + e.message, 5000);
    }
  }, 350);
}

function setEditing(on) {
  state.editing = on;
  state.selected = null;
  if (!on) setDrawing(false);
  $("editToggle").textContent = on ? "Done editing" : "Edit boxes";
  $("editToggle").classList.toggle("active", on);
  $("addBox").hidden = !on;
  $("resetSplit").hidden = !on;
  $("pages").classList.toggle("editing", on);
  renderBoxes();
  updateHint();
}

function setDrawing(on) {
  state.drawing = on;
  document.querySelectorAll(".overlay").forEach((o) => o.classList.toggle("drawing", on));
  $("addBox").classList.toggle("active", on);
  updateHint();
}

// ---------------------------------------------------------------- export
function defaultFileName() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  const who = currentStudentName().replace(/[\\/:*?"<>|]+/g, "").trim().replace(/\s+/g, "_");
  return `Tema_${who ? who + "_" : ""}${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}.pdf`;
}

function joinPath(parent, name) {
  if (!parent) return name;
  return parent.replace(/[\\/]+$/, "") + "\\" + name;
}

function openExport() {
  if (!state.studentId) { toast("Choose who this homework is for first."); return; }
  $("exportError").hidden = true;
  const n = state.basket.length;
  const again = state.basket.filter((b) => givenInfo(b.exam_id, b.label)).length;
  $("exportSummary").replaceChildren(
    "For ", el("b", {}, currentStudentName()), `: ${n} exercise${n > 1 ? "s" : ""} in one PDF, as Exercițiul 1, 2, … in the order of the list.`,
    again ? el("span", { class: "given-tag", style: "display:block;margin-top:4px" },
      `${again} of them ${again > 1 ? "were" : "was"} already given to this student before.`) : "");
  $("exportFile").value = joinPath(state.settings.export_parent, defaultFileName());
  $("exportDlg").showModal();
}

async function doExport(overwrite = false) {
  const btn = $("exportGo");
  btn.disabled = true; btn.textContent = "Creating…";
  $("exportError").hidden = true;
  try {
    const file = $("exportFile").value.trim();
    const res = await api("POST", "/api/export", {
      file, overwrite, title: $("exportTitle").value, student_id: state.studentId,
      items: state.basket.map((b) => ({ exam_id: b.exam_id, label: b.label })),
    });
    $("exportDlg").close();
    state.settings.export_parent = res.file.replace(/[\\/][^\\/]+$/, "");
    toast(`Saved for ${currentStudentName()}: ${res.file}`, 5000);
    await Promise.all([loadGiven(), loadStudents()]);
  } catch (e) {
    if (e.status === 409 && e.message.startsWith("exists:")) {
      if (confirm(`${e.message.slice(7)} already exists.\nReplace it?`)) return doExport(true);
    } else {
      $("exportError").textContent = e.message;
      $("exportError").hidden = false;
    }
  } finally {
    btn.disabled = false; btn.textContent = "Create PDF";
  }
}

// mode "folder" picks a folder, mode "save" picks a file name to save to
async function browse(inputId, mode = "folder") {
  try {
    const cur = $(inputId).value.trim();
    const res = await api("POST", "/api/browse", { mode, initial: cur });
    if (res.path) $(inputId).value = res.path.replaceAll("/", "\\");
  } catch (e) {
    toast(e.message, 4000);
  }
}

// ---------------------------------------------------------------- students dialog
function openStudents() {
  $("studentsError").hidden = true;
  showStudentList();
  $("studentsDlg").showModal();
  $("newStudent").focus();
}

function studentsError(msg) {
  $("studentsError").textContent = msg;
  $("studentsError").hidden = !msg;
}

function showStudentList() {
  $("studentsTitle").textContent = "Students";
  $("studentsMain").hidden = false;
  $("historyView").hidden = true;
  const ul = $("studentsList");
  ul.replaceChildren();
  if (!state.students.length) {
    ul.append(el("li", { class: "empty-note" }, "No students yet. Type a name above and press Add."));
    return;
  }
  for (const s of state.students) {
    const meta = s.homework_count
      ? `${s.homework_count} homework${s.homework_count > 1 ? "s" : ""} · last ${fmtDate(s.last_homework)}`
      : "no homework yet";
    ul.append(el("li", {},
      el("div", { class: "sname" }, s.name, el("div", { class: "smeta" }, meta)),
      el("button", { class: "btn small-btn", onclick: () => { selectStudent(s.id); $("studentsDlg").close(); } },
        state.studentId === s.id ? "Selected" : "Select"),
      el("button", { class: "btn small-btn", onclick: () => showHistory(s) }, "History"),
      el("button", { class: "btn small-btn", onclick: () => renameStudent(s) }, "Rename"),
      el("button", { class: "btn small-btn danger", onclick: () => deleteStudent(s) }, "Delete")));
  }
}

async function addStudent(e) {
  e.preventDefault();
  const name = $("newStudent").value.trim();
  if (!name) return;
  try {
    const s = await api("POST", "/api/students", { name });
    $("newStudent").value = "";
    studentsError("");
    await loadStudents();
    if (!state.studentId) await selectStudent(s.id);   // first student: select it right away
    showStudentList();
  } catch (err) { studentsError(err.message); }
}

async function renameStudent(s) {
  const name = (prompt("New name:", s.name) || "").trim();
  if (!name || name === s.name) return;
  try {
    await api("PUT", `/api/students/${s.id}`, { name });
    studentsError("");
    await loadStudents();
    showStudentList();
    renderBasket();
  } catch (err) { studentsError(err.message); }
}

async function deleteStudent(s) {
  const n = s.homework_count;
  if (!confirm(`Delete ${s.name}${n ? ` and the history of ${n} homework${n > 1 ? "s" : ""}` : ""}?\n` +
               "This cannot be undone. Exported PDF files are not deleted.")) return;
  try {
    await api("DELETE", `/api/students/${s.id}`);
    await loadStudents();
    await loadGiven();
    showStudentList();
  } catch (err) { studentsError(err.message); }
}

async function showHistory(s) {
  $("studentsTitle").textContent = `Homework given to ${s.name}`;
  $("studentsMain").hidden = true;
  $("historyView").hidden = false;
  const ul = $("historyList");
  ul.replaceChildren(el("li", { class: "empty-note" }, "Loading…"));
  let history;
  try {
    history = (await api("GET", `/api/students/${s.id}/history`)).history;
  } catch (err) {
    ul.replaceChildren(el("li", { class: "empty-note" }, err.message));
    return;
  }
  ul.replaceChildren();
  if (!history.length) {
    ul.append(el("li", { class: "empty-note" }, "No homework yet."));
    return;
  }
  for (const h of history) {
    const time = h.created.split("T")[1] ? h.created.split("T")[1].slice(0, 5) : "";
    ul.append(el("li", {},
      el("div", { class: "hmain" },
        el("div", { class: "htitle" }, `${fmtDate(h.created)} ${time}`, h.title ? ` — ${h.title}` : ""),
        el("div", { class: "hitems" }, h.items.map((it, i) => `${i + 1}. ${it.exam} ${it.label}`).join("  ·  ")),
        h.file ? el("div", { class: "hfile" }, h.file) : null),
      el("button", { class: "btn small-btn danger", title: "Remove this homework from the history",
        onclick: async () => {
          if (!confirm(`Remove the homework of ${fmtDate(h.created)} from ${s.name}'s history?\n` +
                       "Its exercises will no longer be marked as given. The PDF file is not deleted.")) return;
          try {
            await api("DELETE", `/api/assignments/${h.id}`);
            await Promise.all([loadStudents(), s.id === state.studentId ? loadGiven() : null]);
            const fresh = state.students.find((x) => x.id === s.id);
            showHistory(fresh || s);
          } catch (err) { toast(err.message, 4000); }
        } }, "Delete")));
  }
}

// ---------------------------------------------------------------- wiring
function wire() {
  $("hideDone").checked = loadHideDone();
  $("hideDone").addEventListener("change", (e) => { saveHideDone(e.target.checked); renderLibrary(); });
  $("studentSelect").addEventListener("change", (e) => selectStudent(Number(e.target.value) || null));
  $("manageStudents").addEventListener("click", openStudents);
  $("studentsClose").addEventListener("click", () => $("studentsDlg").close());
  $("addStudentForm").addEventListener("submit", addStudent);
  $("historyBack").addEventListener("click", showStudentList);

  $("filter").addEventListener("input", renderLibrary);
  $("refresh").addEventListener("click", loadLibrary);
  $("editToggle").addEventListener("click", () => setEditing(!state.editing));
  $("addBox").addEventListener("click", () => setDrawing(!state.drawing));
  $("resetSplit").addEventListener("click", async () => {
    if (!confirm("Throw away your corrections for this exam and split it again automatically?")) return;
    try {
      const exam = await api("POST", `/api/exams/${state.exam.id}/reset`);
      setExam(exam); renderPages();
      const row = state.exams.find((x) => x.id === exam.id);
      if (row) {
        row.status = exam.needs_check ? "check" : "ok";
        row.labels = exam.exercises.map((e) => e.label);
        renderLibrary();
      }
    } catch (e) { toast(e.message, 4000); }
  });
  $("clearBasket").addEventListener("click", () => {
    if (!confirm("Remove all exercises from the homework list?")) return;
    state.basket = []; saveBasket(); renderBasket(); renderBoxes();
  });
  $("exportBtn").addEventListener("click", openExport);
  $("exportForm").addEventListener("submit", (e) => { e.preventDefault(); doExport(); });
  $("exportCancel").addEventListener("click", () => $("exportDlg").close());
  $("browseBtn").addEventListener("click", () => browse("exportFile", "save"));

  $("changeLib").addEventListener("click", () => {
    $("libFolder").value = state.settings.library_dir;
    $("libError").hidden = true;
    $("libDlg").showModal();
  });
  $("libBrowse").addEventListener("click", () => browse("libFolder"));
  $("libCancel").addEventListener("click", () => $("libDlg").close());
  $("libForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("POST", "/api/settings", { library_dir: $("libFolder").value.trim() });
      state.settings.library_dir = res.library_dir;
      $("libDlg").close();
      state.exam = null;
      $("pages").replaceChildren(); $("tools").hidden = true; $("warnings").hidden = true;
      $("examTitle").textContent = "Choose an exam on the left"; $("examSub").textContent = "";
      loadLibrary();
    } catch (err) {
      $("libError").textContent = err.message; $("libError").hidden = false;
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.target.matches("input, select, textarea")) return;
    if (e.key === "Escape" && state.drawing) setDrawing(false);
    if ((e.key === "Delete" || e.key === "Backspace") && state.editing && state.selected) {
      const s = state.selected;
      deletePiece(s.kind, s.key, s.idx);
    }
  });
}

async function init() {
  wire();
  renderBasket();
  try { state.settings = await api("GET", "/api/settings"); } catch { /* shown by loadLibrary */ }
  await loadStudents();
  await loadLibrary();
  await loadGiven();
}

init();
