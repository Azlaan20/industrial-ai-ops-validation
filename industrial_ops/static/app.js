"use strict";
// All server text is inserted with textContent. Nothing is written to browser storage.
// The online demo sets window.demo to answer requests in the browser, see demo/demo.js.
const demo = window.demo;
const $ = (id) => document.getElementById(id);
const state = { me: null, ref: null, offset: 0, limit: 15, open: null, view: null };

const LABELS = {
  pending_review: "Waiting for review", approved_for_mock_dispatch: "Approved, dispatch pending", rejected: "Rejected",
  mock_dispatched: "Mock dispatched", withdrawn: "Approval withdrawn", dead_letter: "Dispatch failed", routine_review: "Routine review",
  escalated_review: "Escalated review", safety_review: "Safety review", queued: "Waiting", leased: "In progress",
  delivered: "Delivered (mock)", approve: "Approved", reject: "Rejected", correct: "Corrected", order: "Work order written", answered: "Answered with a work order",
};
const label = (v) => LABELS[v] || String(v).replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
const when = (v) => (v ? new Date(v).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "Not set");

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined).map((c) => (c instanceof Node ? c : String(c))));
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  svg.setAttribute("class", "i"); svg.setAttribute("aria-hidden", "true"); use.setAttribute("href", `#i-${name}`);
  svg.append(use); return svg;
}
// A report that was answered with a work order is closed, but nobody turned it down.
const outcome = (i) => (i.order ? "answered" : i.status);
const kindTag = (i) => (i.kind === "order" ? el("span", { class: "tag order" }, "Work order") : null);
const tag = (v) => el("span", { class: `tag ${v}` }, label(v));

let noticeTimer;
function notice(text, problem = false) {
  clearTimeout(noticeTimer);
  if (text && !problem) noticeTimer = setTimeout(() => $("notice").replaceChildren(), 9000);
  $("notice").replaceChildren(...(text ? [el("p", problem ? { class: "problem" } : {}, text)] : []));
}

async function api(path, method = "GET", body, headers = {}) {
  let response;
  try {
    response = await (demo?.fetch || fetch)(`/api/v1${path}`, {
      method, credentials: "same-origin",
      headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(state.me?.csrf ? { "X-CSRF-Token": state.me.csrf } : {}), ...headers },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("The service does not respond. Check that it is running, then try again.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && state.me) signedOut();
    const e = data.error || {};
    const error = new Error([e.message || "The request failed.", ...(e.fields || []).map((f) => `${f.field}: ${f.problem}`)].join(" "));
    error.code = e.code;
    throw error;
  }
  return data;
}
const can = (permission) => state.me?.permissions.includes(permission);
const guarded = (fn) => async (...args) => { try { await fn(...args); } catch (e) { notice(e.message, true); } };

// Navigation

const VIEWS = [["incidents", "Incidents", "incident:read"], ["report", "Report", "incident:submit"], ["jobs", "Jobs", "jobs:read"],
  ["audit", "Audit", "audit:read"], ["metrics", "Metrics", "metrics:read"]];
const LOADERS = { incidents: loadIncidents, jobs: loadJobs, audit: loadAudit, metrics: loadMetrics };

function show(view) {
  state.view = view;
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== `view-${view}`;
  for (const b of $("nav").children) { b.removeAttribute("aria-current"); if (b.dataset.view === view) b.setAttribute("aria-current", "page"); }
  notice("");
  if (LOADERS[view]) guarded(LOADERS[view])();
}

function signedOut() {
  state.me = null; state.open = null; state.seen = null; $("filters").reset();
  $("who").hidden = $("nav").hidden = true;
  for (const id of ["tiles", "list", "detail", "jobs", "audit", "metrics"]) $(id).replaceChildren();
  show("signin");
}

async function signedIn(me) {
  state.me = me;
  state.ref = await api("/reference");
  $("user").textContent = `${me.username} (${label(me.role)})`;
  $("mode").textContent = `${state.ref.embedding_model ? "Embedding model + rules" : "Assessment model missing, reports are not turned into orders"}, ${state.ref.llm ? "local LLM on" : "local LLM off"}`;
  $("assets").replaceChildren(...Object.entries(state.ref.assets).map(([t, type]) => el("option", { value: t }, label(type))));
  $("nav").replaceChildren(...VIEWS.filter(([, , p]) => can(p)).map(([v, text]) => {
    const b = el("button", { type: "button", onclick: () => show(v) }, text); b.prepend(icon(v)); b.dataset.view = v; return b;
  }));
  $("who").hidden = $("nav").hidden = false;
  $("fault").hidden = !(state.ref.demo_faults && can("faults:set"));
  $("detail").replaceChildren(el("p", { class: "empty" }, "Select an incident to see its assessment."));
  show("incidents");
}

// Incidents

function options(id, any, values) {
  $(id).replaceChildren(el("option", { value: "" }, any), ...values.map((v) => el("option", { value: v }, label(v))));
}

async function loadIncidents() {
  const params = new URLSearchParams({ limit: state.limit, offset: state.offset });
  for (const key of ["q", "status", "route", "category", "severity"]) if ($(`f-${key}`).value) params.set(key, $(`f-${key}`).value);
  $("list").setAttribute("aria-busy", "true");
  let data;
  try { [data] = await Promise.all([api(`/incidents?${params}`), loadTiles()]); } finally { $("list").removeAttribute("aria-busy"); }
  const seen = JSON.stringify([data, state.open]);
  if (seen === state.seen) return;
  state.seen = seen;
  const focused = document.activeElement?.closest("#list button")?.dataset.id;
  $("total").textContent = `(${data.total})`;
  $("list").replaceChildren(...data.items.map((i) => {
    const b = el("button", { type: "button", onclick: guarded(() => openIncident(i.id, true)) },
      el("strong", {}, i.summary), el("span", { class: "tags" }, kindTag(i), tag(outcome(i)), tag(i.route), el("span", { class: `tag ${i.severity}` }, `Severity: ${i.severity}`)),
      el("span", { class: "hint" }, `${i.asset}, ${when(i.created_at)}`));
    b.dataset.id = i.id;
    if (i.id === state.open) b.setAttribute("aria-current", "true");
    return el("li", {}, b);
  }));
  if (!data.items.length) {
    const filtered = [...params.keys()].length > 2;
    $("list").append(el("li", { class: "empty" }, filtered ? "No incident matches these filters." : "No incidents yet."));
  }
  if (focused) [...$("list").querySelectorAll("button")].find((b) => b.dataset.id === focused)?.focus();
  $("prev").disabled = state.offset === 0;
  $("next").disabled = state.offset + state.limit >= data.total;
  $("page").textContent = data.total ? `${state.offset + 1} to ${Math.min(state.offset + state.limit, data.total)}` : "";
}

const TILES = [["status", "pending_review"], ["route", "safety_review"], ["status", "mock_dispatched"], ["status", "dead_letter"]];
async function loadTiles() {
  if (!can("metrics:read")) return;
  const m = await api("/metrics");
  const focused = document.activeElement?.closest(".tile")?.dataset.value;
  $("tiles").replaceChildren(...TILES.map(([field, value]) => {
    const on = $(`f-${field}`).value === value;
    const b = el("button", { type: "button", class: `tile ${value}`, "aria-pressed": on, onclick: () => {
      $(`f-${field}`).value = on ? "" : value; state.offset = 0; guarded(loadIncidents)();
    } }, el("b", {}, m[`by_${field}`][value] || 0), " ", el("span", {}, label(value)));
    b.dataset.value = value;
    return b;
  }));
  if (focused) [...$("tiles").children].find((b) => b.dataset.value === focused)?.focus();
}

const MODE_TEXT = {
  work_order: "Checked against the closed list of work orders", rules: "Keyword rules", embeddings: "Local embedding model with rules", "+llm": "checked quotes from the local LLM",
  "+llm_failed": "local LLM failed, rules used", "+llm_no_valid_claims": "local LLM gave no valid quote, rules used", "+llm_skipped": "local LLM not asked",
};
function modeText(mode) {
  const at = mode.indexOf("+");
  return at < 0 ? MODE_TEXT[mode] || mode : `${MODE_TEXT[mode.slice(0, at)]}, ${MODE_TEXT[mode.slice(at)] || mode.slice(at)}`;
}
const pairs = (items) => el("dl", {}, ...items.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));

// Where the incident stands: reported, assessed, decided, dispatched.
function progress(i) {
  const decision = i.decisions.filter((d) => d.action !== "correct").at(-1), order = i.kind === "order";
  const step = (cls, title, text) => el("li", { class: cls }, el("span", { class: "dot" }, cls === "done" ? icon("check") : cls === "stop" ? icon("cross") : null), el("b", {}, title), el("span", {}, text));
  const dispatch = {
    mock_dispatched: ["done", "Delivered (mock)"], dead_letter: ["stop", "Failed, attempts used up"],
    approved_for_mock_dispatch: ["now", i.job?.attempts ? `Attempt ${i.job.attempts} of ${i.job.max_attempts}` : "Waiting for the worker"], rejected: ["", i.order ? "See the work order" : "Not needed"],
  }[i.status] || ["", order ? "Needs an approval" : "Needs a work order"];
  return el("ol", { class: "steps", "aria-label": "Progress" }, step("done", order ? "Written" : "Reported", when(i.created_at)), step("done", order ? "Checked" : "Assessed", order ? "Only choices from the list" : label(i.route)),
    decision ? step(decision.action === "reject" && !i.order ? "stop" : "done", "Decision", `${label(i.order ? "order" : decision.action)} by ${decision.actor}`) : step("now", "Decision", order ? "A second person" : i.required_role === "safety_reviewer" ? "Safety reviewer" : "Reviewer"),
    step(dispatch[0], "Dispatch", dispatch[1]));
}

async function openIncident(id, focus = false) {
  $("detail").setAttribute("aria-busy", "true");
  let i, history;
  try {
    [i, history] = await Promise.all([api(`/incidents/${id}`), can("audit:read") ? api(`/incidents/${id}/audit`) : null]);
  } finally { $("detail").removeAttribute("aria-busy"); }
  state.open = id; state.job = i.job && `${i.job.state} ${i.job.attempts}`; state.watch = i.status === "approved_for_mock_dispatch";
  for (const b of $("list").querySelectorAll("button")) b.dataset.id === id ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current");
  const a = i.assessment, redacted = Boolean(i.redacted_at), order = i.kind === "order";
  const jump = (id, text) => el("button", { type: "button", class: "quiet", onclick: guarded(() => openIncident(id, true)) }, text);
  const parts = [
    el("h2", {}, el("span", { class: "tagline" }, i.asset), " ", el("span", { class: "count" }, a.asset_type ? label(a.asset_type) : "")),
    el("p", { class: "report" }, i.summary),
    el("div", { class: "tags" }, kindTag(i), tag(outcome(i)), tag(i.route), el("span", { class: `tag ${i.severity}` }, `Severity: ${i.severity}`), tag(i.category)),
    progress(i),
  ];
  if (i.order) parts.push(el("p", {}, `A work order answers this report. It is now: ${label(i.order.status).toLowerCase()}. `, jump(i.order.id, "Open work order")));
  if (i.origin_id) parts.push(el("p", {}, "This order answers a report. ", jump(i.origin_id, "Open report")));
  if (i.duplicate_of) parts.push(el("p", {}, "This looks like an earlier report. ", jump(i.duplicate_of, "Open earlier report")));
  if (!redacted) {
    if (i.status === "pending_review") parts.push(reviewPart(i));
    parts.push(el("h3", {}, order ? "Limits of every work order" : "Recommended next step"), el("p", {}, a.recommendation));
    if (a.flags.length) parts.push(el("h3", {}, "Why this needs attention"), el("ul", { class: "flags" }, ...a.flags.map((f) => el("li", {}, state.ref.flags[f] || f))));
    if (!order) parts.push(el("h3", {}, "What the documents say"));
    if (order) { /* An order comes from a list. There is nothing to look up. */ } else if (a.claims.length) {
      const titles = Object.fromEntries(a.citations.map((c) => [c.chunk_id, c]));
      parts.push(...a.claims.map((c) => el("blockquote", {}, c.text, el("cite", {}, `${titles[c.chunk_id]?.title || ""}, ${titles[c.chunk_id]?.section || ""} [${c.chunk_id}]`))));
    } else {
      parts.push(el("p", { class: "hint" }, a.abstained ? "No statement is shown because the case is unclear, unsupported or not allowed." : "No passage was a clear enough match to quote. The ranked passages are listed below."));
    }
    if (a.citations.length) {
      parts.push(el("h3", {}, a.abstained ? "Closest passages, not verified as relevant" : "Ranked passages"), ...a.citations.map((c) => el("details", {},
        el("summary", {}, `${c.rank}. ${c.section} [${c.chunk_id}]`), el("p", {}, c.text),
        pairs([["Document", `${c.title}, version ${c.version}`], ["Origin", c.kind === "public" ? "Public document" : "Synthetic, written for this demo"], ["Licence", c.licence],
          ...(c.source_url ? [["Source", el("a", { href: c.source_url, rel: "noreferrer noopener", target: "_blank" }, c.source_url)]] : []),
          ["Match", c.similarity === null ? `Term coverage ${c.coverage.toFixed(2)}` : `Similarity ${c.similarity.toFixed(2)}`]]))));
    }
    parts.push(el("h3", {}, "How this was assessed"), pairs([["Method", modeText(a.mode)],
      ...(a.model.failure ? [["LLM problem", label(a.model.failure)]] : []), ...(a.model.name ? [["LLM", a.model.name]] : []),
      ...(order ? [] : [["Classification score", `${a.confidence.toFixed(2)} (not a probability)`]]), ["Versions", `Engine ${a.engine_version}, policy ${a.policy_version}`], ["Received", when(i.created_at)]]));
  }
  if (i.decisions.length) {
    parts.push(el("h3", {}, "Decisions"), ...i.decisions.map((d) => el("blockquote", {}, d.reason, el("cite", {}, `${label(d.changes?.work_order ? "order" : d.action)} by ${d.actor} (${label(d.actor_role)}), ${when(d.created_at)}`))));
  }
  if (i.job) parts.push(el("h3", {}, "Mock dispatch"), pairs([["State", label(i.job.state)], ["Attempts", `${i.job.attempts} of ${i.job.max_attempts}`],
    ...(i.job.state === "queued" ? [["Next attempt", when(i.job.next_attempt_at)]] : []), ...(i.job.last_error ? [["Last error", i.job.last_error]] : [])]));
  if (history) parts.push(el("details", {}, el("summary", {}, `History (${history.length})`), auditTable(history)));
  $("detail").replaceChildren(...parts);
  if (focus) $("detail").focus();
}

function reviewPart(i) {
  const order = i.kind === "order", box = (...content) => el("div", { class: "review" }, ...content);
  if (!can("incident:decide")) return box(el("p", {}, order ? "A second person has to approve this work order." : "A reviewer has to decide on this incident."));
  if (!i.you_can_decide) {
    return box(el("p", {}, i.required_role === "safety_reviewer" ? "Only a safety reviewer can decide on this incident."
      : order ? "You wrote this order or the report behind it. Another person has to approve it." : "You cannot decide on this incident."));
  }
  const button = (action, text, cls, disabled) => {
    const b = el("button", { type: "button", class: cls, onclick: () => openDecision(i, action, text) }, text);
    b.disabled = Boolean(disabled); return b;
  };
  if (order) return box(el("div", { class: "actions" }, button("approve", "Approve work order", "", !i.approvable), button("reject", "Reject", "danger")));
  return box(el("div", { class: "actions" }, button("order", "Write work order", "", !i.orderable), button("correct", "Correct", "quiet"), button("reject", "Reject", "danger")),
    el("p", {}, i.orderable ? "The report itself can never be approved. Its wording is not checked well enough for that, only a work order can go out."
      : "Policy does not allow a work order for this report. Reject it, or correct it if the category or tag is wrong."));
}

function openDecision(i, action, text) {
  const dialog = $("decide"), lists = state.ref.orders;
  $("decide-title").textContent = text;
  $("decide-info").textContent = `${i.asset}: ${i.summary}`;
  $("correct-fields").hidden = action !== "correct";
  $("order-fields").hidden = action !== "order";
  $("c-category").replaceChildren(...["maintenance", "quality", "safety", "unknown"].map((c) => el("option", { value: c, ...(c === i.category ? { selected: "" } : {}) }, label(c))));
  $("c-asset").value = i.asset;
  if (action === "order") {
    const parts = lists.parts[i.asset] || {}, name = (t) => t.replace(/^./, (c) => c.toUpperCase());
    for (const [id, choices] of [["o-task", lists.tasks], ["o-part", parts], ["o-finding", lists.findings]]) {
      $(id).replaceChildren(...Object.entries(choices).map(([v, t]) => el("option", { value: v }, name(t.replace("{part}", "part")))));
    }
  }
  $("reason").value = $("decide-error").textContent = "";
  $("decide-submit").textContent = text;
  $("decide-submit").disabled = false;
  $("decide-form").onsubmit = async (event) => {
    event.preventDefault();
    const body = { action, reason: $("reason").value, expected_version: i.version };
    if (action === "correct") {
      if ($("c-category").value !== i.category) body.category = $("c-category").value;
      if ($("c-asset").value.trim().toUpperCase() !== i.asset) body.asset = $("c-asset").value.trim();
      if (!body.category && !body.asset) { $("decide-error").textContent = "Change the category or the equipment tag."; return; }
    }
    if (action === "order") body.work_order = { task: $("o-task").value, part: $("o-part").value, finding: $("o-finding").value };
    $("decide-submit").disabled = true;
    try {
      const found = await api(`/incidents/${i.id}/decisions`, "POST", body);
      dialog.close();
      await Promise.all([loadIncidents(), openIncident(found.order?.id || i.id, true)]);
      notice({ approve: "Approved. The mock dispatch job is waiting.", reject: "Rejected.", correct: "Corrected and assessed again.", order: "Work order written. A second person has to approve it." }[action]);
    } catch (e) {
      $("decide-error").textContent = e.message;
      $("decide-submit").disabled = false;
      if (e.code === "stale_version" || e.code === "conflict") guarded(openIncident)(i.id);
    }
  };
  dialog.showModal();
}

// Jobs, audit, metrics

function table(head, rows) {
  return el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { scope: "col" }, h)))), el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c) => el("td", {}, c)))))));
}
const openLink = (id) => el("button", { type: "button", class: "quiet", onclick: guarded(async () => { show("incidents"); await openIncident(id, true); }) }, "Open incident");

async function loadJobs() {
  const jobs = await api("/jobs");
  $("jobs").replaceChildren(jobs.length ? table(["State", "Attempts", "Next attempt", "Last error", "Actions"], jobs.map((j) => [
    tag(j.state), `${j.attempts} of ${j.max_attempts}${j.redrives ? `, restarted ${j.redrives}x` : ""}`, j.state === "queued" ? when(j.next_attempt_at) : "None", j.last_error || "None",
    el("div", { class: "actions" }, openLink(j.incident_id), j.state === "dead_letter" && can("jobs:redrive")
      ? el("button", { type: "button", onclick: guarded(async () => {
        await api(`/jobs/${j.id}/redrive`, "POST", { reason: "Restarted from the dashboard after a failed dispatch" }); await loadJobs(); notice("The job was restarted.");
      }) }, "Restart job") : null)])) : el("p", { class: "empty" }, "No jobs yet. A job starts when a second person approves a work order."));
}

function auditTable(rows) {
  return table(["Time", "Event", "By", "Details"], rows.map((r) => [when(r.created_at), r.event, r.actor,
    Object.entries(r.details).filter(([, v]) => v !== null && v !== "" && !(typeof v === "object" && !Object.keys(v).length)).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join("; ")]));
}
async function loadAudit() {
  const [rows, chain] = await Promise.all([api("/audit?limit=100"), api("/audit/verification")]);
  $("chain").textContent = chain.intact ? `Hash chain intact across ${chain.entries} entries. The latest 100 are shown.` : `Hash chain broken at entry ${chain.first_broken_seq}.`;
  $("chain").classList.toggle("problem", !chain.intact);
  $("audit").replaceChildren(rows.length ? auditTable(rows) : el("p", { class: "empty" }, "No entries yet."));
}

async function loadMetrics() {
  const m = await api("/metrics");
  const group = (title, counts, total) => el("div", { class: "card" }, el("h3", {}, title), ...(Object.keys(counts).length ? Object.entries(counts).map(([k, v]) =>
    el("div", { class: `meter ${k}` }, el("span", {}, title === "Assessment method" ? modeText(k) : label(k)), el("span", {}, v), el("progress", { max: total || 1, value: v, "aria-label": `${label(k)}: ${v} of ${total}` })))
    : [el("p", { class: "empty" }, "No data yet.")]));
  const sum = (o) => Object.values(o).reduce((a, b) => a + b, 0);
  $("metrics").replaceChildren(
    el("p", { class: "hint" }, `Counted from ${demo ? "the demo data in this page" : "the local database"} at ${when(m.generated_at)}. Accuracy figures are in EVALUATION.md and are not live values.`),
    el("div", { class: "tiles" }, ...[[m.incidents, "Incidents"], [m.assessment_ms.median === null ? "None" : `${m.assessment_ms.median.toFixed(0)} ms`, "Median assessment time"],
      [m.mock_executions, "Mock executions"], [m.repeat_deliveries_refused, "Repeat deliveries refused"]].map(([v, t]) => el("div", { class: "tile" }, el("b", {}, v), el("span", {}, t)))),
    el("div", { class: "grid" },
      group("Status", m.by_status, m.incidents), group("Review route", m.by_route, m.incidents), group("Severity", m.by_severity, m.incidents),
      group("Category", m.by_category, m.incidents), group("Dispatch jobs", m.jobs, sum(m.jobs)), group("Assessment method", m.by_mode, m.incidents),
      el("div", { class: "card" }, el("h3", {}, "Operations"), pairs([["Possible duplicates", m.flagged_duplicates], ["Median time to decision", m.median_seconds_to_decision === null ? "No decisions yet" : `${m.median_seconds_to_decision.toFixed(1)} s`],
        ["Slowest assessment", m.assessment_ms.slowest === null ? "No data yet" : `${m.assessment_ms.slowest.toFixed(1)} ms`]]))));
}

// Keep the open page current. A decision form or a reviewer's open incident is never replaced under their hands.
let refreshing = false;
async function refresh() {
  if (refreshing || !state.me || document.hidden || $("decide").open) return;
  refreshing = true;
  try {
    if (state.view === "incidents") {
      await loadIncidents();
      if (state.watch && state.open) {
        const i = await api(`/incidents/${state.open}`);
        if (state.view === "incidents" && i.id === state.open && `${i.job?.state} ${i.job?.attempts}` !== state.job) await openIncident(i.id);
      }
    } else if (state.view === "jobs" && !$("jobs").contains(document.activeElement)) await loadJobs();
  } catch { /* the next manual action reports the problem */ } finally { refreshing = false; }
}
setInterval(refresh, 4000);

// Start

const dark = matchMedia("(prefers-color-scheme: dark)");
$("theme").addEventListener("click", () => {
  const root = document.documentElement;
  root.dataset.theme = (root.dataset.theme || (dark.matches ? "dark" : "light")) === "dark" ? "light" : "dark";
});
$("outage").addEventListener("click", guarded(async () => {
  await api("/demo/fault", "PUT", { mode: "fail", count: 4 });
  notice("The next four deliveries will fail. Approve a work order to watch it.");
}));

options("f-status", "Any status", ["pending_review", "approved_for_mock_dispatch", "mock_dispatched", "rejected", "dead_letter"]);
options("f-route", "Any review", ["routine_review", "escalated_review", "safety_review"]);
options("f-category", "Any category", ["maintenance", "quality", "safety", "unknown"]);
options("f-severity", "Any severity", ["critical", "high", "medium", "low", "undetermined"]);

let timer;
$("filters").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { state.offset = 0; guarded(loadIncidents)(); }, 250); });
$("filters").addEventListener("submit", (e) => e.preventDefault());
$("prev").addEventListener("click", () => { state.offset = Math.max(0, state.offset - state.limit); guarded(loadIncidents)(); });
$("next").addEventListener("click", () => { state.offset += state.limit; guarded(loadIncidents)(); });
$("decide-cancel").addEventListener("click", () => $("decide").close());
$("signout").addEventListener("click", guarded(async () => { await api("/session", "DELETE"); signedOut(); }));
$("signin").addEventListener("submit", guarded(async (event) => {
  event.preventDefault();
  const me = await api("/session", "POST", { username: $("username").value, password: $("password").value });
  $("password").value = "";
  await signedIn(me);
}));
let reportKey = crypto.randomUUID();
$("report").addEventListener("input", () => { reportKey = crypto.randomUUID(); });
$("report").addEventListener("submit", guarded(async (event) => {
  event.preventDefault();
  const button = event.submitter; if (button) button.disabled = true;
  try {
    // The key only changes when the text changes, so a double click or a retry cannot create a second incident.
    const result = await api("/incidents", "POST", { asset: $("asset").value, summary: $("summary").value }, { "Idempotency-Key": reportKey });
    $("report").reset(); reportKey = crypto.randomUUID(); state.offset = 0;
    show("incidents"); await openIncident(result.incident.id, true);
    notice(`Report saved. ${label(result.incident.route)} is needed before anything is dispatched.`);
  } finally { if (button) button.disabled = false; }
}));

(async () => {
  if (demo) { show("signin"); return demo.start({ $, el, signedIn, guarded }); }
  try { const me = await fetch("/api/v1/session", { credentials: "same-origin" }); if (me.ok) return await signedIn(await me.json()); } catch { /* the sign-in form handles this */ }
  show("signin");
})();
