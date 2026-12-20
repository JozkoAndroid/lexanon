/* Lexanon window. Talks to Python through pywebview's js_api in the app; over POST /api/<name> only in the
   test harness (devserver.py), which is the one case where the page is served over http. */
"use strict";

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// dev harness only: page served over http by the test server, outside WebView2 (the app loads it from file://)
const DEV = (location.protocol === "http:" || location.protocol === "https:") && !(window.chrome && window.chrome.webview);
const SVGNS = "http://www.w3.org/2000/svg";
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  setAttrs(e, attrs);
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}
function sv(tag, attrs, text) {
  const e = document.createElementNS(SVGNS, tag);
  setAttrs(e, attrs);
  if (text !== undefined) e.textContent = text;
  return e;
}
function setAttrs(e, attrs) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.setAttribute("class", v);
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
}
/** Slovak plural: 1 súbor, 2-4 súbory, 5+ súborov */
const pl = (n, one, few, many) => (n === 1 ? one : n >= 2 && n <= 4 ? few : many);
const fold = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();

/* ------------------------------------------------------------------ bridge */

const ready = DEV
  ? Promise.resolve()
  : new Promise((res) => {
      if (window.pywebview && window.pywebview.api) return res();
      window.addEventListener("pywebviewready", () => res(), { once: true });
    });

const api = new Proxy({}, {
  get: (_, name) => async (...args) => {
    await ready;
    if (DEV) {
      const r = await fetch("/api/" + name, { method: "POST", headers: { "Content-Type": "application/json" },
                                               body: JSON.stringify(args) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.__error__ || "HTTP " + r.status);
      return j;
    }
    return window.pywebview.api[name](...args);
  },
});

async function waitJob(tick) {
  for (;;) {
    const st = await api.status();
    if (tick) tick(st);
    if (st.state === "done") return st;
    if (st.state === "error") throw new Error(st.error || "Neznáma chyba.");
    if (st.state === "idle") throw new Error("Operácia sa prerušila. Skúste to znova.");
    await sleep(250);
  }
}

/* ------------------------------------------------------------------ state */

const S = {
  info: null,
  picked: [],          // {path?, file?, name, size, error}
  rev: null,           // api.review()
  fileIdx: 0,
  mode: "original",
  screen: "start",
  back: "start",
  saved: false,
  busy: false,
  renderTok: 0,
  imgCache: new Map(), // "doc:pno" -> {src, w, h}
  lastDrop: [],
  dropTimer: 0,
  outDir: "",
};

const SCREENS = { start: "scrStart", work: "scrWork", review: "scrReview", done: "scrDone", restore: "scrRestore" };
const FOCUS = { start: "startTitle", work: "workTitle", review: "reviewTitle", done: "doneTitle", restore: "restTitle" };

function show(name) {
  for (const [k, id] of Object.entries(SCREENS)) $(id).hidden = k !== name;
  S.screen = name;
  $("viewSeg").hidden = name !== "review";
  $("hdrFile").hidden = !(S.rev && (name === "review" || name === "done"));
  $("btnRestore").disabled = name === "work";
  $("btnSettings").disabled = name === "work";
  const f = $(FOCUS[name]);
  if (f) { f.setAttribute("tabindex", "-1"); f.focus({ preventScroll: true }); }
}

let toastTimer = 0;
function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 4200);
}

function confirmDlg(title, text, yes) {
  return new Promise((res) => {
    const d = $("dlgConfirm");
    $("cfTitle").textContent = title;
    $("cfText").textContent = text;
    $("cfYes").textContent = yes;
    d.returnValue = "";
    d.addEventListener("close", () => res(d.returnValue === "yes"), { once: true });
    d.showModal();
    $("cfNo").focus();
  });
}

/* ------------------------------------------------------------------ start: choosing files */

const KIND = { ".pdf": "PDF", ".docx": "Word" };
const extOf = (n) => (n.match(/\.[^.]+$/) || [""])[0].toLowerCase();
const kindOf = (n) => KIND[extOf(n)] || (extOf(n) === ".doc" ? "Word" : "Obrázok");

function fmtSize(b) {
  if (b < 1048576) return Math.max(1, Math.round(b / 1024)) + "\u00a0kB";
  return (b / 1048576).toFixed(1).replace(".", ",") + "\u00a0MB";
}

function localError(name, size) {   // same rules as Api.describe_paths, for files that arrive without a path
  if (!S.info) return "Lexanon sa nespustil správne. Zatvorte ho a spustite znova.";
  const ext = extOf(name);
  if (ext === ".doc") return "Starý formát .doc: otvorte ho vo Worde a uložte ako .docx.";
  if (!(S.info?.formats || []).includes(ext)) return "Tento formát Lexanon nespracuje.";
  if (size > 300e6) return "Súbor je väčší ako 300 MB.";
  return "";
}

function addPicked(list) {
  for (const f of list) {
    const key = f.path || f.name + "|" + f.size;
    if (S.picked.some((p) => (p.path || p.name + "|" + p.size) === key)) continue;
    S.picked.push(f);
  }
  if (S.info) setStartErr("");   // keep a start-up error visible
  renderPicked();
}
const addFiles = (files) => addPicked(files.map((f) => ({ name: f.name, size: f.size, file: f,
                                                          error: localError(f.name, f.size) })));

function renderPicked() {
  $("picked").replaceChildren(...S.picked.map((f, i) => h("li", { class: f.error ? "has-err" : null },
    h("span", { class: "kind", text: kindOf(f.name) }),
    h("span", { class: "nm", text: f.name, title: f.path || f.name }),
    h("span", { class: "sz", text: f.error ? "" : fmtSize(f.size) }),
    h("button", { type: "button", class: "icon-btn", "aria-label": "Odstrániť " + f.name,
                  onclick: () => { S.picked.splice(i, 1); renderPicked(); } },
      h("span", { "aria-hidden": "true", text: "\u00d7" })),
    f.error ? h("span", { class: "bad", text: f.error }) : null)));
  const ok = S.picked.filter((f) => !f.error).length;
  $("btnStart").disabled = ok === 0;
  $("btnStart").textContent = ok > 1 ? `Anonymizovať ${ok} ${pl(ok, "súbor", "súbory", "súborov")}` : "Anonymizovať";
}

function setStartErr(msg) {
  $("startErr").textContent = msg;
  $("startErr").hidden = !msg;
}

function fileToB64(file) {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",")[1] || "");
    r.onerror = () => rej(r.error);
    r.readAsDataURL(file);
  });
}

async function pickFiles() {
  if (DEV) return $("fileInput").click();
  const paths = await api.pick_files();
  if (paths.length) addPicked(await api.describe_paths(paths));
}

function setupDrop() {
  const drop = $("drop");
  const over = (e) => {
    e.preventDefault();
    if (S.screen === "start") drop.classList.add("over");
  };
  document.addEventListener("dragenter", over);
  document.addEventListener("dragover", over);
  document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) drop.classList.remove("over"); });
  document.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    if (S.screen !== "start") return toast("Nové súbory pridáte na úvodnej obrazovke (Zavrieť túto vec).");
    const files = [...((e.dataTransfer && e.dataTransfer.files) || [])];
    if (!files.length) return;
    if (DEV) return addFiles(files);
    // the app gets full paths from Python (lx.droppedPaths); if that never arrives, read the files here
    S.lastDrop = files;
    clearTimeout(S.dropTimer);
    S.dropTimer = setTimeout(() => addFiles(files), 1500);
  });
}

window.lx = {
  async droppedPaths(paths, missing) {
    clearTimeout(S.dropTimer);
    if (S.screen !== "start") return;
    if (paths.length) addPicked(await api.describe_paths(paths));
    const extra = S.lastDrop.filter((f) => missing.includes(f.name));
    if (extra.length) addFiles(extra);
  },
};

async function startCase() {
  const todo = S.picked.filter((f) => !f.error);
  if (!todo.length) return;
  setStartErr("");
  $("btnStart").disabled = true;
  let files;
  try {
    files = await Promise.all(todo.map(async (f) => (f.path ? { path: f.path } : { name: f.name, data: await fileToB64(f.file) })));
  } catch {
    renderPicked();
    return setStartErr("Súbor sa nepodarilo načítať. Je ešte na svojom mieste?");
  }
  const r = await api.start(files, $("names").value);
  if (!r.ok) { renderPicked(); return setStartErr(r.error); }
  setWork("Spracúvam", "Pripravujem", 0, "Skeny a fotky trvajú dlhšie: text sa rozpoznáva priamo v tomto počítači.");
  show("work");
  try {
    await waitJob((st) => setWork(null, st.msg, st.frac));
  } catch (ex) {
    show("start");
    renderPicked();
    return setStartErr(ex.message);
  }
  S.saved = false;
  S.imgCache.clear();
  S.rev = await api.review();
  S.fileIdx = Math.max(0, S.rev.files.findIndex((f) => !f.error));
  setMode("original");
  renderReview();
  show("review");
}

function setWork(title, msg, frac, hint) {
  if (title) $("workTitle").textContent = title;
  if (hint) $("workHint").textContent = hint;
  $("workMsg").textContent = msg || "";
  const p = Math.round((frac || 0) * 100);
  $("progFill").style.width = p + "%";
  $("progPct").textContent = p + "\u00a0%";
  $("prog").setAttribute("aria-valuenow", String(p));
}

/* ------------------------------------------------------------------ review */

const curFile = () => S.rev.files[S.fileIdx];

function renderReview() {
  renderPanel();
  renderTabs();
  renderFile();
}

function setMode(m) {
  S.mode = m;
  $("pages").dataset.mode = m;
  for (const b of $("viewSeg").querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.mode === m));
}

function renderHeader() {
  const f = curFile();
  $("hdrName").textContent = f.name;
  const bits = [f.kindName || "Súbor nejde otvoriť"];
  if (f.kind === "pdf") bits.push(`${f.pages} ${pl(f.pages, "strana", "strany", "strán")}`);
  if (!f.error) bits.push(`${f.count} ${pl(f.count, "údaj", "údaje", "údajov")}`);
  $("hdrMeta").textContent = bits.join(" \u00b7 ");
}

function renderTabs() {
  const fs = S.rev.files;
  $("tabs").hidden = fs.length < 2;
  $("tabs").replaceChildren(...fs.map((f, i) => h("button", {
    type: "button", "aria-current": String(i === S.fileIdx),
    onclick: () => { if (i !== S.fileIdx) { S.fileIdx = i; renderTabs(); renderFile(); $("viewer").scrollTop = 0; } },
  },
    h("span", { class: "n", text: f.name }),
    f.error ? h("span", { class: "x", text: "chyba" })
            : h("span", { class: "cnt", text: String(f.count), title: `${f.count} ${pl(f.count, "údaj", "údaje", "údajov")}` }))));
}

function renderWarnings(f) {
  const w = $("warn");
  const list = f.error ? [f.error] : f.warnings;
  w.className = "warn" + (f.error ? " error" : "");
  w.replaceChildren(...list.map((t) => h("p", { text: t })));
  w.hidden = !list.length;
}

let observer = null;
function pageObserver() {
  if (observer) observer.disconnect();
  observer = new IntersectionObserver((entries) => {
    for (const en of entries) if (en.isIntersecting) { observer.unobserve(en.target); loadPageImage(en.target); }
  }, { root: $("viewer"), rootMargin: "900px 0px" });
  return observer;
}

async function renderFile() {
  const tok = ++S.renderTok;
  const f = curFile();
  renderHeader();
  renderWarnings(f);
  updateSaveNote();
  const pages = $("pages");
  pages.replaceChildren();
  if (f.error) return;
  pages.append(h("p", { class: "hint", text: "Načítavam náhľad" }));
  try {
    if (f.kind === "docx") {
      const blocks = await api.blocks(f.doc);
      if (tok !== S.renderTok) return;
      pages.replaceChildren(renderBlocks(blocks));
    } else {
      const [sizes, boxes] = await Promise.all([api.page_sizes(f.doc), api.doc_boxes(f.doc)]);
      if (tok !== S.renderTok) return;
      const obs = pageObserver();
      const els = [];
      sizes.forEach((sz, pno) => {
        const wrap = h("div", { class: "pg", style: `aspect-ratio:${sz.w}/${sz.h}`, "data-doc": f.doc, "data-pno": pno },
          h("div", { class: "ph-load", text: "Načítavam stranu" }),
          overlay(sz.w, sz.h, boxes.filter((b) => b.page === pno)));
        els.push(wrap);
        if (sizes.length > 1) els.push(h("p", { class: "pg-n", text: `Strana ${pno + 1} z ${sizes.length}` }));
        obs.observe(wrap);
      });
      pages.replaceChildren(...els);
    }
  } catch (ex) {
    if (tok === S.renderTok) pages.replaceChildren(h("p", { class: "err", text: "Náhľad sa nepodarilo zobraziť. " + ex.message }));
  }
}

async function loadPageImage(wrap) {
  const doc = Number(wrap.dataset.doc), pno = Number(wrap.dataset.pno);
  const key = doc + ":" + pno;
  try {
    let im = S.imgCache.get(key);
    if (!im) {
      im = await api.page(doc, pno);
      if (im.error) throw new Error(im.error);
      S.imgCache.set(key, im);
      if (S.imgCache.size > 24) S.imgCache.delete(S.imgCache.keys().next().value);   // keep memory bounded
    }
    if (!wrap.isConnected) return;
    const img = h("img", { src: im.src, alt: `Náhľad strany ${pno + 1}`, width: Math.round(im.w), height: Math.round(im.h), decoding: "async" });
    wrap.querySelector(".ph-load")?.remove();
    wrap.prepend(img);
  } catch {
    const ph = wrap.querySelector(".ph-load");
    if (ph) ph.textContent = "Stranu sa nepodarilo zobraziť.";
  }
}

/* boxes over a page picture, in page units (PDF points or photo pixels) */
function overlay(w, hgt, boxes) {
  const svg = sv("svg", { viewBox: `0 0 ${w} ${hgt}`, preserveAspectRatio: "none", "aria-hidden": "true" });
  for (const b of boxes) svg.append(boxEl(b));
  return svg;
}

function boxEl(b) {
  const a = sv("a", { href: `#v${b.vid}`, tabindex: "-1", class: "bx" + (b.check ? " check" : "") + (b.enabled ? "" : " off"),
                      "data-vid": b.vid, "data-g": b.group });
  a.append(sv("title", {}, b.label));
  a.append(sv("rect", { class: "f", x: b.x, y: b.y, width: b.w, height: b.h }));
  const t = Math.max(b.h * 0.1, 0.8);
  a.append(sv("rect", { class: "ul", x: b.x, y: b.y + b.h - t, width: b.w, height: t }));
  if (b.first) {
    const fs = Math.max(1, Math.min(b.h * 0.72, b.w / (0.6 * b.label.length + 0.3)));
    a.append(sv("text", { x: b.x + Math.min(b.h * 0.15, b.w * 0.05), y: b.y + b.h / 2, "font-size": fs,
                          "dominant-baseline": "central" }, b.label));
  }
  a.addEventListener("click", (e) => { e.preventDefault(); locateItem(b.vid); });
  return a;
}

/* a Word file as paragraphs */
function renderBlocks(blocks) {
  const doc = h("div", { class: "doc" });
  if (!blocks.length) doc.append(h("p", { class: "hint", text: "Dokument neobsahuje žiadny text." }));
  let lastTitle = "Text";       // caption only where the part of the document changes (header, table, footer...)
  for (const b of blocks) {
    if (b.type === "img") {
      doc.append(h("p", { class: "blk-t", text: b.title }));
      doc.append(h("figure", { style: `aspect-ratio:${b.w}/${b.h}` },
        h("img", { src: b.src, alt: b.title, width: b.w, height: b.h }), overlay(b.w, b.h, b.boxes)));
    } else if (b.type === "meta") {
      const lines = metaLines(b.segs);      // only properties that hold something found; the rest is noise
      if (lines.length) {
        doc.append(h("p", { class: "blk-t", text: b.title }));
        doc.append(h("div", { class: "meta" }, ...lines.map((l) => h("p", {}, segEls(l)))));
      }
    } else {
      if (b.title && b.title !== lastTitle) doc.append(h("p", { class: "blk-t", text: b.title }));
      doc.append(h("p", {}, segEls(b.segs)));
    }
    lastTitle = b.title || "Text";
  }
  return doc;
}

function metaLines(segs) {
  const lines = [[]];
  for (const sg of segs) {
    if (sg.vid !== undefined && sg.vid !== null) { lines[lines.length - 1].push(sg); continue; }
    sg.t.split("\n").forEach((part, i) => {
      if (i) lines.push([]);
      if (part) lines[lines.length - 1].push({ t: part });
    });
  }
  return lines.filter((l) => l.some((sg) => sg.vid !== undefined && sg.vid !== null));
}

function segEls(segs) {
  return segs.map((sg) => {
    if (sg.vid === undefined || sg.vid === null) return sg.t;
    return h("a", { href: `#v${sg.vid}`, tabindex: "-1", class: "e" + (sg.check ? " check" : "") + (sg.enabled ? "" : " off"),
                    "data-vid": sg.vid, "data-g": sg.group, title: sg.label,
                    onclick: (e) => { e.preventDefault(); locateItem(sg.vid); } },
      h("span", { class: "o", text: sg.t }), h("span", { class: "r", text: `[${sg.label}]` }));
  });
}

/* ------------------------------------------------------------------ panel */

function renderPanel() {
  const r = S.rev;
  const nf = r.files.filter((f) => !f.error).length;
  let sum = r.total
    ? `${r.total} ${pl(r.total, "údaj sa nahradí", "údaje sa nahradia", "údajov sa nahradí")} označením`
    : "Zatiaľ nič na nahradenie";
  if (nf > 1) sum += ` v ${nf} súboroch`;
  if (r.pending) sum += `. ${r.pending} na kontrolu.`;
  $("panelSum").textContent = sum;

  $("checks").replaceChildren(...r.checks.map((v) => h("div", { class: "checkcard", id: `c${v.id}` },
    h("p", { class: "k", text: `Skontrolujte, či anonymizovať (${v.label})` }),
    h("button", { type: "button", class: "cc-name", title: "Ukázať v dokumente", onclick: () => reveal(v),
                  onmouseenter: () => hl(v.id, true), onmouseleave: () => hl(v.id, false) }, v.display),
    h("p", { text: v.reason || "Nie je isté, či ide o osobný údaj." }),
    h("div", { class: "row" },
      h("button", { type: "button", class: "btn-acc", onclick: () => toggle(v.id, true, `cb${v.id}`) }, "Anonymizovať"),
      h("button", { type: "button", class: "btn-line", onclick: () => toggle(v.id, false, `cb${v.id}`) }, "Ponechať")))));

  $("groups").replaceChildren(...r.groups.map((g) => h("section", { class: "grp", "data-g": g.key, "aria-labelledby": `g-${g.key}` },
    h("h3", { id: `g-${g.key}` },
      h("span", {}, h("i", { "aria-hidden": "true" }), g.name),
      h("span", { text: String(g.items.length) })),
    ...g.items.map(itemEl))));

  $("empty").hidden = r.groups.length > 0;
}

function itemEl(v) {
  const sub = [h("label", { class: "lab", for: `cb${v.id}`, title: "Anonymizovať ako " + v.label, text: v.label })];
  if (v.forms.length) sub.push(" \u00b7 aj " + v.forms.map((f) => `\u201e${f}\u201c`).join(", "));
  if (v.kept) sub.push(" \u00b7 ponechané podľa nastavení");
  if (!v.count) sub.push(" \u00b7 v dokumentoch sa nenašlo");
  return h("div", { class: "item" + (v.enabled ? "" : " off"), id: `v${v.id}`,
                    onmouseenter: () => hl(v.id, true), onmouseleave: () => hl(v.id, false) },
    h("input", { type: "checkbox", id: `cb${v.id}`, checked: v.enabled, "aria-label": `Anonymizovať: ${v.display}`,
                 onchange: (e) => toggle(v.id, e.target.checked, `cb${v.id}`) }),
    h("div", { class: "t" },
      h("button", { type: "button", title: "Ukázať v dokumente", onclick: () => reveal(v),
                    onfocus: () => hl(v.id, true), onblur: () => hl(v.id, false) }, v.display),
      h("small", {}, ...sub)),
    h("span", { class: "n", text: `${v.count}\u00d7`, title: `${v.count}-krát v ${pl(v.docs.length, "súbore", "súboroch", "súboroch")}` }));
}

function hl(vid, on) {
  for (const e of document.querySelectorAll(`#pages [data-vid="${vid}"]`)) e.classList.toggle("hl", on);
}

async function reveal(v) {
  const f = curFile();
  if (!v.docs.includes(f.doc)) {
    const i = S.rev.files.findIndex((x) => v.docs.includes(x.doc));
    if (i < 0) return toast("Tento údaj sa v dokumentoch nenašiel.");
    S.fileIdx = i;
    renderTabs();
    await renderFile();
  }
  const el = document.querySelector(`#pages [data-vid="${v.id}"]`);
  if (!el) return;
  el.scrollIntoView({ block: "center", behavior: REDUCED ? "auto" : "smooth" });
  hl(v.id, true);
  setTimeout(() => hl(v.id, false), 1600);
}

function locateItem(vid) {
  const el = $(`c${vid}`) || $(`v${vid}`);
  if (!el) return;
  el.scrollIntoView({ block: "nearest", behavior: REDUCED ? "auto" : "smooth" });
  el.classList.remove("flash");
  void el.offsetWidth;
  el.classList.add("flash");
  const cb = $(`cb${vid}`);
  if (cb && !$(`c${vid}`)) cb.focus({ preventScroll: true });
}

async function toggle(vid, enabled, focusId) {
  if (S.busy) return toast("Počkajte, kým sa dokončí predchádzajúca úprava.");
  S.busy = true;
  const listTop = $("list").scrollTop;
  try {
    S.rev = await api.set_value(vid, enabled);
    S.saved = false;
    renderPanel();
    renderTabs();
    renderHeader();
    updateSaveNote();
    await refreshMarks();
  } catch (ex) {
    toast("Zmenu sa nepodarilo uložiť: " + ex.message);
  } finally {
    S.busy = false;
    $("list").scrollTop = listTop;
    const f = focusId && $(focusId);
    if (f) f.focus({ preventScroll: true });
  }
}

/* after a change, redraw the marks without reloading page pictures */
async function refreshMarks() {
  const f = curFile();
  if (f.error) return;
  const viewer = $("viewer"), top = viewer.scrollTop;
  if (f.kind === "docx") {
    const blocks = await api.blocks(f.doc);
    $("pages").replaceChildren(renderBlocks(blocks));
  } else {
    const boxes = await api.doc_boxes(f.doc);
    for (const wrap of document.querySelectorAll("#pages .pg")) {
      const pno = Number(wrap.dataset.pno);
      const old = wrap.querySelector("svg");
      const vb = old.viewBox.baseVal;
      old.replaceWith(overlay(vb.width, vb.height, boxes.filter((b) => b.page === pno)));
    }
  }
  viewer.scrollTop = top;
}

function updateSaveNote() {
  if (!S.rev) return;
  const ok = S.rev.files.filter((f) => !f.error);
  const n = ok.length;
  $("btnSave").disabled = n === 0;
  $("btnSave").textContent = n > 1 ? `Uložiť ${n} ${pl(n, "", "anonymizované kópie", "anonymizovaných kópií")}` : "Uložiť anonymizovanú kópiu";
  const pr = S.info?.prefs || {};
  const where = pr.out_mode === "folder" && pr.out_dir ? `do priečinka ${pr.out_dir}`
              : n === 1 ? "vedľa pôvodného súboru" : "vedľa pôvodných súborov";
  let note = n === 1 ? `Uloží sa ako \u201e${ok[0].outName}\u201c ${where}.` : `Uložia sa ${where}.`;
  note += " Lexanon výsledok potom znova prečíta a overí, že v ňom žiadny z údajov nezostal.";
  if (S.rev.pending) note += ` ${S.rev.pending} ${pl(S.rev.pending, "údaj", "údaje", "údajov")} na kontrolu sa anonymizuje, ak nerozhodnete inak.`;
  $("saveNote").textContent = note;
}

async function addValue(e) {
  e.preventDefault();
  if (S.busy) return;
  const text = $("addText").value.trim();
  const cat = $("addCat").value;
  const msg = $("addMsg");
  const say = (t, bad) => { msg.textContent = t; msg.className = "add-msg" + (bad ? " err" : ""); };
  say("");
  if (text.length < 2) return say("Napíšte aspoň dva znaky.", true);
  const r = await api.add_value(text, cat);
  if (!r.ok) return say(r.error, true);
  S.busy = true;
  const btn = $("addForm").querySelector("button");
  btn.disabled = true;
  say("Hľadám vo všetkých súboroch\u2026");
  try {
    const st = await waitJob();
    S.rev = await api.review();
    S.saved = false;
    const v = S.rev.groups.flatMap((g) => g.items).find((x) => x.manual && fold(x.display) === fold(text));
    const found = v ? v.count : (st.result && st.result.found) || 0;
    renderReview();
    if (found) { say(`Pridané. Nájdené ${found}\u00d7.`); $("addText").value = ""; }
    else say("V dokumentoch sa to nenašlo. Skontrolujte presný zápis.", true);
  } catch (ex) {
    say(ex.message, true);
  } finally {
    S.busy = false;
    btn.disabled = false;
  }
}

function fillCategories() {
  const sel = $("addCat");
  sel.replaceChildren(...S.info.groups.map((g) => h("optgroup", { label: g.name },
    ...S.info.categories.filter((c) => c.group === g.key).map((c) => h("option", { value: c.key, text: c.name })))));
}

/* ------------------------------------------------------------------ save and done */

async function saveAll() {
  if (S.busy) return toast("Počkajte, kým sa dokončí predchádzajúca úprava.");
  const r = await api.save();
  if (!r.ok) return toast(r.error);
  setWork("Ukladám a overujem", "Pripravujem", 0, "Každý uložený súbor sa znova prečíta (pri skenoch aj rozpoznaním textu) a skontroluje.");
  show("work");
  try {
    await waitJob((st) => setWork(null, st.msg, st.frac));
  } catch (ex) {
    show("review");
    return toast(ex.message);
  }
  const res = await api.saved_results();
  S.saved = res.results.length > 0 && res.results.every((x) => x.ok);
  renderDone(res);
  show("done");
}

function renderDone(res) {
  const rs = res.results;
  const ok = rs.filter((x) => x.ok), bad = rs.length - ok.length;
  let lead;
  if (!bad) {
    lead = ok.length === 1
      ? "Anonymizovaná kópia je uložená. Pôvodný súbor zostal nezmenený."
      : `Uložené ${ok.length} ${pl(ok.length, "kópia", "kópie", "kópií")}. Pôvodné súbory zostali nezmenené.`;
  } else {
    lead = `${bad} ${pl(bad, "súbor sa neuložil", "súbory sa neuložili", "súborov sa neuložilo")}. Neúplne anonymizovaný súbor Lexanon neuloží.`;
  }
  $("doneTitle").textContent = bad ? (ok.length ? "Uložené čiastočne" : "Neuložené") : "Hotovo";
  $("doneLead").textContent = lead;
  $("results").replaceChildren(...rs.map((x) => x.ok
    ? h("li", {},
        h("p", { class: "nm", text: x.outName }),
        h("p", { class: "sub", text: x.path }),
        h("p", { class: "sub", text: `Overené: žiadny z ${x.checked} ${pl(x.checked, "údaja", "údajov", "údajov")} sa v súbore nenašiel.` }),
        h("div", { class: "acts" },
          h("button", { type: "button", class: "btn-line sm", onclick: () => openPath(x.path) }, "Otvoriť"),
          h("button", { type: "button", class: "btn-line sm", onclick: () => showInFolder(x.path) }, "Ukázať v priečinku")))
    : h("li", { class: "fail" },
        h("p", { class: "nm", text: x.name }),
        h("p", { class: "sub", text: x.message }),
        x.leaks.length ? h("p", { class: "sub", text: "Zostalo: " + x.leaks.map((l) => `${l.label} (\u201e${l.found}\u201c)`).join(", ") }) : null,
        h("p", { class: "sub", text: "Údaj označte ručne (Pridať údaj, ktorý chýba) alebo v nastaveniach zapnite odstránenie obrázkov a uložte znova." }))));
  $("restoreHint").hidden = ok.length === 0;
}

async function openPath(p) {
  const r = await api.open_path(p);
  if (!r.ok) toast(r.error);
}
async function showInFolder(p) {
  const r = await api.show_in_folder(p);
  if (!r.ok) toast(r.error);
}

async function closeCase() {
  if (S.busy) return toast("Počkajte, kým sa dokončí predchádzajúca úprava.");
  if (!S.saved && !(await confirmDlg("Zavrieť bez uloženia?",
      "Nájdené údaje a vaše úpravy sa zahodia. Pôvodné súbory zostanú nezmenené.", "Zavrieť"))) return;
  await api.new_case();
  S.rev = null;
  S.picked = [];
  S.saved = false;
  S.imgCache.clear();
  $("names").value = "";
  $("addMsg").textContent = "";
  renderPicked();
  show("start");
}

/* ------------------------------------------------------------------ restore names */

async function openRestore() {
  if (S.screen !== "restore") S.back = S.screen;
  const keys = await api.restore_keys();
  $("keySel").replaceChildren(...keys.map((k) => h("option", { value: k.id, selected: k.current },
    k.files[0] + (k.files.length > 1 ? ` a ${k.files.length - 1} ${pl(k.files.length - 1, "ďalší", "ďalšie", "ďalších")}` : "") + ` \u00b7 ${k.when}`)));
  const none = keys.length === 0;
  $("restEmpty").hidden = !none;
  $("restGrid").hidden = none;
  $("restKey").hidden = none;
  show("restore");
  runRestore();
}

let restTimer = 0;
function queueRestore() {
  clearTimeout(restTimer);
  restTimer = setTimeout(runRestore, 120);
}

async function runRestore() {
  const text = $("restIn").value, key = $("keySel").value;
  const out = $("restOut"), cnt = $("restCount");
  if (!text.trim() || !key) {
    out.value = "";
    cnt.textContent = "";
    $("btnCopy").disabled = true;
    return;
  }
  const r = await api.restore(text, key);
  if (!r.ok) { cnt.textContent = r.error; $("btnCopy").disabled = true; return; }
  out.value = r.text;
  cnt.textContent = r.replaced ? `Nahradené: ${r.replaced}` : "Žiadne označenie z tejto veci sa nenašlo";
  $("btnCopy").disabled = false;
}

async function copyOut() {
  const t = $("restOut").value;
  let ok = false;
  try { await navigator.clipboard.writeText(t); ok = true; } catch {
    $("restOut").select();
    ok = document.execCommand("copy");
  }
  toast(ok ? "Skopírované do schránky." : "Kopírovanie zlyhalo. Označte text a stlačte Ctrl+C.");
}

/* ------------------------------------------------------------------ settings */

async function openSettings() {
  S.info = await api.info();
  const st = S.info.settings, pr = S.info.prefs;
  $("setCats").replaceChildren(...S.info.categories.map((c) => h("label", { class: "chk" },
    h("input", { type: "checkbox", name: "cat", value: c.key, checked: st.categories[c.key] !== false }), c.name)));
  $("setKeep").value = (st.keep || []).join("\n");
  $("setImages").checked = !!st.remove_images;
  S.outDir = pr.out_dir || "";
  $("outDir").textContent = S.outDir || "nevybraný";
  $(pr.out_mode === "folder" && S.outDir ? "outFolder" : "outBeside").checked = true;
  const keys = await api.restore_keys();
  $("keyInfo").textContent = S.info.can_persist_keys
    ? `Uložené kľúče: ${keys.length}. Sú zašifrované pre váš účet vo Windows a po 90 dňoch sa vymažú samy.`
    : `Kľúče: ${keys.length}. Uchovávajú sa len kým je Lexanon otvorený.`;
  $("btnClearKeys").disabled = keys.length === 0;
  $("about").textContent = `Lexanon ${S.info.version}. Pracuje bez internetu, nič neodosiela. `
    + "Rozpoznávanie textu: Tesseract (Apache 2.0). Rozpoznávanie mien: model SNERTA (Apache 2.0). PDF: MuPDF (AGPL).";
  $("setErr").hidden = true;
  $("dlgSettings").showModal();
}

async function chooseFolder() {
  const d = await api.pick_folder();
  if (d) {
    S.outDir = d;
    $("outDir").textContent = d;
    $("outFolder").checked = true;
  } else if (!S.outDir) {
    $("outBeside").checked = true;
  }
}

async function saveSettings(e) {
  e.preventDefault();
  const err = $("setErr");
  const mode = $("outFolder").checked ? "folder" : "beside";
  if (mode === "folder" && !S.outDir) {
    err.textContent = "Vyberte priečinok alebo zvoľte ukladanie vedľa pôvodného súboru.";
    err.hidden = false;
    return;
  }
  const cats = {};
  for (const c of $("setCats").querySelectorAll("input")) cats[c.value] = c.checked;
  const engine = { ...S.info.settings, categories: cats, remove_images: $("setImages").checked,
                   keep: $("setKeep").value.split("\n").map((x) => x.trim()).filter(Boolean) };
  const btn = $("btnSetSave");
  btn.disabled = true;
  btn.textContent = S.rev ? "Uplatňujem\u2026" : "Ukladám\u2026";
  try {
    S.info = await api.set_settings(engine, { out_mode: mode, out_dir: S.outDir });
    $("dlgSettings").close();
    if (S.rev) {
      S.rev = await api.review();
      renderReview();
    }
    toast("Nastavenia sú uložené.");
  } catch (ex) {
    err.textContent = "Nastavenia sa nepodarilo uložiť: " + ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Uložiť nastavenia";
  }
}

async function clearKeys() {
  if (!(await confirmDlg("Vymazať všetky kľúče?",
      "Mená v odpovediach AI sa potom pre doteraz uložené veci nedajú obnoviť. Anonymizované súbory zostanú.", "Vymazať"))) return;
  await api.clear_keys();
  $("keyInfo").textContent = "Uložené kľúče: 0.";
  $("btnClearKeys").disabled = true;
}

/* ------------------------------------------------------------------ wiring */

function wire() {
  $("btnPick").addEventListener("click", pickFiles);
  $("fileInput").addEventListener("change", (e) => { addFiles([...e.target.files]); e.target.value = ""; });
  $("btnStart").addEventListener("click", startCase);
  $("names").addEventListener("keydown", (e) => { if (e.key === "Enter" && !$("btnStart").disabled) startCase(); });
  setupDrop();

  $("viewSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setMode(b.dataset.mode); });
  $("addForm").addEventListener("submit", addValue);
  $("btnSave").addEventListener("click", saveAll);
  $("btnClose").addEventListener("click", closeCase);

  $("btnBack").addEventListener("click", () => show("review"));
  $("btnNew").addEventListener("click", closeCase);
  $("btnDoneRestore").addEventListener("click", openRestore);

  $("btnRestore").addEventListener("click", openRestore);
  $("btnRestBack").addEventListener("click", () => show(S.back === "restore" ? "start" : S.back));
  $("restIn").addEventListener("input", queueRestore);
  $("keySel").addEventListener("change", runRestore);
  $("btnCopy").addEventListener("click", copyOut);

  $("btnSettings").addEventListener("click", openSettings);
  $("setForm").addEventListener("submit", saveSettings);
  $("btnSetCancel").addEventListener("click", () => $("dlgSettings").close());
  $("btnFolder").addEventListener("click", chooseFolder);
  $("outFolder").addEventListener("change", () => { if (!S.outDir) chooseFolder(); });
  $("btnClearKeys").addEventListener("click", clearKeys);
}

async function init() {
  wire();
  try {
    S.info = await api.info();
  } catch (ex) {
    setStartErr("Lexanon sa nespustil správne: " + ex.message);
    return;
  }
  fillCategories();
  renderPicked();
  if (S.info.has_case) {     // window reloaded while a case was open
    S.rev = await api.review();
    S.fileIdx = Math.max(0, S.rev.files.findIndex((f) => !f.error));
    renderReview();
    show("review");
  }
}

init();
