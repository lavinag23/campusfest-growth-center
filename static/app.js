/* CampusFest Growth Center front-end (vanilla JS). */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const state = { asof: null, meta: null, camps: null, charts: {}, chat: [], tab: "overview", seq: 0, pending: new Set() };
// track in-flight saves so a refresh never reads data from before a save landed
function track(promise) { state.pending.add(promise); promise.finally(() => state.pending.delete(promise)); return promise; }

const fmt = (n, d = 0) => (n === null || n === undefined || Number.isNaN(n)) ? "—" : Number(n).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
const inr = (n) => (n === null || n === undefined) ? "—" : "₹" + fmt(n);
const pct = (n, d = 1) => (n === null || n === undefined) ? "—" : (n * 100).toFixed(d) + "%";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && !(o.body instanceof FormData)) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(o.body); }
  const tok = localStore("adminToken"); if (tok) o.headers["X-Admin-Token"] = tok;
  const r = await fetch(path, o);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
}
function localStore(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 2200); }
const q = () => state.asof ? `asof=${state.asof}` : "";
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const PALETTE = ["#4f46e5", "#0ea5e9", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#ec4899", "#14b8a6", "#64748b"];

function chart(id, cfg) {
  if (state.charts[id]) state.charts[id].destroy();
  Chart.defaults.color = cssVar("--muted"); Chart.defaults.borderColor = cssVar("--line");
  cfg.options = Object.assign({ responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } } }, cfg.options || {});
  state.charts[id] = new Chart($("#" + id), cfg);
}

/* ---------------------------------------------------------------- boot */
async function boot() {
  state.meta = await api("/api/meta");
  const saved = localStore("asof");
  state.asof = saved || state.meta.event.history_end;
  const inp = $("#asof"); inp.min = state.meta.event.history_start; inp.max = state.meta.event.history_end; inp.value = state.asof;
  inp.addEventListener("change", () => setAsof(inp.value));
  $("#asofPreset").addEventListener("change", (e) => { if (e.target.value) { setAsof(e.target.value); e.target.value = ""; } });
  $$("#tabs button").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));
  document.addEventListener("click", (e) => { const g = e.target.closest("[data-goto]"); if (g) { e.preventDefault(); showTab(g.dataset.goto); } });
  $("#aiProvider").textContent = state.meta.ai_provider ? `Connected · ${state.meta.ai_provider === "anthropic" ? "Claude (Anthropic)" : "Gemini"} · live data tools` : "Not configured — set ANTHROPIC_API_KEY or GEMINI_API_KEY";
  setupChat(); setupForms();
  const t = localStore("tab"); if (t) showTab(t);
  await refresh();
}
function setAsof(v) { state.asof = v; $("#asof").value = v; localStore("asof", v); refresh(); }
function showTab(t) {
  state.tab = t; localStore("tab", t);
  $$("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === t));
  $$(".tab").forEach(s => s.classList.toggle("active", s.id === "tab-" + t));
  refresh();
}
async function refresh() {
  const my = ++state.seq;
  document.body.dataset.loading = "1";      // cleared only when the newest refresh has fully rendered
  try {
    if (state.pending.size) await Promise.allSettled([...state.pending]);
    const camps = await api(`/api/campaigns?${q()}`);
    if (my !== state.seq) return;          // a newer refresh started: drop this stale one
    state.camps = camps;
    fillCampaignSelects();
    const t = state.tab;
    if (t === "overview") await renderOverview();
    if (t === "campaigns") await renderCampaigns();
    if (t === "diagnose") await renderDiagnose();
    if (t === "execution") await renderExecution();
    if (t === "data") await renderData();
  } catch (e) { toast("Error: " + e.message); console.error(e); }
  finally { if (my === state.seq) document.body.dataset.loading = "0"; }
}
function fillCampaignSelects() {
  const opts = state.camps.campaigns.map(c => `<option value="${c.campaign_id}">${esc(c.campaign_name)}</option>`).join("");
  for (const [id, first] of [["#funnelCampaign", "All campaigns"], ["#taskFilterCampaign", "All campaigns"], ["#dailyCampaign", "All campaigns"]]) {
    const el = $(id); const v = el.value; el.innerHTML = `<option value="">${first}</option>` + opts; el.value = v;
  }
}

/* ---------------------------------------------------------------- overview */
async function renderOverview() {
  const my = state.seq;
  const [k, ts, pr] = await Promise.all([api(`/api/kpis?${q()}`), api(`/api/timeseries?${q()}`), api(`/api/projection?${q()}`)]);
  if (my !== state.seq) return;
  const t = k.targets || {}; const pv = k.progress_vs_target || {};
  const bar = (p) => { const c = p >= 1 ? "good" : p >= .8 ? "warn" : "bad"; return `<div class="bar ${c}"><i style="width:${Math.min(100, (p || 0) * 100)}%"></i></div>`; };
  $("#kpis").innerHTML = [
    ["Verified unique visitors", fmt(k.verified_unique_external_visitors), `goal ${fmt(t.unique_external_visitors_goal)} · ${pct(pv.visitors_pct, 0)}`, bar(pv.visitors_pct), `${fmt(k.registered_visitors)} registered + ${fmt(k.walk_in_visitors)} walk-ins`],
    ["Registered people", fmt(k.registered_external_people), `goal ${fmt(t.registration_goal)} · ${pct(pv.registrations_pct, 0)}`, bar(pv.registrations_pct), `${fmt(k.status_breakdown.confirmed)} confirmed · ${fmt(k.status_breakdown.cancelled)} cancelled`],
    ["Identified people", fmt(k.identified_external_people), `goal ${fmt(t.identified_external_people_goal)} · ${pct(pv.identified_people_pct, 0)}`, bar(pv.identified_people_pct), `lead→registration ${pct(k.lead_to_registration_rate)}`],
    ["Marketing spend", inr(k.marketing_spend_inr), `budget ${inr(t.marketing_budget_inr)} · ${pct(pv.budget_used_pct, 0)} used`, bar(pv.budget_used_pct > 1 ? 0.5 : 1), `${inr(pv.budget_remaining_inr)} remaining`],
    ["Show-up rate", k.show_up_rate_of_registrations === null ? "pre-event" : pct(k.show_up_rate_of_registrations), "registered people who attended", "", k.show_up_rate_of_confirmed === null ? "event has not started at this date" : `${pct(k.show_up_rate_of_confirmed)} of confirmed`],
    ["Cost per visitor", k.cost_per_verified_visitor_inr === null ? "—" : inr(k.cost_per_verified_visitor_inr), `per registration ${inr(k.cost_per_registration_inr)}`, "", `per identified person ${inr(k.cost_per_identified_person_inr)}`],
  ].map(([l, v, s, b, s2]) => `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div>${b}<div class="s">${s2}</div></div>`).join("");
  $("#targetVersion").textContent = t.target_version ? `${t.target_version} (from ${t.effective_at.slice(0, 10)})` : "no target";
  await renderFunnel();
  chart("trendChart", { type: "line", data: { labels: ts.dates, datasets: [
    { label: "Registrations (cumulative)", data: ts.cumulative_registrations, borderColor: PALETTE[0], pointRadius: 0, tension: .2 },
    { label: "Identified people", data: ts.cumulative_identified_people, borderColor: PALETTE[1], pointRadius: 0, tension: .2 },
    { label: "Target pace (linear to event)", data: ts.registration_target_linear_pace, borderColor: PALETTE[8], borderDash: [5, 4], pointRadius: 0 },
    { label: "Verified visitors", data: ts.cumulative_verified_visitors, borderColor: PALETTE[3], pointRadius: 0 },
  ] }, options: { scales: { x: { ticks: { maxTicksLimit: 8 } } }, interaction: { mode: "index", intersect: false } } });
  chart("spendChart", { type: "line", data: { labels: ts.dates, datasets: [
    { label: "Cumulative spend ₹", data: ts.cumulative_spend_inr, borderColor: PALETTE[2], backgroundColor: PALETTE[2] + "22", fill: true, pointRadius: 0 },
    { label: "Approved budget ₹", data: ts.budget_inr, borderColor: PALETTE[4], borderDash: [5, 4], pointRadius: 0, stepped: true },
  ] }, options: { scales: { x: { ticks: { maxTicksLimit: 8 } } }, interaction: { mode: "index", intersect: false } } });
  const gap = pr.projected_visitor_gap_vs_goal;
  $("#projection").innerHTML = `<div class="proj-grid">
    <div class="proj"><div class="note">Projected final registrations</div><div class="v">${fmt(pr.projected_final_registrations)}</div><div class="note">goal ${fmt(pr.registration_goal)} · run-rate ${fmt(pr.registration_run_rate_per_day, 1)}/day · ${pr.days_left_for_registration} days left${pr.required_registrations_per_day_to_hit_goal ? ` · need ${fmt(pr.required_registrations_per_day_to_hit_goal, 1)}/day` : ""}</div></div>
    <div class="proj"><div class="note">Projected unique visitors</div><div class="v">${fmt(pr.projected_unique_visitors)} <span class="pill ${gap >= 0 ? "good" : "bad"}">${gap >= 0 ? "+" : ""}${fmt(gap)} vs goal</span></div><div class="note">${esc(pr.visitor_projection_basis)}</div></div>
    <div class="proj"><div class="note">Projected total spend</div><div class="v">${inr(pr.projected_total_spend_inr)}</div><div class="note">budget ${inr(pr.budget_inr)} · headroom ${inr(pr.projected_budget_headroom_inr)}</div></div>
    <div class="proj"><div class="note">Capacity check (2 days)</div><div class="v">${pr.capacity_check.within_capacity ? "OK" : "Over"}</div><div class="note">${fmt(pr.capacity_check.projected_visitors)} vs ${fmt(pr.capacity_check.two_day_gate_capacity)} gate capacity (assumed)</div></div>
  </div><p class="note">Assumptions: show rate ${pct(pr.assumptions.assumed_show_rate, 0)}, walk-ins ${pct(pr.assumptions.assumed_walk_in_share, 0)}, registration closes ${pr.assumptions.registration_close}, ${pr.assumptions.lookback_days}-day run-rate. Edit in Data &amp; Assumptions.</p>`;
}
async function renderFunnel() {
  const cid = $("#funnelCampaign").value;
  const f = await api(`/api/funnel?${q()}&campaign_id=${cid}`);
  const plat = f.stages.filter(s => s.kind === "platform"); const pers = f.stages.filter(s => s.kind !== "platform");
  const maxP = Math.max(1, ...plat.map(s => s.value)); const maxQ = Math.max(1, ...pers.map(s => s.value));
  $("#funnel").innerHTML = f.stages.map(s => {
    const w = s.kind === "platform" ? s.value / maxP : s.value / maxQ;
    const cv = s.conversion_from_previous === null || s.stage.startsWith("Identified") ? "" : pct(s.conversion_from_previous);
    return `<div class="funnel-row ${s.kind}"><div>${esc(s.stage)}</div><div class="fb"><i style="width:${(w * 100).toFixed(1)}%"></i></div><div class="num">${fmt(s.value)}</div><div class="cv">${cv}</div></div>`;
  }).join("");
  $("#funnelNote").textContent = f.note + " Grey bars are anonymous platform events (scaled separately).";
}
$("#funnelCampaign").addEventListener("change", renderFunnel);

/* ---------------------------------------------------------------- campaigns */
const vclass = (v) => v.startsWith("scale") ? "v-scale" : v.startsWith("keep") ? "v-keep" : v.startsWith("fix") ? "v-fix" : v.startsWith("stop") ? "v-stop" : "v-insufficient";
async function renderCampaigns() {
  const c = state.camps; const p = c.portfolio;
  const cols = [["Campaign", r => `<b>${esc(r.campaign_name)}</b><div class="note">${r.campaign_id} · ${esc(r.owner_name)}</div>`],
    ["Status", r => `<select class="mini" data-cstatus="${r.campaign_id}">${["active", "scaling", "paused", "stopped"].map(s => `<option ${s === r.status ? "selected" : ""}>${s}</option>`).join("")}</select>`],
    ["Verdict", r => `<span class="verdict ${vclass(r.recommendation.verdict)}" title="${esc(r.recommendation.reasons.join("\n"))}">${r.recommendation.verdict}</span>`],
    ["Spend", r => inr(r.spend_inr), 1], ["Planned budget", r => `<input class="mini" style="width:90px" type="number" step="1000" data-cbudget="${r.campaign_id}" value="${r.planned_budget_inr ?? ""}" placeholder="—">`],
    ["Leads", r => fmt(r.identified_leads), 1], ["Regs", r => fmt(r.registrations), 1], ["Lead→Reg", r => pct(r.lead_to_registration), 1],
    ["Cancel", r => pct(r.cancel_rate), 1], ["Opt-out", r => pct(r.opt_out_rate), 1], ["Visitors", r => fmt(r.verified_visitors), 1],
    ["Show-up", r => pct(r.show_up_rate), 1], ["₹/Reg", r => inr(r.cost_per_registration_inr), 1], ["₹/Exp. attendee", r => inr(r.cost_per_expected_attendee_inr), 1],
    ["Regs 7d (prev)", r => `${fmt(r.regs_last_7d)} (${fmt(r.regs_prev_7d)})`, 1]];
  const body = c.campaigns.map(r => `<tr class="clickable" data-cid="${r.campaign_id}">${cols.map(([, f, n]) => `<td class="${n ? "n" : ""}">${f(r)}</td>`).join("")}</tr>`).join("");
  const foot = `<tr><td><b>Portfolio</b></td><td></td><td></td><td class="n"><b>${inr(p.spend_inr)}</b></td><td></td><td></td><td class="n"><b>${fmt(p.registrations)}</b></td><td class="n">${pct(p.lead_to_registration)}</td><td class="n">${pct(p.cancel_rate)}</td><td class="n">${pct(p.opt_out_rate)}</td><td class="n">${fmt(p.verified_visitors_attributed)}</td><td class="n">${pct(p.show_up_rate)}</td><td class="n">${inr(p.cost_per_registration_inr)}</td><td class="n">${inr(p.cost_per_expected_attendee_inr)}</td><td></td></tr>`;
  $("#campTable").innerHTML = `<thead><tr>${cols.map(([h, , n]) => `<th class="${n ? "n" : ""}">${h}</th>`).join("")}</tr></thead><tbody>${body}${foot}</tbody>`;
  $$("[data-cstatus]").forEach(s => s.addEventListener("change", async (e) => { e.stopPropagation(); await track(api(`/api/campaigns/${s.dataset.cstatus}`, { method: "PATCH", body: { status: s.value } })); toast("Status saved"); refresh(); }));
  $$("[data-cbudget]").forEach(s => s.addEventListener("change", async () => { await track(api(`/api/campaigns/${s.dataset.cbudget}`, { method: "PATCH", body: { planned_budget_inr: s.value === "" ? null : parseInt(s.value) } })); toast("Planned budget saved"); }));
  $$("#campTable select, #campTable input").forEach(el => el.addEventListener("click", e => e.stopPropagation()));
  $$("#campTable tr.clickable").forEach(tr => tr.addEventListener("click", () => campaignDetail(tr.dataset.cid)));
  const names = c.campaigns.map(r => r.campaign_name);
  chart("cpaChart", { type: "bar", data: { labels: names, datasets: [{ label: "₹ per expected attendee", data: c.campaigns.map(r => r.cost_per_expected_attendee_inr), backgroundColor: c.campaigns.map(r => ({ "v-scale": "#10b981", "v-keep": "#0ea5e9", "v-fix": "#f59e0b", "v-stop": "#ef4444" }[vclass(r.recommendation.verdict)] || "#94a3b8")) }] },
    options: { indexAxis: "y", plugins: { legend: { display: false } } } });
  const ts = await api(`/api/timeseries?${q()}`); const w = ts.weekly_registrations_by_campaign;
  const nameOf = Object.fromEntries(c.campaigns.map(r => [r.campaign_id, r.campaign_name]));
  chart("weeklyChart", { type: "bar", data: { labels: w.weeks, datasets: Object.entries(w.series).map(([cid, d], i) => ({ label: nameOf[cid] || cid, data: d, backgroundColor: PALETTE[i % PALETTE.length] })) },
    options: { scales: { x: { stacked: true }, y: { stacked: true } } } });
}
async function campaignDetail(cid) {
  const r = state.camps.campaigns.find(x => x.campaign_id === cid);
  const f = await api(`/api/funnel?${q()}&campaign_id=${cid}`);
  openModal(`<h3>${esc(r.campaign_name)} <span class="verdict ${vclass(r.recommendation.verdict)}">${r.recommendation.verdict}</span></h3>
    <p class="note">${esc(r.channel)} · owner ${esc(r.owner_name)}</p>
    <ul>${r.recommendation.reasons.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
    <table>${f.stages.map(s => `<tr><td>${esc(s.stage)}</td><td class="n">${fmt(s.value)}</td><td class="n">${s.conversion_from_previous === null ? "" : pct(s.conversion_from_previous)}</td></tr>`).join("")}</table>
    <div class="form" style="margin-top:12px">
      <label>Owner <input id="cdOwner" value="${esc(r.owner_name)}"></label>
      <label>Decision note <textarea id="cdNote" rows="2">${esc(r.decision_note || "")}</textarea></label>
    </div>
    <div class="row" style="margin-top:12px;justify-content:flex-end"><button class="btn ghost" onclick="closeModal()">Close</button><button class="btn" id="cdSave">Save</button></div>`);
  $("#cdSave").onclick = async () => { await api(`/api/campaigns/${cid}`, { method: "PATCH", body: { owner_name: $("#cdOwner").value, decision_note: $("#cdNote").value } }); closeModal(); toast("Campaign saved"); refresh(); };
}

/* ---------------------------------------------------------------- diagnose */
async function renderDiagnose() {
  const my = state.seq;
  const b = await api(`/api/bottlenecks?${q()}`);
  if (my !== state.seq) return;
  $("#overallFindings").innerHTML = b.overall.map(x => `<li>${esc(x)}</li>`).join("");
  $("#findings").innerHTML = b.findings.length ? b.findings.map(f => `<div class="finding ${f.weakest_stage === "momentum" ? "mom" : ""}"><b>${esc(f.campaign_name)}</b> — ${esc(f.weakest_stage)}<br>${esc(f.evidence)}</div>`).join("") : `<p class="note">No stage is more than 10% below portfolio average.</p>`;
  const lanes = { "scale": [], "keep": [], "fix": [], "stop / cut": [] };
  state.camps.campaigns.forEach(r => { const v = r.recommendation.verdict; (lanes[v] || (lanes[v] = [])).push(r); });
  $("#decisionBoard").innerHTML = Object.entries(lanes).map(([v, rs]) => `<div class="lane"><h4><span class="verdict ${vclass(v)}">${v}</span> <span class="note">${rs.length}</span></h4>${rs.map(r => `<div class="dcard"><b>${esc(r.campaign_name)}</b><div>${inr(r.cost_per_expected_attendee_inr)} / exp. attendee · ${fmt(r.registrations)} regs</div><div class="note">${esc(r.recommendation.reasons[0] || "")}</div><div class="row" style="margin-top:6px"><button class="btn ghost mini" data-mktask="${r.campaign_id}" data-verdict="${v}">→ Create task</button></div></div>`).join("") || '<div class="note">—</div>'}</div>`).join("");
  $$("[data-mktask]").forEach(bn => bn.addEventListener("click", () => {
    const r = state.camps.campaigns.find(x => x.campaign_id === bn.dataset.mktask);
    const verb = { "scale": "Scale", "keep": "Maintain", "fix": "Fix", "stop / cut": "Cut spend on" }[bn.dataset.verdict] || "Review";
    taskForm({ title: `${verb} ${r.campaign_name}`, campaign_id: r.campaign_id, owner_name: r.owner_name, priority: bn.dataset.verdict === "keep" ? "low" : "high",
      description: r.recommendation.reasons.join("; ") });
  }));
  if (!$("#allocOut").innerHTML) runAlloc();
}
async function runAlloc() {
  const a = await api(`/api/allocate?amount=${$("#allocAmount").value}&saturation=${$("#allocSat").value}&${q()}`);
  if (a.error) { $("#allocOut").innerHTML = `<p class="note">${esc(a.error)}</p>`; return; }
  $("#allocOut").innerHTML = `<table><thead><tr><th>Campaign</th><th class="n">Allocate</th><th class="n">+ attendees</th><th class="n">current ₹/att.</th></tr></thead><tbody>${a.allocation.filter(x => x.allocated_inr > 0).map(x => `<tr><td>${esc(x.campaign_name)}</td><td class="n">${inr(x.allocated_inr)}</td><td class="n">${fmt(x.expected_incremental_attendees, 0)}</td><td class="n">${inr(x.current_cost_per_expected_attendee_inr)}</td></tr>`).join("")}</tbody></table>
  <p><b>≈ ${fmt(a.total_expected_incremental_attendees, 0)} incremental attendees</b> for ${inr(a.amount_inr)}</p><p class="note">${esc(a.assumption)}</p>`;
}
$("#allocBtn").addEventListener("click", runAlloc);

/* ---------------------------------------------------------------- execution */
async function renderExecution() {
  const my = state.seq;
  const [tasks, act] = await Promise.all([api("/api/tasks"), api("/api/activity?limit=80")]);
  if (my !== state.seq) return;
  const owners = [...new Set([...tasks.map(t => t.owner_name).filter(Boolean), ...state.camps.campaigns.map(c => c.owner_name)])].sort();
  const fo = $("#taskFilterOwner"); const ov = fo.value; fo.innerHTML = `<option value="">All owners</option>` + owners.map(o => `<option>${esc(o)}</option>`).join(""); fo.value = ov;
  const fc = $("#taskFilterCampaign").value;
  const vis = tasks.filter(t => (!fo.value || t.owner_name === fo.value) && (!fc || t.campaign_id === fc));
  const lanes = [["todo", "To do"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];
  $("#kanban").innerHTML = lanes.map(([k, l]) => `<div class="lane"><h4>${l} <span class="note">${vis.filter(t => t.status === k).length}</span></h4>${vis.filter(t => t.status === k).map(taskCard).join("") || '<div class="note">—</div>'}</div>`).join("");
  $$("[data-tstatus]").forEach(s => s.addEventListener("change", async () => { await track(api(`/api/tasks/${s.dataset.tstatus}`, { method: "PATCH", body: { status: s.value } })); toast("Task updated"); renderExecution(); }));
  $$("[data-tedit]").forEach(b => b.addEventListener("click", () => taskForm(tasks.find(t => t.id == b.dataset.tedit))));
  $$("[data-tdel]").forEach(b => b.addEventListener("click", async () => { if (confirm("Delete this task?")) { await api(`/api/tasks/${b.dataset.tdel}`, { method: "DELETE" }); renderExecution(); } }));
  $("#activityTable").innerHTML = `<thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Entity</th><th>Detail</th></tr></thead><tbody>${act.map(a => `<tr><td>${esc(a.at)}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td>${esc(a.entity)}</td><td style="white-space:normal">${esc(a.detail)}</td></tr>`).join("")}</tbody>`;
}
function taskCard(t) {
  const overdue = t.status !== "done" && t.due_date && t.due_date < state.asof;
  return `<div class="tcard ${overdue ? "overdue" : ""}"><div class="tt">${esc(t.title)}</div><div>${esc(t.description || "")}</div>
  <div class="meta"><span class="pill ${t.priority === "high" ? "bad" : t.priority === "medium" ? "warn" : ""}">${t.priority}</span>${t.source === "ai" ? '<span class="pill src-ai">AI</span>' : ""}<span>👤 ${esc(t.owner_name || "unassigned")}</span><span>📅 ${esc(t.due_date || "—")}${overdue ? " (overdue)" : ""}</span>${t.campaign_name ? `<span>📣 ${esc(t.campaign_name)}</span>` : ""}</div>
  <div class="row" style="margin-top:6px"><select data-tstatus="${t.id}">${["todo", "in_progress", "blocked", "done"].map(s => `<option ${s === t.status ? "selected" : ""}>${s}</option>`).join("")}</select><button class="btn ghost mini" data-tedit="${t.id}">Edit</button><button class="btn ghost mini" data-tdel="${t.id}">Delete</button><span class="note">#${t.id}</span></div></div>`;
}
$("#taskFilterOwner").addEventListener("change", renderExecution);
$("#taskFilterCampaign").addEventListener("change", renderExecution);
function taskForm(t = {}) {
  const copts = `<option value="">— none —</option>` + state.camps.campaigns.map(c => `<option value="${c.campaign_id}" ${c.campaign_id === t.campaign_id ? "selected" : ""}>${esc(c.campaign_name)}</option>`).join("");
  openModal(`<h3>${t.id ? "Edit task #" + t.id : "New task"}</h3><div class="form">
    <label>Title <input id="tfTitle" value="${esc(t.title || "")}"></label>
    <label>Description / success KPI <textarea id="tfDesc" rows="3">${esc(t.description || "")}</textarea></label>
    <label>Campaign <select id="tfCamp">${copts}</select></label>
    <label>Owner <input id="tfOwner" value="${esc(t.owner_name || "")}"></label>
    <label>Due date <input id="tfDue" type="date" value="${esc(t.due_date || "")}"></label>
    <label>Priority <select id="tfPrio">${["high", "medium", "low"].map(p => `<option ${p === (t.priority || "medium") ? "selected" : ""}>${p}</option>`).join("")}</select></label>
  </div><div class="row" style="margin-top:12px;justify-content:flex-end"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn" id="tfSave">Save</button></div>`);
  $("#tfSave").onclick = async () => {
    const body = { title: $("#tfTitle").value, description: $("#tfDesc").value, campaign_id: $("#tfCamp").value || null, owner_name: $("#tfOwner").value, due_date: $("#tfDue").value || null, priority: $("#tfPrio").value };
    if (!body.title) return toast("Title required");
    if (t.id) await api(`/api/tasks/${t.id}`, { method: "PATCH", body }); else await api("/api/tasks", { method: "POST", body });
    closeModal(); toast("Task saved"); if (state.tab === "execution") renderExecution();
  };
}

/* ---------------------------------------------------------------- data */
async function renderData() {
  const my = state.seq;
  const [targets, meta, daily, dq] = await Promise.all([api("/api/targets"), api("/api/meta"), api(`/api/daily?campaign_id=${$("#dailyCampaign").value}`), api("/api/data-quality")]);
  if (my !== state.seq) return;
  state.meta = meta;
  $("#targetsTable").innerHTML = `<thead><tr><th>Version</th><th>Effective</th><th class="n">People</th><th class="n">Registrations</th><th class="n">Visitors</th><th class="n">Budget</th><th></th></tr></thead><tbody>${targets.map(t => `<tr><td>${esc(t.target_version)}</td><td>${esc(t.effective_at)}</td><td class="n">${fmt(t.identified_external_people_goal)}</td><td class="n">${fmt(t.registration_goal)}</td><td class="n">${fmt(t.unique_external_visitors_goal)}</td><td class="n">${inr(t.marketing_budget_inr)}</td><td>${targets.length > 1 ? `<button class="btn ghost mini" data-tdelv="${esc(t.effective_at)}" title="Delete this target version">✕</button>` : ""}</td></tr>`).join("")}</tbody>`;
  $$("[data-tdelv]").forEach(b => b.addEventListener("click", async () => { if (!confirm("Delete this target version?")) return; await track(api(`/api/targets/${encodeURIComponent(b.dataset.tdelv)}`, { method: "DELETE" })); toast("Target version deleted"); refresh(); }));
  $("#settings").innerHTML = meta.settings.map(s => `<div class="setting"><b>${esc(s.key)}</b><input data-setting="${esc(s.key)}" value="${esc(s.value)}"><span class="note">${esc(s.description)}</span></div>`).join("");
  $$("[data-setting]").forEach(i => i.addEventListener("change", async () => { await track(api(`/api/settings/${i.dataset.setting}`, { method: "PUT", body: { value: i.value } })); toast("Assumption saved — projections updated"); }));
  const R = meta.rules;
  $("#rules").innerHTML = `Cost per expected attendee (CPEA) vs portfolio: <b>Scale</b> ≤ ${R.scale_cpea_ratio}x with lead→registration ≥ 95% of portfolio and no quality flag · <b>Fix</b> ≥ ${R.fix_cpea_ratio}x or any quality flag · <b>Stop/cut</b> ≥ ${R.stop_cpea_ratio}x AND a quality flag · quality flag = cancel or opt-out rate ≥ ${R.quality_flag_ratio}x portfolio, or show-up &lt; 0.8x portfolio · fewer than ${R.min_regs_for_decision} registrations = insufficient data.`;
  const cols = ["impressions", "clicks", "reported_reach", "landing_page_sessions", "registration_starts", "marketing_spend_inr"];
  $("#dailyTable").innerHTML = `<thead><tr><th>Date</th><th>Campaign</th>${cols.map(c => `<th class="n">${c.replace(/_/g, " ")}</th>`).join("")}<th>Platform</th><th></th></tr></thead><tbody>${daily.map(r => `<tr><td>${esc(String(r.activity_date).slice(0, 10))}</td><td>${esc(r.campaign_name)}</td>${cols.map(c => `<td class="n" contenteditable data-aid="${esc(r.activity_id)}" data-col="${c}">${r[c]}</td>`).join("")}<td class="note">${esc(r.platform)}</td><td><button class="btn ghost mini" data-ddel="${esc(r.activity_id)}">✕</button></td></tr>`).join("")}</tbody>`;
  $$("#dailyTable td[contenteditable]").forEach(td => {
    td.dataset.orig = td.textContent;
    const save = async () => { const v = td.textContent.trim().replace(/[,₹]/g, ""); if (v === td.dataset.orig) return; if (!/^-?\d+$/.test(v)) { toast("Whole number required"); td.textContent = td.dataset.orig; return; }
      td.dataset.orig = v; await track(api(`/api/daily/${encodeURIComponent(td.dataset.aid)}`, { method: "PATCH", body: { [td.dataset.col]: parseInt(v) } })); toast("Saved — analytics updated"); };
    td.addEventListener("blur", save); td.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); td.blur(); } });
  });
  $$("[data-ddel]").forEach(b => b.addEventListener("click", async () => { if (confirm("Delete this daily record?")) { await api(`/api/daily/${encodeURIComponent(b.dataset.ddel)}`, { method: "DELETE" }); renderData(); } }));
  $("#dq").innerHTML = `<table><tr><td>Duplicate import rows removed</td><td>${Object.entries(dq.duplicate_import_rows_removed).map(([k, v]) => `${k}: ${v}`).join(" · ")}</td></tr>
    <tr><td>People by type</td><td>${Object.entries(dq.people_by_type).map(([k, v]) => `${k}: ${v}`).join(" · ")}</td></tr>
    <tr><td>Vendor credit rows (negative spend)</td><td>${dq.negative_spend_rows_vendor_credits}</td></tr>
    <tr><td>Unattributed walk-in people</td><td>${dq.unattributed_walk_in_people}</td></tr></table><ul>${dq.notes.map(n => `<li class="note">${esc(n)}</li>`).join("")}</ul>`;
  $("#dbInfo").textContent = `Database: ${meta.db} · data version ${meta.data_version}${meta.reset_protected ? " · admin token required for reset/import" : ""}`;
}
$("#dailyCampaign").addEventListener("change", () => renderData());

function setupForms() {
  $("#newTaskBtn").onclick = () => taskForm({});
  $("#newCampaignBtn").onclick = () => {
    openModal(`<h3>New campaign</h3><div class="form">
      <label>Name <input id="ncName"></label><label>Channel <input id="ncChannel" placeholder="e.g. whatsapp_communities"></label>
      <label>Owner <input id="ncOwner"></label><label>Target audience <input id="ncAud"></label><label>Objective <input id="ncObj"></label>
      <label>Planned budget ₹ <input id="ncBudget" type="number" step="1000"></label></div>
      <div class="row" style="margin-top:12px;justify-content:flex-end"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn" id="ncSave">Create</button></div>`);
    $("#ncSave").onclick = async () => { if (!$("#ncName").value) return toast("Name required");
      await api("/api/campaigns", { method: "POST", body: { campaign_name: $("#ncName").value, channel: $("#ncChannel").value || "other", owner_name: $("#ncOwner").value || "Unassigned", target_audience: $("#ncAud").value, objective: $("#ncObj").value, planned_budget_inr: $("#ncBudget").value ? parseInt($("#ncBudget").value) : null } });
      closeModal(); toast("Campaign created"); refresh(); };
  };
  $("#newDailyBtn").onclick = () => {
    const copts = state.camps.campaigns.map(c => `<option value="${c.campaign_id}" ${c.campaign_id === $("#dailyCampaign").value ? "selected" : ""}>${esc(c.campaign_name)}</option>`).join("");
    openModal(`<h3>Add daily marketing record</h3><div class="form"><label>Campaign <select id="ndCamp">${copts}</select></label><label>Date <input id="ndDate" type="date" value="${state.asof}"></label>
      ${["impressions", "clicks", "reported_reach", "landing_page_sessions", "registration_starts", "marketing_spend_inr"].map(c => `<label>${c.replace(/_/g, " ")} <input type="number" id="nd_${c}" value="0"></label>`).join("")}</div>
      <div class="row" style="margin-top:12px;justify-content:flex-end"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn" id="ndSave">Add</button></div>`);
    $("#ndSave").onclick = async () => { const body = { campaign_id: $("#ndCamp").value, activity_date: $("#ndDate").value };
      ["impressions", "clicks", "reported_reach", "landing_page_sessions", "registration_starts", "marketing_spend_inr"].forEach(c => body[c] = parseInt($("#nd_" + c).value || "0"));
      await api("/api/daily", { method: "POST", body }); closeModal(); toast("Record added — analytics updated"); refresh(); };
  };
  $("#newTargetBtn").onclick = () => {
    openModal(`<h3>New target version</h3><div class="form"><label>Version label <input id="ntV" value="Manual revision"></label><label>Effective from <input id="ntD" type="date" value="${state.asof}"></label>
      <label>Identified people goal <input id="ntP" type="number" value="3600"></label><label>Registration goal <input id="ntR" type="number" value="3200"></label>
      <label>Unique visitors goal <input id="ntVis" type="number" value="2200"></label><label>Marketing budget ₹ <input id="ntB" type="number" value="300000"></label></div>
      <div class="row" style="margin-top:12px;justify-content:flex-end"><button class="btn ghost" onclick="closeModal()">Cancel</button><button class="btn" id="ntSave">Save</button></div>`);
    $("#ntSave").onclick = async () => { await api("/api/targets", { method: "POST", body: { target_version: $("#ntV").value, effective_at: $("#ntD").value + "T09:00:00", identified_external_people_goal: +$("#ntP").value, registration_goal: +$("#ntR").value, unique_external_visitors_goal: +$("#ntVis").value, marketing_budget_inr: +$("#ntB").value } });
      closeModal(); toast("Target saved"); refresh(); };
  };
  $("#resetBtn").onclick = async () => { if (!confirm("Restore the original dataset? All edits, tasks and campaign changes will be lost.")) return;
    try { await api("/api/reset", { method: "POST" }); toast("Original data restored"); refresh(); } catch (e) { const t = prompt("Admin token:"); if (t) { localStore("adminToken", t); $("#resetBtn").click(); } } };
  $("#importBtn").onclick = async () => { const f = $("#importFile").files[0]; if (!f) return toast("Choose an .xlsx first"); const fd = new FormData(); fd.append("file", f);
    try { await api("/api/import", { method: "POST", body: fd }); toast("Workbook imported"); refresh(); } catch (e) { toast("Import failed: " + e.message); } };
  $("#modal").addEventListener("click", e => { if (e.target.id === "modal") closeModal(); });
}
function openModal(html) { $("#modalBody").innerHTML = html; $("#modal").classList.add("open"); }
function closeModal() { $("#modal").classList.remove("open"); }

/* ---------------------------------------------------------------- chat */
function setupChat() {
  const open = (v) => { document.body.classList.toggle("chat-open", v); localStore("chatOpen", v ? "1" : "0"); setTimeout(() => Object.values(state.charts).forEach(c => c.resize()), 250); };
  $("#chatToggle").onclick = () => open(!document.body.classList.contains("chat-open"));
  $("#chatClose").onclick = () => open(false);
  if (localStore("chatOpen") === "1") open(true);
  $("#chatClear").onclick = () => { state.chat = []; $$("#chatBody .msg:not(.intro)").forEach(m => m.remove()); };
  $$("#suggest button").forEach(b => b.onclick = () => { $("#chatText").value = b.textContent; $("#chatForm").requestSubmit(); });
  $("#chatText").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#chatForm").requestSubmit(); } });
  $("#chatForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const text = $("#chatText").value.trim(); if (!text) return;
    $("#chatText").value = ""; addMsg("user", esc(text)); state.chat.push({ role: "user", content: text });
    const typing = addMsg("bot", '<span class="typing">Analysing live data…</span>'); $("#chatSend").disabled = true;
    try {
      const r = await api("/api/chat", { method: "POST", body: { messages: state.chat, as_of: state.asof } });
      state.chat.push({ role: "assistant", content: r.reply });
      typing.innerHTML = DOMPurify.sanitize(marked.parse(r.reply || "")) + renderTrace(r.trace) + (r.proposals || []).map(renderProposal).join("");
      bindProposals(typing);
    } catch (err) { typing.innerHTML = "⚠️ " + esc(err.message); state.chat.pop(); }
    $("#chatSend").disabled = false; $("#chatBody").scrollTop = 1e9;
  });
}
function addMsg(who, html) { const d = document.createElement("div"); d.className = "msg " + who; d.innerHTML = html; $("#chatBody").appendChild(d); $("#chatBody").scrollTop = 1e9; return d; }
function renderTrace(trace) {
  if (!trace || !trace.length) return "";
  return `<details class="trace"><summary>🔎 ${trace.length} data tool call${trace.length > 1 ? "s" : ""} used</summary>${trace.map(t => `<div><b>${esc(t.tool)}</b> ${esc(JSON.stringify(t.input))}${t.ok ? "" : " ⚠️"}<pre>${esc(t.preview)}</pre></div>`).join("")}</details>`;
}
function renderProposal(p) { return `<div class="proposal" data-action="${p.action_id}"><b>Proposed action</b><div>${esc(p.summary)}</div><div class="row"><button class="btn mini" data-confirm>Confirm</button><button class="btn ghost mini" data-reject>Reject</button></div></div>`; }
function bindProposals(el) {
  $$(".proposal", el).forEach(p => {
    const id = p.dataset.action;
    $("[data-confirm]", p).onclick = async () => { await api(`/api/actions/${id}/confirm`, { method: "POST" }); p.innerHTML = "✅ Confirmed and saved. " + `<a href="#" data-goto="execution">View in Execution →</a>`; state.chat.push({ role: "user", content: `[I confirmed action ${id}]` }); state.chat.push({ role: "assistant", content: "Noted — the action is confirmed and saved." }); toast("Saved"); refresh(); };
    $("[data-reject]", p).onclick = async () => { await api(`/api/actions/${id}/reject`, { method: "POST" }); p.innerHTML = "✖ Rejected — nothing was changed."; };
  });
}
window.closeModal = closeModal;
boot();
