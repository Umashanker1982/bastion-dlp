// Bastion app: live redaction, speed badge, explanations, Offline Guard panel.
// All text is inserted with textContent, never parsed as HTML, so pasted text can never run as code.
"use strict";

const $ = (id) => document.getElementById(id);
const LABELS = ["NAME", "ADDRESS", "CLIENT_NAME", "COMPANY_INFO", "DOB", "SENSITIVE_INFO"];
const LABEL_NAMES = {
  NAME: "Person name", ADDRESS: "Address or place", CLIENT_NAME: "Client or company",
  COMPANY_INFO: "Internal project or system", DOB: "Date of birth", SENSITIVE_INFO: "Contact detail",
};
const STAGE_NAMES = {
  patterns: "Patterns", gazetteer: "Name & place lists", companies: "Company list", lowercase: "Lower-case text",
  ner: "Language model", judge: "Judge", apply: "Replace",
};

let api = null;
let seq = 0;            // id of the newest request; older answers are ignored
let timer = null;
let last = null;        // last redaction result

// ------------------------------------------------------------------ start-up
function boot() {
  if (api) return;
  api = window.pywebview.api;
  pollStatus();
  loadSettings();
  $("input").focus();
}
window.addEventListener("pywebviewready", boot);
if (window.pywebview && window.pywebview.api) boot();

async function pollStatus() {
  try {
    const s = await api.status();
    const pill = $("guardPill");
    pill.classList.toggle("off", !s.guard_armed);
    $("guardText").textContent = s.guard_armed ? "Offline Guard armed" : "Offline Guard OFF";
    if (s.error) {
      $("modelSpin").hidden = true;
      $("modelText").textContent = "Model failed to load";
      toast(s.error);
      return;
    }
    if (s.ready) {
      $("modelSpin").hidden = true;
      $("modelPill").classList.add("ready");
      $("modelText").textContent = `Ready in ${(s.ready_ms / 1000).toFixed(1)} s`;
      $("modelPill").title = `Detectors: ${s.detectors.join(", ")}\nLists loaded from ${s.lists_from}`;
      if ($("input").value) schedule(0);
      return;
    }
  } catch (e) { /* bridge not ready yet */ }
  setTimeout(pollStatus, 200);
}

// ------------------------------------------------------------------ live typing
function schedule(delay) {
  clearTimeout(timer);
  timer = setTimeout(runRedaction, delay);
}

$("input").addEventListener("input", () => {
  updateInStats();
  markEdited();
  const n = $("input").value.length;
  schedule(n < 20000 ? 30 : n < 200000 ? 120 : 300);  // longer texts: wait for a pause
});

async function runRedaction() {
  const text = $("input").value;
  const id = ++seq;
  if (!text.trim()) { renderEmpty(); return; }
  const r = await api.redact(text, id);
  if (r.request_id !== seq) return;  // a newer keystroke is already being redacted
  if (r.error) { toast(r.error); return; }
  last = r;
  render(r);
}

function updateInStats() {
  const t = $("input").value;
  const words = t.trim() ? t.trim().split(/\s+/).length : 0;
  $("inStats").textContent = `${words.toLocaleString()} word${words === 1 ? "" : "s"} · ${t.length.toLocaleString()} characters`;
}

// ------------------------------------------------------------------ output
function renderEmpty() {
  last = null;
  const out = $("output");
  out.replaceChildren(el("div", "empty", "Start typing. Redaction updates as you type."));
  $("legend").replaceChildren();
  $("speed").hidden = true;
}

function chip(seg) {
  const c = el("span", `chip ${seg.label}`);
  c.append(el("span", "orig", seg.orig), el("span", "tag", `[${seg.label}]`));
  c.dataset.label = seg.label;
  c.dataset.orig = seg.orig;
  c.dataset.reason = seg.reason;
  c.dataset.source = seg.source;
  c.dataset.conf = seg.confidence;
  c.tabIndex = 0;
  return c;
}

function render(r) {
  const frag = document.createDocumentFragment();
  for (const seg of r.segments) frag.append(seg.label ? chip(seg) : document.createTextNode(seg.t));
  $("output").replaceChildren(frag);

  const legend = $("legend");
  legend.replaceChildren();
  for (const label of LABELS) {
    if (r.counts[label]) legend.append(el("span", `chip ${label}`, `${r.counts[label]} ${label}`));
  }
  if (!r.found) legend.append(el("span", "muted", "Nothing sensitive found"));
  renderSpeed(r);
}

function renderSpeed(r) {
  $("speed").hidden = false;
  $("speedMs").textContent = `${fmtMs(r.elapsed_ms)} ms`;
  $("speedWords").textContent =
    `${r.words.toLocaleString()} word${r.words === 1 ? "" : "s"} · ${r.found} item${r.found === 1 ? "" : "s"} redacted`;
  // Honest comparison: the brief's limit is 1,000 ms for 500 words. Scaling a short text up
  // to 500 words would exaggerate (part of the time is fixed overhead), so the "×" figure is
  // shown only for texts of 500 words or more.
  $("speedFast").textContent = r.words >= 500
    ? `${r.times_faster.toLocaleString()}× faster than the brief's limit (1,000 ms per 500 words)`
    : `Brief's limit: 1,000 ms for 500 words. This text used ${(r.elapsed_ms / 10).toFixed(r.elapsed_ms < 10 ? 2 : 1)}% of it.`;
  $("speedFill").style.width = `${Math.min(100, (r.elapsed_ms / r.limit_ms) * 100)}%`;

  const st = $("stages");
  st.replaceChildren();
  const max = Math.max(...Object.values(r.timings_ms), 0.001);
  for (const [k, v] of Object.entries(r.timings_ms)) {
    const bar = el("div", "stage-bar");
    bar.style.width = `${(v / max) * 100}%`;
    const track = el("div");
    track.append(bar);
    st.append(el("div", "", STAGE_NAMES[k] || k), track, el("div", "stage-ms", `${fmtMs(v)} ms`));
  }
}

$("speedBtn").addEventListener("click", () => {
  const st = $("stages");
  st.hidden = !st.hidden;
  $("speedBtn").setAttribute("aria-expanded", String(!st.hidden));
});

$("revealToggle").addEventListener("change", (e) => {
  $("output").classList.toggle("reveal", e.target.checked);
});

// ------------------------------------------------------------------ explanations on hover
const tip = $("tip");
function showTip(c) {
  const conf = Math.round(Number(c.dataset.conf) * 100);
  const color = getComputedStyle(c).color;
  const label = el("div", "tip-label", `${LABEL_NAMES[c.dataset.label] || c.dataset.label}  ·  [${c.dataset.label}]`);
  label.style.color = color;
  const bar = el("div", "tip-conf");
  const fill = el("span");
  fill.style.width = `${conf}%`;
  bar.append(fill);
  tip.replaceChildren(
    label,
    el("div", "tip-orig", c.dataset.orig),
    el("div", "tip-row", `Confidence ${conf}% · found by ${c.dataset.source}`),
    bar,
    el("div", "", `Why: ${c.dataset.reason}`),
  );
  tip.hidden = false;
  const b = c.getBoundingClientRect();
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let x = Math.min(Math.max(8, b.left), window.innerWidth - w - 8);
  let y = b.bottom + 8;
  if (y + h > window.innerHeight - 8) y = b.top - h - 8;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const output = $("output");
output.addEventListener("mouseover", (e) => { const c = e.target.closest(".chip"); if (c) showTip(c); });
output.addEventListener("mouseout", (e) => { if (e.target.closest(".chip")) tip.hidden = true; });
output.addEventListener("focusin", (e) => { const c = e.target.closest(".chip"); if (c) showTip(c); });
output.addEventListener("focusout", () => { tip.hidden = true; });
output.addEventListener("scroll", () => { tip.hidden = true; });

// ------------------------------------------------------------------ buttons
$("sampleBtn").addEventListener("click", async () => {
  closeFile();
  $("input").value = await api.sample();
  updateInStats();
  schedule(0);
});
$("clearBtn").addEventListener("click", () => {
  closeFile();
  $("input").value = "";
  updateInStats();
  renderEmpty();
  $("input").focus();
});
$("pasteBtn").addEventListener("click", async () => {
  try {
    const t = await navigator.clipboard.readText();
    closeFile();
    $("input").value = t;
    updateInStats();
    schedule(0);
  } catch (e) {
    $("input").focus();
    toast("Press Ctrl+V (⌘V on Mac) to paste");
  }
});
$("copyBtn").addEventListener("click", async () => {
  if (!last) { toast("Nothing to copy yet"); return; }
  try {
    await navigator.clipboard.writeText(last.redacted);
  } catch (e) {
    const ta = el("textarea");
    ta.value = last.redacted;
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  toast("Redacted text copied");
  api.record_export("copied");
});

// ------------------------------------------------------------------ theme
$("themeBtn").addEventListener("click", () => {
  const root = document.documentElement;
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  api.settings_set({ theme: root.dataset.theme });
});

// ------------------------------------------------------------------ Offline Guard sheet
function openGuard() { $("guardSheet").hidden = false; $("guardTest").focus(); }
function closeGuard() { $("guardSheet").hidden = true; }
$("guardPill").addEventListener("click", openGuard);
$("guardClose").addEventListener("click", closeGuard);
$("guardSheet").addEventListener("click", (e) => { if (e.target === $("guardSheet")) closeGuard(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  for (const id of ["guardSheet", "benchSheet", "historySheet", "saveSheet", "settingsSheet", "missSheet",
                    "chipMenu"]) $(id).hidden = true;
});

function checkRow(name, target) {
  const li = el("li", "check wait");
  const text = el("div");
  text.append(el("div", "", name), el("div", "check-target", target));
  li.append(el("div", "check-icon"), text, el("div", "check-ms", "testing…"));
  return li;
}

$("guardTest").addEventListener("click", async () => {
  const btn = $("guardTest");
  btn.disabled = true;
  const list = $("checks");
  const rows = [
    checkRow("DNS lookup", "bastion-guard-test.invalid:443"),
    checkRow("Direct connection to an IP address", "192.0.2.1:443"),
    checkRow("Web connection (HTTPS)", "example.com:443"),
  ];
  list.replaceChildren(...rows);
  const old = document.querySelector(".verdict");
  if (old) old.remove();

  const r = await api.guard_test();
  for (let i = 0; i < r.checks.length; i++) {
    await sleep(350);  // reveal one by one, so the result can be followed
    const c = r.checks[i];
    const row = rows[i];
    row.className = `check ${c.blocked ? "ok" : "bad"}`;
    row.querySelector(".check-icon").textContent = c.blocked ? "✓" : "!";
    row.querySelector(".check-ms").textContent = c.blocked ? `blocked in ${fmtMs(c.ms)} ms` : "NOT blocked";
    row.title = c.detail;
  }
  const verdict = el("div", `verdict ${r.passed ? "ok" : "bad"}`,
    r.passed ? "Passed: Bastion cannot reach the network. Other apps stay online."
             : "Failed: at least one attempt was not blocked.");
  list.after(verdict);
  $("guardFoot").textContent = `Every blocked attempt is logged on this computer: ${r.log}`;
  btn.disabled = false;
  pollStatus();
});

// ------------------------------------------------------------------ no navigation away from the app
document.addEventListener("click", (e) => { if (e.target.closest("a")) e.preventDefault(); });
window.open = () => null;
// (drag and drop of files is handled below; anything else dropped is ignored)

// ------------------------------------------------------------------ helpers
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function fmtMs(ms) { return ms < 10 ? ms.toFixed(2) : ms < 100 ? ms.toFixed(1) : Math.round(ms).toLocaleString(); }
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
let toastTimer = null;
function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 2200);
}

// ------------------------------------------------------------------ files: open, drop, save
let file = null;   // {name, kind, edited}
const TEXT_LIMIT = 1_000_000;

$("openBtn").addEventListener("click", () => $("fileInput").click());
$("fileInput").addEventListener("change", (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  if (f) openFile(f);
});

async function openFile(f) {
  if (f.size > 25 * 1024 * 1024) { toast("Files up to 25 MB can be opened"); return; }
  toast(`Opening ${f.name}…`);
  const b64 = await readBase64(f);
  const r = await api.open_file(f.name, b64);
  if (r.error) { toast(r.error); return; }
  if (r.chars > TEXT_LIMIT) { toast("This file has more text than the window can show"); return; }
  file = { name: r.name, kind: r.kind, edited: false, canDocx: r.can_save_docx };
  $("input").value = r.text;
  $("fileName").textContent = r.name;
  const pages = r.pages ? `${r.pages} page${r.pages === 1 ? "" : "s"} · ` : "";
  $("fileInfo").textContent = `${pages}${r.kind === "docx" ? "Word layout kept when saving" : r.kind.toUpperCase()}`;
  $("fileBar").hidden = false;
  updateInStats();
  schedule(0);
  if (r.note) toast(r.note);
}

function readBase64(f) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(f);  // read locally in the window: nothing is uploaded anywhere
  });
}

function markEdited() {
  if (file && !file.edited) {
    file.edited = true;
    $("fileInfo").textContent = "Edited, so it will be saved as text";
    api.forget_file();
  }
}

function closeFile() {
  if (!file) return;
  file = null;
  $("fileBar").hidden = true;
  api.forget_file();
}
$("fileClose").addEventListener("click", () => { closeFile(); toast("File closed. The text stays in the box"); });

// drag and drop onto the input card
const inCard = $("input").closest(".card");
let dragDepth = 0;
inCard.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; $("drop").hidden = false; });
inCard.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("drop").hidden = true; } });
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  $("drop").hidden = true;
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (f) openFile(f);
});

$("saveBtn").addEventListener("click", () => {
  if (!last) { toast("Nothing to save yet"); return; }
  if (file && file.canDocx && !file.edited) { $("saveSheet").hidden = false; return; }
  doSave(false);
});
$("saveDocx").addEventListener("click", () => { $("saveSheet").hidden = true; doSave(true); });
$("saveTxt").addEventListener("click", () => { $("saveSheet").hidden = true; doSave(false); });
$("saveClose").addEventListener("click", () => { $("saveSheet").hidden = true; });

async function doSave(asDocx) {
  const r = await api.save($("input").value, asDocx);
  if (r.cancelled) return;
  if (r.error) { toast(r.error); return; }
  toast(`Saved: ${r.path}`);
}

// ------------------------------------------------------------------ redact 100 pages
$("benchBtn").addEventListener("click", () => {
  $("settingsSheet").hidden = true;
  $("benchSheet").hidden = false;
  runBench();
});
$("benchRun").addEventListener("click", runBench);
$("benchClose").addEventListener("click", () => { $("benchSheet").hidden = true; });

async function runBench() {
  $("benchRun").disabled = true;
  $("benchVerdict").hidden = true;
  setBench({ done: 0, total: 100, elapsed_ms: 0, found: 0 });
  let s = await api.benchmark_start(100);
  while (s.running || s.done === undefined) {
    await sleep(80);
    s = await api.benchmark_status();
    setBench(s);
  }
  setBench(s);
  if (s.error) { toast(s.error); }
  else {
    const v = $("benchVerdict");
    v.textContent = `${s.total} pages in ${(s.elapsed_ms / 1000).toFixed(2)} s. The brief allows 1,000 ms per ` +
      `500-word page (${(s.limit_ms / 1000).toFixed(0)} s for all ${s.total}): ${s.times_faster}× faster.`;
    v.hidden = false;
  }
  $("benchRun").disabled = false;
}

function setBench(s) {
  const total = s.total || 100;
  $("benchPages").textContent = s.done || 0;
  $("benchFill").style.width = `${((s.done || 0) / total) * 100}%`;
  $("benchTime").textContent = `${((s.elapsed_ms || 0) / 1000).toFixed(2)} s`;
  const secs = (s.elapsed_ms || 0) / 1000;
  $("benchRate").textContent = secs > 0 ? ((s.done || 0) / secs).toFixed(1) : "0";
  $("benchPer").textContent = s.done ? `${fmtMs(s.elapsed_ms / s.done)} ms` : "0 ms";
  $("benchFound").textContent = (s.found || 0).toLocaleString();
}

// ------------------------------------------------------------------ history
$("historyBtn").addEventListener("click", async () => { $("historySheet").hidden = false; showHistory(await api.history_list()); });
$("historyClose").addEventListener("click", () => { $("historySheet").hidden = true; });
$("historyClear").addEventListener("click", async () => { showHistory(await api.history_clear()); toast("History cleared"); });
$("historyToggle").addEventListener("change", async (e) => { showHistory(await api.history_enable(e.target.checked)); });

function showHistory(h) {
  if (h.locked) {
    const li = el("li", "empty", `History is locked. Unlock with your ${h.method}.`);
    const b = el("button", "btn btn-primary", "Unlock");
    b.type = "button";
    b.addEventListener("click", async () => { if (await unlockFlow()) showHistory(await api.history_list()); });
    li.append(" ", b);
    $("historyList").replaceChildren(li);
    return;
  }
  $("historyToggle").checked = h.enabled;
  const list = $("historyList");
  list.replaceChildren();
  if (!h.entries.length) {
    list.append(el("li", "empty", h.enabled ? "Nothing yet. Copied or saved redactions appear here."
                                             : "History is off. Nothing is being kept."));
    return;
  }
  for (const e of h.entries) {
    const li = el("li");
    const meta = el("div", "h-meta");
    meta.append(el("span", "", `${e.time} · ${e.action} · ${e.source}`),
                el("span", "", `${e.words.toLocaleString()} words · ${e.found} redacted · ${fmtMs(e.elapsed_ms)} ms`));
    const copy = el("button", "btn", "Copy");
    copy.type = "button";
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(e.redacted); toast("Copied from history"); }
      catch (err) { toast("Could not copy"); }
    });
    const actions = el("div", "h-actions");
    actions.append(copy);
    li.append(meta, el("div", "h-text", e.redacted), actions);
    list.append(li);
  }
}
for (const id of ["benchSheet", "historySheet", "saveSheet"]) {
  $(id).addEventListener("click", (e) => { if (e.target === $(id)) $(id).hidden = true; });
}

// ------------------------------------------------------------------ settings, vault lock
let vaultState = null;
let lastActivity = Date.now();
let lastTouch = 0;

async function loadSettings() {
  const st = await api.settings_get();
  vaultState = st.vault;
  if (st.theme !== "auto") document.documentElement.dataset.theme = st.theme;
  else delete document.documentElement.dataset.theme;
  return st;
}

async function unlockFlow() {
  const r = await api.vault_unlock();
  vaultState = r;
  if (r.result === "verified") { toast("Unlocked"); return true; }
  if (r.result === "cancelled") toast("Unlock cancelled");
  else if (r.result === "unavailable") toast(r.detail || "This computer cannot verify its owner");
  else toast("Could not verify. Try again");
  return false;
}

function lockWindow() {
  for (const id of ["historySheet", "settingsSheet", "chipMenu", "missSheet"]) $(id).hidden = true;
  tip.hidden = true;
  $("lockText").textContent = `Unlock with your ${vaultState ? vaultState.method : "computer's sign-in"}.`;
  $("lockScreen").hidden = false;
}

$("unlockBtn").addEventListener("click", async () => {
  if (await unlockFlow()) { $("lockScreen").hidden = true; lastActivity = Date.now(); }
});

for (const ev of ["mousemove", "keydown", "click", "wheel", "touchstart"]) {
  document.addEventListener(ev, () => {
    if (!$("lockScreen").hidden) return;
    lastActivity = Date.now();
    if (lastActivity - lastTouch > 30000) { lastTouch = lastActivity; api.vault_touch(); }
  }, { passive: true });
}
setInterval(async () => {
  if (!vaultState || !vaultState.protecting || !vaultState.lock_minutes || !$("lockScreen").hidden) return;
  if (Date.now() - lastActivity > vaultState.lock_minutes * 60000) {
    vaultState = await api.vault_lock();
    lockWindow();
  }
}, 5000);

$("settingsBtn").addEventListener("click", openSettings);
$("helpLink").addEventListener("click", async () => { await openSettings(); $("supportSection").scrollIntoView(); });
$("settingsClose").addEventListener("click", () => { $("settingsSheet").hidden = true; });
$("settingsSheet").addEventListener("click", (e) => { if (e.target === $("settingsSheet")) $("settingsSheet").hidden = true; });

async function openSettings() {
  $("settingsSheet").hidden = false;
  renderSettings(await loadSettings());
  renderHealth(await api.health());
  const sup = await api.support_info();
  $("supportEmail").textContent = sup.email;
  $("report").textContent = sup.report;
}

function renderSettings(st) {
  const v = st.vault;
  let text;
  if (!v.available) text = `Not protecting: ${v.detail}`;
  else if (!v.enabled) text = `Off. History and the window are not protected.`;
  else text = `On. History, and the window after ${v.lock_minutes ? `${v.lock_minutes} idle minute${v.lock_minutes === 1 ? "" : "s"}` : "unlocking"}, need your ${v.method}. Bastion never sees it.`;
  $("vaultText").textContent = text;
  $("vaultText").className = v.available ? "muted" : "warn";
  $("vaultToggle").checked = v.enabled;
  $("vaultToggle").disabled = !v.available;
  const sel = $("lockSelect");
  sel.replaceChildren(...st.lock_choices.map((m) => {
    const o = el("option", "", m ? `${m} minute${m === 1 ? "" : "s"}` : "Never (lock only when I choose)");
    o.value = String(m);
    o.selected = m === st.lock_minutes;
    return o;
  }));
  sel.disabled = !v.available || !v.enabled;
  $("lockNow").disabled = !v.protecting;
  $("setHistory").checked = st.keep_history;
  $("themeSelect").value = st.theme;
  const list = $("allowList");
  list.replaceChildren();
  if (st.allow_list === null) {
    const li = el("li", "empty", "Locked. ");
    const b = el("button", "link-btn", "Unlock to see");
    b.type = "button";
    b.addEventListener("click", async () => { if (await unlockFlow()) renderSettings(await loadSettings()); });
    li.append(b);
    list.append(li);
  } else if (!st.allow_list.length) {
    list.append(el("li", "empty", "Nothing yet."));
  } else {
    for (const phrase of st.allow_list) {
      const li = el("li", "", phrase);
      const x = el("button", "icon-btn small", "✕");
      x.type = "button";
      x.title = "Redact this again";
      x.addEventListener("click", async () => {
        const r = await api.feedback_remove_allowed(phrase);
        if (r.locked) { if (await unlockFlow()) renderSettings(await loadSettings()); return; }
        renderSettings(r);
        schedule(0);
      });
      li.append(x);
      list.append(li);
    }
  }
}

function renderHealth(h) {
  const box = $("health");
  const cell = (num, label) => { const d = el("div"); d.append(el("div", "bench-num", num), el("div", "muted", label)); return d; };
  box.replaceChildren(
    cell(h.redactions.toLocaleString(), `redactions since ${h.since}`),
    cell(`${fmtMs(h.avg_ms)} ms`, "average time"),
    cell(`${fmtMs(h.p95_ms)} ms`, "95% finish within"),
    cell(`${fmtMs(h.max_ms)} ms`, "slowest"),
    cell(String(h.guard_blocked), "network attempts blocked"),
    cell(String(h.errors), "errors"),
  );
}

async function changeSetting(changes) {
  let r = await api.settings_set(changes);
  if (r.locked) {
    if (!(await unlockFlow())) { renderSettings(await loadSettings()); return; }
    r = await api.settings_set(changes);
  }
  vaultState = r.vault;
  renderSettings(r);
}
$("vaultToggle").addEventListener("change", (e) => changeSetting({ vault_enabled: e.target.checked }));
$("lockSelect").addEventListener("change", (e) => changeSetting({ lock_minutes: Number(e.target.value) }));
$("setHistory").addEventListener("change", (e) => changeSetting({ keep_history: e.target.checked }));
$("themeSelect").addEventListener("change", async (e) => {
  await changeSetting({ theme: e.target.value });
  await loadSettings();
});
$("lockNow").addEventListener("click", async () => {
  vaultState = await api.vault_lock();
  $("settingsSheet").hidden = true;
  lockWindow();
});
$("copyEmail").addEventListener("click", () => copyText($("supportEmail").textContent, "Email address copied"));
$("copyReport").addEventListener("click", () => copyText($("report").textContent, "Report copied. Paste it into an email"));

async function copyText(text, message) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) {
    const ta = el("textarea");
    ta.value = text;
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  toast(message);
}

// ------------------------------------------------------------------ feedback on labels
const menu = $("chipMenu");
let menuChip = null;
output.addEventListener("click", (e) => {
  const c = e.target.closest(".chip");
  if (!c) return;
  e.stopPropagation();
  menuChip = c;
  tip.hidden = true;
  $("chipMenuTitle").textContent = `[${c.dataset.label}] ${c.dataset.orig}`;
  $("menuLabels").hidden = true;
  menu.hidden = false;
  const b = c.getBoundingClientRect();
  menu.style.left = `${Math.min(b.left, window.innerWidth - menu.offsetWidth - 8)}px`;
  const y = b.bottom + 6;
  menu.style.top = `${y + menu.offsetHeight > window.innerHeight ? b.top - menu.offsetHeight - 6 : y}px`;
});
document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target)) menu.hidden = true; });

$("menuNever").addEventListener("click", async () => {
  const phrase = menuChip.dataset.orig;
  menu.hidden = true;
  await api.feedback_never_redact(phrase);
  toast(`"${phrase}" will not be redacted again (Settings to undo)`);
  schedule(0);
});
$("menuWrong").addEventListener("click", () => {
  const box = $("menuLabels");
  box.replaceChildren(...labelButtons(menuChip.dataset.label, async (label) => {
    const r = await api.feedback_report("wrong_label", label, menuChip.dataset.source, menuChip.dataset.orig);
    menu.hidden = true;
    toast(`Thanks. Saved as "${r.shape}" only, not the text`);
  }));
  box.hidden = false;
});

function labelButtons(exclude, onPick) {
  return LABELS.filter((l) => l !== exclude).map((l) => {
    const b = el("button", `chip ${l}`, l);
    b.type = "button";
    b.addEventListener("click", () => onPick(l));
    return b;
  });
}

// report a miss: select text on the left, then click the link that appears
const input = $("input");
function selectedText() { return input.value.slice(input.selectionStart, input.selectionEnd).trim(); }
for (const ev of ["select", "keyup", "mouseup"]) {
  input.addEventListener(ev, () => {
    const has = selectedText().length > 0;
    $("missBtn").hidden = !has;
    $("inNote").hidden = has;
  });
}
$("missBtn").addEventListener("click", () => {
  const text = selectedText();
  if (!text) return;
  $("missLabels").replaceChildren(...labelButtons(null, async (label) => {
    const r = await api.feedback_report("missed", label, "user", text);
    $("missSheet").hidden = true;
    toast(`Thanks. Saved as "${r.shape}" only, not the text`);
  }));
  $("missSheet").hidden = false;
});
$("missClose").addEventListener("click", () => { $("missSheet").hidden = true; });
