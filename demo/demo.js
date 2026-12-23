"use strict";
// Online demo: answers the dashboard's requests inside this page. Nothing is sent anywhere and a reload starts again.
// The assessments in data.json were calculated beforehand by the real engine. The rules below mirror industrial_ops/store.py.
window.demo = (() => {
  const MAX_ATTEMPTS = 4, GENESIS = "0".repeat(64);
  const incidents = new Map(), audit = [], idempotency = new Map();
  let data, me = null, outage = 0, clock = null, turn = Promise.resolve();

  const now = () => clock ?? Date.now();
  const iso = (ms) => (ms === null ? null : new Date(ms).toISOString());
  const refuse = (status, code, message) => { throw Object.assign(new Error(message), { status, code }); };
  const canonical = (v) => (Array.isArray(v) ? `[${v.map(canonical).join(",")}]` : v && typeof v === "object"
    ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(",")}}` : JSON.stringify(v ?? null));
  const digest = async (text) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)))].map((b) => b.toString(16).padStart(2, "0")).join("");
  const link = (prev, e) => digest(canonical([prev, e.incident_id, e.event, e.actor, canonical(e.details), e.created_at]));

  async function log(incident_id, event, actor, details) {
    const entry = { seq: audit.length + 1, incident_id, event, actor, details, created_at: iso(now()), prev_hash: audit.at(-1)?.hash ?? GENESIS };
    entry.hash = await link(entry.prev_hash, entry);
    audit.push(entry);
  }
  async function verify() {
    let prev = GENESIS;
    for (const e of audit) {
      if (e.prev_hash !== prev || e.hash !== await link(prev, e)) return { intact: false, entries: e.seq - 1, first_broken_seq: e.seq };
      prev = e.hash;
    }
    return { intact: true, entries: audit.length, head: prev };
  }

  // Assessments are stored with passage IDs only, so that the file stays small.
  function unpack(a) {
    return { ...a, citations: a.citations.map((c, n) => ({ rank: n + 1, chunk_id: c.id, ...data.passages[c.id], similarity: c.similarity, coverage: c.coverage })) };
  }
  function apply(i, packed) {
    const a = unpack(packed);
    Object.assign(i, { assessment: a, flags: a.flags });
    for (const k of ["category", "severity", "route", "required_role", "approvable", "orderable", "abstained", "mode"]) i[k] = a[k];
  }
  const touch = (i, status) => { i.status = status ?? i.status; i.version += 1; i.updated_at = iso(now()); };

  async function create(actor, report, asset) {
    const i = { id: crypto.randomUUID(), kind: "report", work_order: null, origin_id: null, order: null, report, submitted_by: actor.username, channel: "dashboard", summary: report.summary, asset, status: "pending_review", version: 1,
      duplicate_of: [...incidents.values()].find((o) => o.report === report && o.status !== "rejected")?.id ?? null, created_at: iso(now()), updated_at: iso(now()), redacted_at: null, decisions: [], job: null };
    let a = report.assessment;
    if (i.duplicate_of) a = { ...a, flags: [...a.flags, "possible_duplicate"].sort(), route: a.route === "routine_review" ? "escalated_review" : a.route };
    apply(i, a);
    incidents.set(i.id, i);
    await log(i.id, "incident.created", actor.username, { category: i.category, severity: i.severity, route: i.route, flags: i.flags, citations: i.assessment.citations.map((c) => c.chunk_id) });
    return i;
  }

  async function decide(actor, i, body) {
    const safety = i.required_role === "safety_reviewer";
    if (i.submitted_by === actor.username) refuse(403, "forbidden", "You cannot decide on your own report.");
    if (safety && actor.role !== "safety_reviewer") refuse(403, "forbidden", "Your role does not allow this action.");
    if (i.status !== "pending_review") refuse(409, "conflict", "This incident is no longer waiting for a decision.");
    if (i.version !== body.expected_version) refuse(409, "stale_version", "The incident changed since you opened it. Reload it and decide again.");
    if (body.reason.trim().length < 12) refuse(422, "invalid_request", "The reason needs at least 12 characters.");
    if (body.action === "approve" && i.kind !== "order") refuse(409, "conflict", "A report in free words cannot be approved. Answer it with a work order.");
    if (["correct", "order"].includes(body.action) && i.kind !== "report") refuse(409, "conflict", "This is possible for reports only.");
    if (body.action === "approve" && i.origin_id && find(i.origin_id).submitted_by === actor.username) refuse(403, "forbidden", "You cannot decide on your own report.");
    if (body.action === "approve" && !i.approvable) refuse(409, "conflict", "Policy does not allow approval of this incident.");
    if (body.action === "order") {
      if (!i.orderable) refuse(409, "conflict", "Policy does not allow a work order for this report.");
      const { tasks, parts, findings } = data.reference.orders, o = body.work_order;
      if (!(o.task in tasks && o.part in (parts[i.asset] || {}) && o.finding in findings)) refuse(409, "conflict", "This work order is not in the closed list.");
    }
    let corrected;
    if (body.action === "correct") {
      const asset = body.asset?.toUpperCase();
      if (asset && body.category) refuse(422, "demo_limit", "This online demo can change the category or the tag, not both at once. The installed version can.");
      corrected = asset ? i.report.assets[asset] : i.asset === i.report.asset ? i.report.categories[body.category] : null;
      if (!corrected) refuse(422, "demo_limit", "This online demo has no assessment for that combination. The installed version calculates it.");
      // A correction may add safety requirements. It cannot take them away.
      if (safety && corrected.required_role !== "safety_reviewer") corrected = { ...corrected, required_role: "safety_reviewer", route: "safety_review", orderable: false, flags: [...new Set([...corrected.flags, "safety_hazard"])].sort() };
      // What the text itself asks for stays blocked, whatever the category or tag is changed to.
      const kept = i.flags.filter((f) => f === "safety_defeat_request" || f === "suspicious_input");
      if (kept.length) corrected = { ...corrected, orderable: false, abstained: true, claims: [], flags: [...new Set([...corrected.flags, ...kept])].sort() };
      if (asset) i.asset = asset;
    }
    const decision = { id: crypto.randomUUID(), action: body.action, actor: actor.username, actor_role: actor.role, reason: body.reason.trim(), changes: body.action === "order" ? { work_order: body.work_order } : {}, created_at: iso(now()) };
    i.decisions.push(decision);
    if (body.action === "order") decision.action = "reject";
    const event = { approve: "review.approved", reject: "review.rejected", correct: "review.corrected", order: "review.answered_with_order" }[body.action];
    if (corrected) { apply(i, corrected); touch(i); } else touch(i, body.action === "approve" ? "approved_for_mock_dispatch" : "rejected");
    if (body.action === "approve") {
      i.job = { id: crypto.randomUUID(), incident_id: i.id, state: "queued", attempts: 0, max_attempts: MAX_ATTEMPTS, redrives: 0, next_attempt_at: iso(now()), last_error: null, updated_at: iso(now()) };
    }
    const order = body.action === "order" ? await createOrder(actor, i, body.work_order) : null;
    await log(i.id, event, actor.username, { decision_id: decision.id, reason: decision.reason, role: actor.role, ...(order ? { order_id: order.id } : {}) });
    return order;
  }

  // The complete text of an order comes from the closed list, never from the report.
  async function createOrder(actor, report, choice) {
    const { tasks, parts, findings, limits } = data.reference.orders;
    const a = { ...data.order_assessment, asset_type: data.reference.assets[report.asset], category: choice.task === "quality_check" ? "quality" : "maintenance", recommendation: limits };
    const i = { id: crypto.randomUUID(), kind: "order", work_order: choice, origin_id: report.id, order: null, report: null, submitted_by: actor.username, channel: "review",
      summary: `${tasks[choice.task].replace("{part}", parts[report.asset][choice.part])}. Reported: ${findings[choice.finding]}.`, asset: report.asset, status: "pending_review", version: 1,
      duplicate_of: null, created_at: iso(now()), updated_at: iso(now()), redacted_at: null, decisions: [], job: null };
    apply(i, a);
    incidents.set(i.id, i);
    report.order = i;
    await log(i.id, "order.created", actor.username, { work_order: choice, asset: i.asset, origin_id: report.id });
    return i;
  }

  // One worker step: deliver the next due job, or fail it while an outage is simulated.
  async function tick() {
    const i = [...incidents.values()].find((o) => o.job?.state === "queued" && Date.parse(o.job.next_attempt_at) <= now());
    if (!i) return;
    const job = i.job;
    job.attempts += 1; job.updated_at = iso(now());
    await log(i.id, "job.claimed", "worker-1", { job_id: job.id, attempt: job.attempts });
    if (outage > 0) {
      outage -= 1; job.last_error = "simulated downstream outage";
      if (job.attempts >= MAX_ATTEMPTS) {
        job.state = "dead_letter"; touch(i, "dead_letter");
        await log(i.id, "job.dead_letter", "worker", { job_id: job.id, attempts: job.attempts, error: job.last_error });
      } else {
        const ceiling = 2000 * 2 ** (job.attempts - 1);
        job.next_attempt_at = iso(now() + ceiling / 2 + Math.random() * ceiling / 2);
        await log(i.id, "job.retry_scheduled", "worker-1", { job_id: job.id, attempt: job.attempts, error: job.last_error, next_attempt_at: job.next_attempt_at });
      }
    } else {
      job.state = "delivered"; job.last_error = null; touch(i, "mock_dispatched");
      await log(i.id, "job.mock_delivered", "worker-1", { job_id: job.id, attempt: job.attempts, real_world_effect: false });
    }
  }

  const count = (list, key) => list.reduce((o, x) => { const k = key(x); if (k) o[k] = (o[k] || 0) + 1; return o; }, {});
  const middle = (v) => (v.length ? v.sort((a, b) => a - b)[Math.floor(v.length / 2)] : null);
  function metrics() {
    const all = [...incidents.values()], times = all.map((i) => i.assessment.elapsed_ms);
    const closed = all.map((i) => i.decisions.filter((d) => d.action !== "correct")[0] && (Date.parse(i.decisions.filter((d) => d.action !== "correct")[0].created_at) - Date.parse(i.created_at)) / 1000).filter((v) => v !== undefined);
    return { generated_at: iso(now()), incidents: all.length, by_status: count(all, (i) => i.status), by_severity: count(all, (i) => i.severity), by_category: count(all, (i) => i.category),
      by_route: count(all, (i) => i.route), by_mode: count(all, (i) => i.mode), jobs: count(all, (i) => i.job?.state), flagged_duplicates: all.filter((i) => i.duplicate_of).length,
      mock_executions: all.filter((i) => i.status === "mock_dispatched").length, repeat_deliveries_refused: 0, median_seconds_to_decision: middle(closed),
      assessment_ms: { median: middle(times), slowest: Math.max(...times) } };
  }

  const identity = (name) => { const role = data.roles[name]; return { username: name, role, permissions: data.permissions[role], csrf: "demo" }; };
  const find = (id) => incidents.get(id) ?? refuse(404, "not_found", "There is no incident with this ID.");
  const need = (permission) => { if (!me?.permissions.includes(permission)) refuse(403, "forbidden", "Your role does not allow this action."); };
  const linked = (i) => (i.order ? { id: i.order.id, status: i.order.status } : null);
  const brief = ({ report, decisions, job, assessment, ...rest }) => ({ ...rest, order: linked(rest) });

  async function answer(method, url, body, headers) {
    const path = url.pathname.replace(/^\/api\/v1/, ""), q = url.searchParams, part = path.split("/");
    if (path === "/session") { me = null; return null; }
    if (!me) refuse(401, "unauthenticated", "Choose a role first.");
    if (path === "/reference") { need("incident:read"); return data.reference; }
    if (path === "/metrics") { need("metrics:read"); return metrics(); }
    if (path === "/incidents" && method === "GET") {
      need("incident:read");
      const text = (q.get("q") || "").toLowerCase(), limit = Number(q.get("limit")), offset = Number(q.get("offset"));
      const hits = [...incidents.values()].filter((i) => ["status", "route", "category", "severity"].every((k) => !q.get(k) || i[k] === q.get(k)) && `${i.summary}\n${i.asset}`.toLowerCase().includes(text))
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      return { items: hits.slice(offset, offset + limit).map(brief), total: hits.length, limit, offset };
    }
    if (path === "/incidents") {
      need("incident:submit");
      const key = headers["Idempotency-Key"], known = idempotency.get(key);
      if (known) return { incident: brief(find(known)), created: false };
      const report = data.reports.find((r) => r.summary.toLowerCase() === body.summary.trim().toLowerCase()), asset = body.asset.trim().toUpperCase();
      if (!report || asset !== report.asset) refuse(422, "demo_limit", "This online demo cannot assess your own text, because no server is behind it. Pick one of the prepared reports below, or install the project to write your own.");
      const i = await create(me, report, asset);
      idempotency.set(key, i.id);
      return { incident: brief(i), created: true };
    }
    if (part[1] === "incidents") {
      const i = find(part[2]);
      if (part[3] === "audit") { need("audit:read"); return audit.filter((e) => e.incident_id === i.id); }
      if (part[3] === "decisions") { need("incident:decide"); await decide(me, i, body); }
      else need("incident:read");
      const { report, ...rest } = i;
      return { ...rest, order: linked(i), you_can_decide: me.permissions.includes("incident:decide") && i.submitted_by !== me.username && !(i.origin_id && find(i.origin_id).submitted_by === me.username) && i.status === "pending_review" && (i.required_role !== "safety_reviewer" || me.role === "safety_reviewer") };
    }
    if (path === "/audit") { need("audit:read"); return audit.slice(-100).reverse(); }
    if (path === "/audit/verification") { need("audit:read"); return verify(); }
    if (path === "/jobs") { need("jobs:read"); return [...incidents.values()].map((i) => i.job).filter(Boolean).sort((a, b) => b.updated_at.localeCompare(a.updated_at)); }
    if (part[1] === "jobs" && part[3] === "redrive") {
      need("jobs:redrive");
      const i = [...incidents.values()].find((o) => o.job?.id === part[2]) ?? refuse(404, "not_found", "There is no job with this ID.");
      if (i.job.state !== "dead_letter") refuse(409, "conflict", "Only dead-letter jobs can be restarted.");
      Object.assign(i.job, { state: "queued", attempts: 0, redrives: i.job.redrives + 1, next_attempt_at: iso(now()), updated_at: iso(now()) });
      touch(i, "approved_for_mock_dispatch");
      await log(i.id, "job.redriven", me.username, { job_id: i.job.id, reason: body.reason });
      return i.job;
    }
    if (path === "/demo/fault") { need("faults:set"); outage = body.count; return body; }
    return refuse(404, "not_found", "Not part of the online demo.");
  }

  // Requests and worker steps run one after another, like the database transactions they stand for.
  const queue = (work) => { const result = turn.then(work); turn = result.catch(() => {}); return result; };
  async function respond(path, options = {}) {
    try {
      const result = await queue(() => answer(options.method || "GET", new URL(path, "http://demo.invalid"), options.body && JSON.parse(options.body), options.headers || {}));
      return new Response(result === null ? null : JSON.stringify(result), { status: result === null ? 204 : 200 });
    } catch (e) {
      if (!e.status) throw e;
      return new Response(JSON.stringify({ error: { code: e.code, message: e.message } }), { status: e.status });
    }
  }

  async function replayHistory() {
    const opened = Date.now();
    for (const report of [...data.reports].filter((r) => r.minutes_ago).sort((a, b) => b.minutes_ago - a.minutes_ago)) {
      clock = opened - report.minutes_ago * 60000;
      const i = await create(identity("operator"), report, report.asset);
      if (!report.decision) continue;
      clock += report.decision.after_minutes * 60000;
      const { by, action, reason, work_order, second } = report.decision;
      const order = await decide(identity(by), i, { action, reason, work_order, expected_version: i.version });
      if (!order || !second) continue;
      clock += second.after_minutes * 60000;
      await decide(identity(second.by), order, { action: "approve", reason: second.reason, expected_version: order.version });
      outage = report.decision.outage ? MAX_ATTEMPTS : 0;
      while (order.job?.state === "queued") { clock = Math.max(clock + 1000, Date.parse(order.job.next_attempt_at)); await tick(); }
    }
    outage = 0; clock = null;
  }

  async function start({ $, el, signedIn, guarded }) {
    const card = $("signin-card");
    const loading = el("p", { class: "hint" }, "Loading the demo.");
    card.replaceChildren(el("h2", {}, "Choose a role"), loading);
    try {
      data = await (await fetch("data.json")).json();
    } catch {
      loading.textContent = "The demo data could not be loaded. Reload the page to try again.";
      return;
    }
    await replayHistory();
    const about = { reviewer: ["Reviewer", "Answer routine reports with a work order"], safety: ["Safety reviewer", "Decide on hazards, approve orders as the second person"],
      operator: ["Operator", "File a report and follow it"], admin: ["Administrator", "Simulate an outage, restart failed jobs"] };
    loading.replaceWith(el("div", { class: "roles" }, ...Object.entries(about).map(([name, [title, text]]) =>
      el("button", { type: "button", onclick: guarded(async () => { me = identity(name); await signedIn(me); }) }, el("strong", {}, title), el("span", {}, text)))),
    el("p", { class: "hint" }, "Runs entirely in your browser and starts again when you reload. The assessments were calculated by the real engine beforehand. ",
      el("a", { href: "https://github.com/Azlaan20/industrial-ai-ops-validation" }, "Source and installation")));

    $("report").after(el("div", { class: "examples" }, el("h3", {}, "Prepared reports"), ...data.reports.filter((r) => !r.minutes_ago).map((r) =>
      el("button", { type: "button", class: "quiet", onclick: () => { $("asset").value = r.asset; $("summary").value = r.summary; $("report").dispatchEvent(new Event("input")); } }, `${r.asset}: ${r.summary}`))));
    const tamper = el("button", { type: "button", class: "quiet", onclick: () => {
      audit[Math.floor(audit.length / 2)].details.reason = "rewritten afterwards";
      document.querySelector('nav button[data-view="audit"]').click();
    } }, "Tamper with an old entry");
    $("chain").after(el("div", { class: "actions" }, tamper, el("span", { class: "hint" }, "Changes one entry behind the application's back. The hash chain shows it.")));
    setInterval(() => queue(tick), 1000);
  }

  return { fetch: respond, start };
})();
