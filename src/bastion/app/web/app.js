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
  $("input").value = await api.sample();
  updateInStats();
  schedule(0);
});
$("clearBtn").addEventListener("click", () => {
  $("input").value = "";
  updateInStats();
  renderEmpty();
  $("input").focus();
});
$("pasteBtn").addEventListener("click", async () => {
  try {
    const t = await navigator.clipboard.readText();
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
});

// ------------------------------------------------------------------ theme
$("themeBtn").addEventListener("click", () => {
  const root = document.documentElement;
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
});

// ------------------------------------------------------------------ Offline Guard sheet
function openGuard() { $("guardSheet").hidden = false; $("guardTest").focus(); }
function closeGuard() { $("guardSheet").hidden = true; }
$("guardPill").addEventListener("click", openGuard);
$("guardClose").addEventListener("click", closeGuard);
$("guardSheet").addEventListener("click", (e) => { if (e.target === $("guardSheet")) closeGuard(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeGuard(); });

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
for (const ev of ["dragover", "drop"]) document.addEventListener(ev, (e) => e.preventDefault());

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
