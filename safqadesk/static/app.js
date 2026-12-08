"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n, d = 2) => (n === null || n === undefined) ? "" : Number(n).toLocaleString(LANGS[LANG].locale, { minimumFractionDigits: d, maximumFractionDigits: d });

const state = { tender: null, docs: [], doc: null, page: 1, chunk: null, status: null, lastAnswer: null, lastAudit: null };

async function api(path, opts = {}) {
  // The custom header proves the call comes from this page (the server refuses settings calls without it).
  opts.headers = { "X-SafqaDesk": "1", ...(opts.headers || {}) };
  let r;
  try { r = await fetch(path, opts); }
  catch (_) { throw new Error(t("e_server_down")); }  // server stopped (SafqaDesk window closed)
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = trServer((await r.json()).detail || msg); } catch (_) {}
    throw new Error(msg);
  }
  return r.json();
}
const tUrl = (p) => `/api/tenders/${encodeURIComponent(state.tender)}${p}`;

async function loadStatus() {
  state.status = await api("/api/status");
  renderBadge();
  return state.status;
}

function renderBadge() {
  const s = state.status; const b = $("#modeBadge");
  if (!s) return;
  b.classList.toggle("llm", !!s.llm);
  b.classList.toggle("ext", !!s.llm && s.llm_local === false);
  b.textContent = !s.llm ? t("mode_local") : t(s.llm_local === false ? "mode_ai_ext" : "mode_ai", { model: s.llm });
}

async function loadTenders(selectId) {
  const list = await api("/api/tenders");
  const sel = $("#tenderSelect");
  sel.innerHTML = list.map((t) => `<option value="${esc(t.id)}">${esc(t.name)} (${t.docs})</option>`).join("");
  if (!list.length) { state.tender = null; renderDocs(); return; }
  state.tender = selectId || state.tender || list[0].id;
  if (!list.some((t) => t.id === state.tender)) state.tender = list[0].id;
  sel.value = state.tender;
  await loadDocs();
}

async function loadDocs() {
  state.docs = state.tender ? await api(tUrl("/docs")) : [];
  if (!state.docs.some((d) => d.doc === state.doc)) { state.doc = state.docs[0]?.doc || null; state.page = 1; state.chunk = null; }
  renderDocs(); renderTabs(); showPage();
}

// [2026-12-06] A dossier may hold several BPDE: the user picks the one to audit and export.
function renderBpdeChoice() {
  const sel = $("#bpdeDoc");
  const bpdes = (state.tender ? state.docs : []).filter((d) => d.kind === "BPDE").map((d) => d.doc);
  const keep = bpdes.includes(sel.value) ? sel.value : bpdes[0];
  sel.innerHTML = bpdes.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join("");
  if (keep) sel.value = keep;
  sel.hidden = bpdes.length < 2;
}
const bpdeQuery = () => { const d = $("#bpdeDoc").value; return d ? `?doc=${encodeURIComponent(d)}` : ""; };

function renderDocs() {
  renderBpdeChoice();
  $("#docList").innerHTML = state.docs.map((d) => `
    <li data-doc="${esc(d.doc)}" class="${d.doc === state.doc ? "active" : ""}">
      <span class="top"><span class="kind">${esc(d.kind)}</span>
        <button type="button" class="del" title="${esc(t("del_doc"))}" aria-label="${esc(t("del_doc"))} : ${esc(d.doc)}">×</button></span>
      <span class="name" title="${esc(d.doc)}">${esc(d.doc)}</span>
      <span class="sub">${t("docs_sub", { pages: d.pages, chunks: d.chunks })}${d.ocr_pages.length ? ` · <span class="ocr">${t("ocr_unread", { n: d.ocr_pages.length })}</span>` : ""}${d.reader === "ade" ? ` · <span class="ade-tag">${t("ade_tag")}</span>` : ""}${d.kind !== "BPDE" ? `<br><button type="button" class="ade">${t("ade_read")}</button>` : ""}</span>
    </li>`).join("") || `<li class="sub">${t("no_docs")}</li>`;
}

function renderTabs() {
  $("#docTabs").innerHTML = state.docs.map((d) =>
    `<button data-doc="${esc(d.doc)}" title="${esc(d.doc)}" class="${d.doc === state.doc ? "active" : ""}">${esc(d.kind)} · ${esc(d.doc)}</button>`).join("");
}

function openDoc(doc, page = 1, chunk = null) {
  state.doc = doc; state.page = page; state.chunk = chunk;
  renderDocs(); renderTabs(); showPage();
}

function showPage() {
  const img = $("#pageImg");
  const d = state.docs.find((x) => x.doc === state.doc);
  if (!d) { img.hidden = true; $("#viewerEmpty").hidden = false; $("#pageInfo").textContent = "—"; return; }
  state.page = Math.min(Math.max(1, state.page), d.pages);
  const q = state.chunk ? `?chunk=${encodeURIComponent(state.chunk)}` : "";
  img.src = tUrl(`/page/${encodeURIComponent(d.doc)}/${state.page}.png${q}`);
  img.alt = t("page_alt", { doc: d.doc, p: state.page });
  img.hidden = false; $("#viewerEmpty").hidden = true;
  $("#pageInfo").textContent = t("page_of", { p: state.page, n: d.pages });
  $("#canvas").scrollTop = 0;
}

async function upload(files) {
  if (!files.length) return;
  if (!state.tender) await createTender();
  if (!state.tender) return;
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  $("#uploadMsg").textContent = t("indexing");
  try {
    const r = await api(tUrl("/upload"), { method: "POST", body: fd });
    const lines = r.added.map((a) => t("added", { doc: a.doc, kind: a.kind, pages: a.pages }) + (a.ocr_pages.length ? t("added_ocr", { pages: a.ocr_pages.join(", ") }) : ""));
    $("#uploadMsg").textContent = lines.concat(r.errors.map((e) => `✗ ${trServer(e)}`)).join("\n");
    await loadTenders(state.tender);
  } catch (e) { $("#uploadMsg").textContent = t("error", { msg: e.message }); }
}

async function createTender() {
  const name = prompt(t("tender_prompt"));
  if (!name) return;
  try {
    const r = await api("/api/tenders", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
    await loadTenders(r.id);
  } catch (e) { alert(e.message); }
}

async function ask(ev) {
  ev.preventDefault();
  const question = $("#question").value.trim();
  if (!question || !state.tender) return;
  const kinds = [...document.querySelectorAll(".kind:checked")].map((c) => c.value);
  $("#answer").innerHTML = `<p class="hint">${t("searching")}</p>`;
  try {
    const r = await api(tUrl("/ask"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, kinds, lang: LANG }) });
    state.lastAnswer = r;
    renderAnswer();
    if (r.sources[0]) openDoc(r.sources[0].doc, r.sources[0].page, r.sources[0].chunk_id);
  } catch (e) { state.lastAnswer = null; $("#answer").innerHTML = `<p class="warn">${esc(t("error", { msg: e.message }))}</p>`; }
}

function renderAnswer() {
  const r = state.lastAnswer;
  if (!r) return;
  // Fixed texts come with a code and are shown in the interface language; model text is shown as written.
  const text = r.answer_code ? t(`ans_${r.answer_code}`, r.params || {}) : r.answer;
  const warning = r.warning_code ? t(`w_${r.warning_code}`, r.warning_params || {}) : r.warning;
  $("#answer").innerHTML = `
    <div class="text" dir="auto">${esc(text)}</div>
    ${warning ? `<p class="warn">⚠ ${esc(warning)}</p>` : ""}
    ${r.withheld ? `<p class="hint">🔒 ${esc(t("w_withheld", { n: r.withheld }))}</p>` : ""}
    ${r.cag ? `<p class="hint">📚 ${esc(t(r.cag.used ? "q_cag" : "q_cag_big", { tokens: r.cag.tokens.toLocaleString(), ctx: (r.cag.ctx || 0).toLocaleString() }))}</p>` : ""}
    ${r.expanded ? `<p class="hint expanded" dir="auto">🔎 ${esc(t("q_expanded", { kw: r.expanded }))}</p>` : ""}
    ${r.sources.map((s) => `
      <div class="source" data-doc="${esc(s.doc)}" data-page="${s.page}" data-chunk="${esc(s.chunk_id)}" tabindex="0">
        <div class="ref">[${s.n}] ${esc(s.doc)} · ${t("ref_page", { page: s.page })}${s.article ? ` · ${esc(t("ref_art", { a: s.article }))}` : ""}</div>
        <div class="snip" dir="auto">${esc(s.text)}</div>
      </div>`).join("")}`;
}

async function runAudit() {
  if (!state.tender) return;
  $("#bpdeOut").innerHTML = `<p class="hint">${t("auditing")}</p>`;
  try {
    state.lastAudit = await api(tUrl("/bpde" + bpdeQuery()));
    $("#exportXlsx").href = tUrl("/bpde.xlsx" + bpdeQuery());
    renderAudit();
  } catch (e) { state.lastAudit = null; $("#bpdeOut").innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
}

const findingText = (f) => {
  if (!f.code) return f.message;
  const p = {};
  for (const [k, v] of Object.entries(f.params || {})) p[k] = typeof v === "number" && k !== "n" ? fmt(v, k === "rate" ? 0 : 2) : v;
  return t(`f_${f.code}`, p);
};
const statusText = (s) => t(`status_${s}`);

function renderAudit() {
  const r = state.lastAudit;
  if (!r) return;
  {
    const count = (lvl) => r.findings.filter((f) => f.level === lvl).length;
    const tt = r.totals;
    $("#bpdeOut").innerHTML = `
      <div class="kpis">
        <div class="kpi"><b>${tt.lines}</b>${t("kpi_lines")}</div>
        <div class="kpi nogo"><b>${count("ALERTE")}</b>${t("kpi_alerts")}</div>
        <div class="kpi warn"><b>${count("VIGILANCE")}</b>${t("kpi_vig")}</div>
      </div>
      ${tt.ht !== null ? `<table class="totals">
        <tr><td>${t("total_ht")}</td><td class="n"><b>${fmt(tt.ht)}</b></td><td>${t("declared", { v: fmt(r.declared.ht) })}</td></tr>
        <tr><td>${t("tva", { rate: fmt(tt.tva_rate, 0) })}</td><td class="n">${fmt(tt.tva)}</td><td>${t("declared", { v: fmt(r.declared.tva) })}</td></tr>
        <tr><td>${t("total_ttc")}</td><td class="n"><b>${fmt(tt.ttc)}</b></td><td>${t("declared", { v: fmt(r.declared.ttc) })}</td></tr></table>`
        : `<p class="hint">${tt.priced_lines ? t("partially_priced") : t("unpriced_note")}</p>`}
      <h3>${t("findings_title")}</h3>
      ${r.findings.map((f) => `<div class="finding ${f.level}" data-page="${f.page ?? ""}">${esc(statusText(f.level))} · ${esc(f.rule)}${f.num ? ` · ${esc(t("price", { num: f.num }))}` : ""} — ${esc(findingText(f))}</div>`).join("") || `<p class="hint">${t("no_findings")}</p>`}
      <h3>${t("lines_title")}</h3>
      <table class="lines"><thead><tr><th>${t("th_num")}</th><th>${t("th_desig")}</th><th>${t("th_unit")}</th><th>${t("th_qty")}</th><th>${t("th_pu")}</th><th title="${esc(t("th_amount_title"))}">${t("th_amount")}</th><th></th></tr></thead><tbody>
      ${r.lines.map((l) => `<tr data-page="${l.page}"><td>${esc(l.num)}</td><td dir="auto">${esc(l.designation)}</td><td>${esc(l.unit)}</td>
        <td class="n">${fmt(l.qty, 3)}</td><td class="n">${fmt(l.pu)}</td><td class="n">${fmt(l.recomputed ?? l.total)}</td>
        <td><span class="st st-${esc(l.status.split(" ")[0])}">${esc(statusText(l.status))}</span></td></tr>`).join("")}
      </tbody></table>`;
    $("#bpdeOut").dataset.doc = r.doc;
  }
}

// ---------- events ----------
$("#tenderSelect").addEventListener("change", (e) => { state.tender = e.target.value; state.doc = null; state.lastAnswer = null; state.lastAudit = null; loadDocs(); $("#answer").innerHTML = ""; $("#bpdeOut").innerHTML = ""; });
// Theme [2026-12-01]: light (default), dark, blue-dark.
function setTheme(v) {
  if (v === "dark" || v === "blue") document.documentElement.dataset.theme = v;
  else { delete document.documentElement.dataset.theme; v = "light"; }
  localStorage.setItem("safqa.theme", v);
  $("#themeSelect").value = v;
}
$("#themeSelect").value = document.documentElement.dataset.theme || "light";
$("#themeSelect").addEventListener("change", (e) => setTheme(e.target.value));
$("#langSelect").addEventListener("change", (e) => { localStorage.setItem("safqa.lang", e.target.value); setLang(e.target.value); });

function setLang(lang) {
  applyLang(lang);
  $("#langSelect").value = LANG;
  renderBadge(); renderDocs(); renderTabs(); showPage(); renderAnswer(); renderAudit(); renderAi();
}
$("#newTender").addEventListener("click", createTender);
$("#fileInput").addEventListener("change", (e) => { upload([...e.target.files]); e.target.value = ""; });
$("#docList").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-doc]"); if (!li) return;
  if (e.target.closest(".del")) { removeDoc(li.dataset.doc); return; }
  if (e.target.closest(".ade")) { adeReadDoc(li.dataset.doc); return; }
  openDoc(li.dataset.doc);
});

// Take a PDF added by mistake out of the tender, after a confirmation [2026-12-01].
async function removeDoc(doc) {
  if (!confirm(t("del_confirm", { doc }))) return;
  try {
    await api(tUrl(`/docs/${encodeURIComponent(doc)}`), { method: "DELETE" });
    if (state.doc === doc) state.doc = null;
    $("#uploadMsg").textContent = t("deleted", { doc });
    await loadTenders(state.tender);
  } catch (e) { $("#uploadMsg").textContent = t("error", { msg: e.message }); }
}
$("#docTabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-doc]"); if (b) openDoc(b.dataset.doc); });
$("#prevPage").addEventListener("click", () => { state.page--; state.chunk = null; showPage(); });
$("#nextPage").addEventListener("click", () => { state.page++; state.chunk = null; showPage(); });
$("#askForm").addEventListener("submit", ask);
$("#question").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) ask(e); });
$("#answer").addEventListener("click", (e) => { const s = e.target.closest(".source"); if (s) openDoc(s.dataset.doc, +s.dataset.page, s.dataset.chunk); });
$("#answer").addEventListener("keydown", (e) => { const s = e.target.closest(".source"); if (s && e.key === "Enter") openDoc(s.dataset.doc, +s.dataset.page, s.dataset.chunk); });
$("#runAudit").addEventListener("click", runAudit);
$("#bpdeOut").addEventListener("click", (e) => {
  const el = e.target.closest("[data-page]"); const doc = $("#bpdeOut").dataset.doc;
  if (el && el.dataset.page && doc) openDoc(doc, +el.dataset.page);
});
document.querySelectorAll(".panel-tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".panel-tabs button").forEach((x) => x.classList.toggle("active", x === b));
  $("#panel-qa").hidden = b.dataset.panel !== "qa";
  $("#panel-bpde").hidden = b.dataset.panel !== "bpde";
}));
$("#exportXlsx").addEventListener("click", (e) => { if (!state.tender) e.preventDefault(); else e.currentTarget.href = tUrl("/bpde.xlsx" + bpdeQuery()); });
$("#bpdeDoc").addEventListener("change", () => { state.lastAudit = null; runAudit(); });

// ---------- AI model panel [2026-11-30] ----------
const ai = { presets: {}, settings: null, envOverride: false };
const LOCAL = ["localhost", "127.0.0.1", "::1", "[::1]"];
const hostOf = (u) => { try { return new URL(u).hostname; } catch (_) { return ""; } };
const isLocalUrl = (u) => LOCAL.includes(hostOf(u));
const aiMsg = (text, cls = "") => { const m = $("#aiMsg"); m.textContent = text; m.className = `msg ${cls}`; };

function renderAi() {
  const sel = $("#aiProvider");
  if (!sel || !Object.keys(ai.presets).length) return;
  const cur = sel.value || ai.settings?.provider || "ollama";
  sel.innerHTML = Object.keys(ai.presets).map((k) => `<option value="${k}">${esc(t(`prov_${k}`))}</option>`).join("");
  sel.value = cur;
  $("#aiNote").textContent = t(`note_${cur}`);
  const url = $("#aiUrl").value.trim();
  const local = isLocalUrl(url);
  $("#aiKeyRow").hidden = local;
  $("#aiConsentRow").hidden = local;
  $("#aiConsentText").textContent = t("ai_consent", { host: hostOf(url) || "…" });
  const s = ai.settings;
  $("#aiKey").placeholder = s?.has_key && s.base_url === url.replace(/\/+$/, "") ? t("ai_key_saved") : "";
  $("#aiEnv").hidden = !ai.envOverride;
  $("#aiCagRow").hidden = !$("#aiCag").checked;
}

async function openAi() {
  aiMsg("");
  try {
    const r = await api("/api/llm");
    ai.presets = r.presets; ai.settings = r.settings; ai.envOverride = r.env_override;
    const s = r.settings;
    $("#aiProvider").value = "";  // let renderAi pick the saved provider
    $("#aiProvider").innerHTML = "";
    $("#aiUrl").value = s?.base_url || r.presets.ollama.base_url;
    $("#aiModel").value = s?.model || "";
    $("#aiKey").value = "";
    $("#aiConsent").checked = !!s?.consent_external;
    $("#aiCag").checked = !!s?.cag;
    $("#aiCtx").value = s?.ctx || "";
    $("#aiModels").innerHTML = "";
    renderAi();
    $("#aiProvider").value = s?.provider || "ollama";
    renderAi();
  } catch (e) { aiMsg(t("error", { msg: e.message }), "warn"); }
  $("#aiDialog").showModal();
}

function aiProviderChanged() {
  const k = $("#aiProvider").value;
  $("#aiUrl").value = ai.presets[k]?.base_url || "";
  $("#aiModel").value = ""; $("#aiKey").value = ""; $("#aiConsent").checked = false;
  $("#aiModels").innerHTML = ""; aiMsg("");
  renderAi();
  (k === "custom" ? $("#aiUrl") : $("#aiModel")).focus();
}

const aiBody = () => ({ provider: $("#aiProvider").value, base_url: $("#aiUrl").value.trim(),
  api_key: $("#aiKey").value.trim() || null });
const JSON_HDR = { "Content-Type": "application/json" };

async function aiBusy(btn, fn) {
  const all = document.querySelectorAll("#aiForm button");
  all.forEach((b) => b.disabled = true); aiMsg(t("ai_working"));
  try { await fn(); } catch (e) { aiMsg(t("error", { msg: e.message }), "warn"); }
  finally { all.forEach((b) => b.disabled = false); }
}

function aiList() {
  return aiBusy($("#aiList"), async () => {
    const r = await api("/api/llm/models", { method: "POST", headers: JSON_HDR, body: JSON.stringify(aiBody()) });
    const stealth = new Set(r.stealth || []);
    ai.context = r.context || {};
    $("#aiModels").innerHTML = r.models.map((m) =>
      `<option value="${esc(m)}"${stealth.has(m) ? ` label="${esc(m)} · ${esc(t("ai_stealth"))}"` : ""}>`).join("");
    aiMsg(r.models.length ? t("ai_models_found", { n: r.models.length }) : t("ai_models_none"), r.models.length ? "ok" : "warn");
    if (r.models.length && !$("#aiModel").value) $("#aiModel").value = r.models[0];
  });
}

function aiSave(ev) {
  ev.preventDefault();
  return aiBusy($("#aiSave"), async () => {
    const ctx = parseInt($("#aiCtx").value, 10);
    const body = { ...aiBody(), model: $("#aiModel").value.trim(), consent: $("#aiConsent").checked,
                   cag: $("#aiCag").checked, ctx: Number.isFinite(ctx) ? ctx : null };
    ai.settings = await api("/api/llm", { method: "PUT", headers: JSON_HDR, body: JSON.stringify(body) });
    $("#aiKey").value = "";
    await loadStatus(); renderAi();
    aiMsg(t("ai_saved", { model: ai.settings.model }), "ok");
  });
}

function aiTest() {
  return aiBusy($("#aiTest"), async () => {
    const r = await api("/api/llm/test", { method: "POST" });
    aiMsg(t("ai_test_ok", { model: r.model, ms: r.ms }), "ok");
  });
}

function aiReset() {
  return aiBusy($("#aiReset"), async () => {
    await api("/api/llm", { method: "DELETE" });
    ai.settings = null;
    $("#aiProvider").value = "ollama"; aiProviderChanged();
    await loadStatus();
    aiMsg(t("ai_reset_done"), "ok");
  });
}

$("#aiBtn").addEventListener("click", openAi);
$("#modeBadge").addEventListener("click", openAi);
$("#aiProvider").addEventListener("change", aiProviderChanged);
// [2026-12-01] whole tender in context: the model list gives each model's context size
const fillCtx = () => { const n = ai.context?.[$("#aiModel").value.trim()]; if (n) $("#aiCtx").value = n; };
$("#aiModel").addEventListener("change", fillCtx);
$("#aiCag").addEventListener("change", () => {
  if ($("#aiCag").checked && !$("#aiCtx").value) { fillCtx(); if (!$("#aiCtx").value) $("#aiCtx").value = 8192; }
  renderAi();
});
$("#aiUrl").addEventListener("input", renderAi);
$("#aiList").addEventListener("click", aiList);
$("#aiForm").addEventListener("submit", aiSave);
$("#aiTest").addEventListener("click", aiTest);
$("#aiReset").addEventListener("click", aiReset);
$("#aiClose").addEventListener("click", () => $("#aiDialog").close());

// ---------- optional LandingAI cloud reader [2026-12-01] ----------
const adeState = { settings: null, perPage: 3 };
function adeMsg(text, cls = "") { const m = $("#adeMsg"); m.textContent = text; m.className = `msg ${cls}`; }
async function openAde() {
  adeMsg("");
  try {
    const r = await api("/api/ade");
    adeState.settings = r.settings; adeState.perPage = r.credits_per_page;
    $("#adeRegion").value = r.settings.region || "eu";
    $("#adeKey").value = "";
    $("#adeKey").placeholder = r.settings.has_key ? t("ade_key_saved") : "";
    $("#adeConsent").checked = !!r.settings.consent;
    $("#adeRemove").hidden = !r.settings.has_key;
  } catch (e) { adeMsg(t("error", { msg: e.message }), "warn"); }
  $("#adeDialog").showModal();
}
async function adeSave(e) {
  e.preventDefault();
  const key = $("#adeKey").value.trim();
  try {
    adeState.settings = await api("/api/ade", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ region: $("#adeRegion").value, api_key: key || null, consent: $("#adeConsent").checked }) });
    $("#adeKey").value = ""; $("#adeKey").placeholder = t("ade_key_saved"); $("#adeRemove").hidden = false;
    adeMsg(t("ade_saved"), "ok");
  } catch (err) { adeMsg(err.message, "warn"); }
}
async function adeRemove() {
  try {
    await api("/api/ade", { method: "DELETE" });
    adeState.settings = null; $("#adeKey").placeholder = ""; $("#adeConsent").checked = false; $("#adeRemove").hidden = true;
    adeMsg(t("ade_removed"), "ok");
  } catch (err) { adeMsg(err.message, "warn"); }
}
async function adeReadDoc(doc) {
  const d = state.docs.find((x) => x.doc === doc);
  if (!d) return;
  if (!adeState.settings) { try { const r = await api("/api/ade"); adeState.settings = r.settings; adeState.perPage = r.credits_per_page; } catch (_) {} }
  if (!adeState.settings?.has_key || !adeState.settings?.consent) { openAde(); return; }
  if (!confirm(t("ade_confirm", { doc, pages: d.pages, credits: d.pages * adeState.perPage }))) return;
  const msg = $("#uploadMsg");
  msg.textContent = t("ade_reading", { doc });
  try {
    const r = await api(tUrl(`/docs/${encodeURIComponent(doc)}/ade`), { method: "POST" });
    msg.textContent = t("ade_done", { doc, chunks: r.chunks, credits: r.credits })
      + (r.ocr_pages.length ? t("ade_left", { pages: r.ocr_pages.join(", ") }) : "");
    await loadDocs();
  } catch (e) { msg.textContent = t("error", { msg: e.message }); }
}
$("#adeBtn").addEventListener("click", openAde);
$("#adeForm").addEventListener("submit", adeSave);
$("#adeRemove").addEventListener("click", adeRemove);
$("#adeClose").addEventListener("click", () => $("#adeDialog").close());

$("#langSelect").innerHTML = Object.entries(LANGS).map(([k, v]) => `<option value="${k}" lang="${k}">${v.name}</option>`).join("");
applyLang(pickLang(null));
$("#langSelect").value = LANG;
loadStatus().then((s) => { if (!localStorage.getItem("safqa.lang") && s.lang) setLang(s.lang); }).catch(() => {});
loadTenders().catch((e) => { $("#uploadMsg").textContent = t("error", { msg: e.message }); });
