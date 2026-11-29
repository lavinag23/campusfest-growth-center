"""Embedded AI Growth Analyst & Copilot.

The model never sees a pre-written answer: every number comes from a tool call that
queries the live database (analytics functions or a read-only SQL tool). Write
operations are only *proposed*; a human confirms them in the UI before anything
changes (pending_actions table).

Provider: Anthropic Claude (ANTHROPIC_API_KEY) is the primary provider. If only
GEMINI_API_KEY is set, Google Gemini (free tier) is used with the same tools.
"""
from __future__ import annotations

import ast
import json
import operator
import os
import time
import uuid

import requests

from . import analytics as A
from . import db

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
MAX_STEPS = 10


def provider() -> str | None:
    forced = os.environ.get("AI_PROVIDER", "").lower().strip()
    if forced in ("anthropic", "claude") and os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if forced == "gemini" and os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    return None


# --------------------------------------------------------------------------- tools

ASOF = {"type": "string", "description": "Snapshot date YYYY-MM-DD (end of day IST). Omit to use the dashboard's selected date."}

TOOLS = [
    {"name": "get_kpis", "description": "Headline KPIs at a snapshot date: identified people, registrations (+status breakdown), verified unique external visitors, walk-ins, show-up rate, spend, cost per registration/visitor, targets in force and progress vs target, excluded check-in records.",
     "input_schema": {"type": "object", "properties": {"as_of": ASOF}, "required": []}},
    {"name": "get_campaign_performance", "description": "Per-campaign metrics at a snapshot date (spend, impressions, clicks, sessions, leads, registrations, statuses, visitors, show-up, cancel/opt-out rates, cost per lead/registration/visitor/expected attendee, 7-day momentum, management status & planned budget) plus portfolio averages and the Scale/Keep/Fix/Stop recommendation with reasons. Optionally filter to one campaign_id.",
     "input_schema": {"type": "object", "properties": {"as_of": ASOF, "campaign_id": {"type": "string", "description": "e.g. C02. Omit for all campaigns."}}, "required": []}},
    {"name": "get_funnel", "description": "Funnel stages (anonymous platform events → identified people → registrations → active → confirmed → verified visitors) with step conversions, for all campaigns or one campaign.",
     "input_schema": {"type": "object", "properties": {"as_of": ASOF, "campaign_id": {"type": "string"}}, "required": []}},
    {"name": "get_trend", "description": "Daily time series up to the snapshot (cumulative identified people, registrations, visitors, spend, target pace) and weekly registrations per campaign. Returns a compact summary; use for trend/momentum questions.",
     "input_schema": {"type": "object", "properties": {"as_of": ASOF, "campaign_id": {"type": "string"}, "last_n_days": {"type": "integer", "description": "How many trailing days of daily values to return (default 21)."}}, "required": []}},
    {"name": "get_projection", "description": "Forward projection from the snapshot: registration run-rate, projected final registrations, required daily rate to hit goal, projected visitors vs goal, projected spend vs budget, capacity check. Built on editable planning ASSUMPTIONS (returned).",
     "input_schema": {"type": "object", "properties": {"as_of": ASOF, "lookback_days": {"type": "integer", "description": "Run-rate window in days (default 14)."}}, "required": []}},
    {"name": "get_bottlenecks", "description": "Diagnosis: for each campaign the weakest funnel stage versus portfolio average and momentum drops, plus overall leaks.",
     "input_schema": {"type": "object", "properties": {"as_of": ASOF}, "required": []}},
    {"name": "simulate_budget_allocation", "description": "Greedy allocation of an incremental budget (INR) across eligible campaigns by marginal cost per expected attendee, with a diminishing-returns assumption. Use for 'where should the next ₹X go'.",
     "input_schema": {"type": "object", "properties": {"amount_inr": {"type": "number"}, "as_of": ASOF, "saturation": {"type": "number", "description": "Diminishing-returns factor, default 0.5"}}, "required": ["amount_inr"]}},
    {"name": "list_tasks", "description": "List execution tasks (id, title, campaign, owner, due date, status, priority, source). Optional filters.",
     "input_schema": {"type": "object", "properties": {"status": {"type": "string", "enum": ["todo", "in_progress", "blocked", "done"]}, "campaign_id": {"type": "string"}, "owner_name": {"type": "string"}}, "required": []}},
    {"name": "run_sql", "description": "Run ONE read-only SQL SELECT against the live database for questions the other tools don't cover. Tables: " + "; ".join([
        "campaigns(campaign_id, campaign_name, channel, target_audience, objective, owner_name, owner_id, created_at, planned_start_at, planned_end_at)",
        "campaign_controls(campaign_id, status, planned_budget_inr, decision_note, updated_at)",
        "daily_marketing(activity_id, campaign_id, campaign_name, owner_name, activity_date, impressions, clicks, reported_reach, landing_page_sessions, registration_starts, marketing_spend_inr, platform) -- may contain duplicate activity_id import copies: use DISTINCT/GROUP BY activity_id",
        "people(person_id, person_name, person_type[external|internal|staff|test], first_seen_at, first_touch_source, first_campaign_id, first_campaign_name, owner_name)",
        "interactions(interaction_id, person_id, campaign_id, campaign_name, occurred_at, event_type, detail)",
        "registrations(registration_id, person_id, campaign_id, campaign_name, owner_name, registered_at)",
        "registration_history(history_id, registration_id, person_id, campaign_id, effective_at, status[interested|confirmed|cancelled|waitlisted]) -- duplicates possible; latest version per registration_id",
        "checkins(event_id, person_id, registration_id, campaign_id, occurred_at, result[admitted|denied|pending], verification[verified|unverified], source[scanner|manual]) -- duplicates possible",
        "targets(effective_at, identified_external_people_goal, registration_goal, unique_external_visitors_goal, marketing_budget_inr, target_version)",
        "tasks(id, title, description, campaign_id, owner_name, due_date, status, priority, source, created_at, updated_at)",
        "settings(key, value, description)", "activity_log(at, actor, action, entity, detail)",
    ]) + ". Timestamps are ISO text 'YYYY-MM-DDTHH:MM:SS' in IST; compare with e.g. registered_at <= '2025-03-15T23:59:59'. Max 200 rows.",
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}, "purpose": {"type": "string", "description": "One line: what this query answers."}}, "required": ["sql"]}},
    {"name": "calculate", "description": "Evaluate an arithmetic expression exactly (+ - * / ** % parentheses, round(), min(), max(), abs()). Use for any derived number you report.",
     "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]}},
    {"name": "propose_task", "description": "PROPOSE a new execution task. Does NOT create it: the user sees a confirmation card and must click Confirm. Use after a recommendation the user wants to act on.",
     "input_schema": {"type": "object", "properties": {
         "title": {"type": "string"}, "description": {"type": "string", "description": "Why + the evidence + success KPI/threshold"},
         "campaign_id": {"type": "string"}, "owner_name": {"type": "string"}, "due_date": {"type": "string", "description": "YYYY-MM-DD"},
         "priority": {"type": "string", "enum": ["high", "medium", "low"]}}, "required": ["title", "description"]}},
    {"name": "propose_task_update", "description": "PROPOSE changing an existing task (status/owner/due date/priority). Requires user confirmation.",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer"}, "status": {"type": "string", "enum": ["todo", "in_progress", "blocked", "done"]},
                                                       "owner_name": {"type": "string"}, "due_date": {"type": "string"}, "priority": {"type": "string", "enum": ["high", "medium", "low"]}, "reason": {"type": "string"}}, "required": ["task_id", "reason"]}},
    {"name": "propose_campaign_change", "description": "PROPOSE a campaign management change: status (active|scaling|paused|stopped) and/or planned budget (INR) and a decision note. Requires user confirmation.",
     "input_schema": {"type": "object", "properties": {"campaign_id": {"type": "string"}, "status": {"type": "string", "enum": ["active", "scaling", "paused", "stopped"]},
                                                       "planned_budget_inr": {"type": "integer"}, "reason": {"type": "string"}}, "required": ["campaign_id", "reason"]}},
]

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.FloorDiv: operator.floordiv}
_FUNCS = {"round": round, "min": min, "max": max, "abs": abs}


def _safe_eval(expr: str):
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError("unsupported expression")
    return ev(ast.parse(expr.replace(",", "").replace("₹", ""), mode="eval"))


def _trend(as_of, campaign_id=None, last_n_days=21):
    ts = A.timeseries(as_of, campaign_id)
    n = max(1, min(int(last_n_days or 21), 120))
    keys = ["dates", "daily_registrations", "cumulative_registrations", "daily_identified_people", "cumulative_verified_visitors", "daily_spend_inr", "cumulative_spend_inr", "registration_target_linear_pace"]
    tail = {k: ts[k][-n:] for k in keys}
    return {"as_of": ts["as_of"], "campaign_id": campaign_id, "last_n_days": tail,
            "weekly_registrations_by_campaign": ts["weekly_registrations_by_campaign"]}


def _propose(kind: str, payload: dict, summary: str) -> dict:
    aid = uuid.uuid4().hex[:12]
    db.execute("INSERT INTO pending_actions(id,kind,payload,summary,status,created_at) VALUES(:i,:k,:p,:s,'proposed',:t)",
               {"i": aid, "k": kind, "p": json.dumps(payload), "s": summary, "t": db.now_iso()})
    return {"status": "awaiting_user_confirmation", "action_id": aid, "summary": summary,
            "note": "Nothing has been changed yet. Tell the user a confirmation card is shown and they must click Confirm."}


def execute_tool(name: str, args: dict, ctx: dict) -> dict:
    args = dict(args or {})
    as_of = args.get("as_of") or ctx.get("as_of")
    if name == "get_kpis":
        return A.kpis(as_of)
    if name == "get_campaign_performance":
        res = A.campaigns(as_of)
        cid = args.get("campaign_id")
        if cid:
            res["campaigns"] = [c for c in res["campaigns"] if c["campaign_id"].lower() == cid.lower() or c["campaign_name"].lower() == cid.lower()]
            if not res["campaigns"]:
                return {"error": f"No campaign '{cid}'. Known: " + ", ".join(f"{c['campaign_id']}={c['campaign_name']}" for c in A.campaigns(as_of)["campaigns"])}
        for c in res["campaigns"]:
            c.pop("target_audience", None); c.pop("objective", None)
        return res
    if name == "get_funnel":
        return A.funnel(as_of, args.get("campaign_id"))
    if name == "get_trend":
        return _trend(as_of, args.get("campaign_id"), args.get("last_n_days", 21))
    if name == "get_projection":
        return A.projection(as_of, int(args.get("lookback_days") or 14))
    if name == "get_bottlenecks":
        return A.bottlenecks(as_of)
    if name == "simulate_budget_allocation":
        return A.allocate_budget(float(args["amount_inr"]), as_of, saturation=float(args.get("saturation") or 0.5))
    if name == "list_tasks":
        sql = "SELECT id,title,description,campaign_id,owner_name,due_date,status,priority,source FROM tasks WHERE 1=1"
        p = {}
        for f in ("status", "campaign_id", "owner_name"):
            if args.get(f):
                sql += f" AND {f}=:{f}"; p[f] = args[f]
        return {"tasks": db.fetch_all(sql + " ORDER BY id", p)}
    if name == "run_sql":
        return db.read_only_query(args["sql"])
    if name == "calculate":
        return {"expression": args["expression"], "result": _safe_eval(args["expression"])}
    if name == "propose_task":
        p = {k: args.get(k) for k in ("title", "description", "campaign_id", "owner_name", "due_date", "priority")}
        p["priority"] = p.get("priority") or "medium"
        return _propose("create_task", p, f"Create task: {p['title']} (owner {p.get('owner_name') or 'unassigned'}, due {p.get('due_date') or '—'}, {p['priority']})")
    if name == "propose_task_update":
        t = db.fetch_all("SELECT id,title FROM tasks WHERE id=:i", {"i": int(args["task_id"])})
        if not t:
            return {"error": f"Task {args['task_id']} does not exist."}
        ch = {k: args[k] for k in ("status", "owner_name", "due_date", "priority") if args.get(k)}
        return _propose("update_task", {"task_id": int(args["task_id"]), "changes": ch, "reason": args.get("reason")},
                        f"Update task #{args['task_id']} '{t[0]['title']}': " + ", ".join(f"{k}→{v}" for k, v in ch.items()))
    if name == "propose_campaign_change":
        c = db.fetch_all("SELECT campaign_id,campaign_name FROM campaigns WHERE campaign_id=:c", {"c": args["campaign_id"]})
        if not c:
            return {"error": f"Campaign {args['campaign_id']} does not exist."}
        ch = {k: args[k] for k in ("status", "planned_budget_inr") if args.get(k) is not None}
        return _propose("update_campaign", {"campaign_id": args["campaign_id"], "changes": ch, "reason": args.get("reason")},
                        f"Campaign {c[0]['campaign_name']}: " + ", ".join(f"{k}→{v}" for k, v in ch.items()) + f" — {args.get('reason', '')}")
    return {"error": f"unknown tool {name}"}


def apply_action(action_id: str, actor: str = "user (via AI copilot)") -> dict:
    rows = db.fetch_all("SELECT * FROM pending_actions WHERE id=:i", {"i": action_id})
    if not rows:
        raise KeyError("action not found")
    a = rows[0]
    if a["status"] != "proposed":
        return {"status": a["status"], "message": "Action already resolved."}
    p = json.loads(a["payload"])
    now = db.now_iso()
    if a["kind"] == "create_task":
        db.execute("""INSERT INTO tasks(title,description,campaign_id,owner_name,due_date,status,priority,source,created_at,updated_at)
                      VALUES(:title,:description,:campaign_id,:owner_name,:due_date,'todo',:priority,'ai',:now,:now)""",
                   {**{k: p.get(k) for k in ("title", "description", "campaign_id", "owner_name", "due_date", "priority")}, "now": now},
                   actor, ("create", "task", p["title"]))
    elif a["kind"] == "update_task":
        ch = p["changes"]
        if ch:
            sets = ", ".join(f"{k}=:{k}" for k in ch)
            db.execute(f"UPDATE tasks SET {sets}, updated_at=:now WHERE id=:id", {**ch, "now": now, "id": p["task_id"]},
                       actor, ("update", f"task #{p['task_id']}", json.dumps(ch)))
    elif a["kind"] == "update_campaign":
        ch = p["changes"]
        params = {"c": p["campaign_id"], "now": now, "note": p.get("reason")}
        sets = ["decision_note=:note", "updated_at=:now"]
        for k, v in ch.items():
            sets.append(f"{k}=:{k}"); params[k] = v
        db.execute(f"UPDATE campaign_controls SET {', '.join(sets)} WHERE campaign_id=:c", params,
                   actor, ("update", f"campaign {p['campaign_id']}", json.dumps(ch) + " — " + (p.get("reason") or "")))
    db.execute("UPDATE pending_actions SET status='confirmed', resolved_at=:t WHERE id=:i", {"t": now, "i": action_id})
    return {"status": "confirmed", "summary": a["summary"]}


def reject_action(action_id: str) -> dict:
    db.execute("UPDATE pending_actions SET status='rejected', resolved_at=:t WHERE id=:i AND status='proposed'", {"t": db.now_iso(), "i": action_id})
    return {"status": "rejected"}


# --------------------------------------------------------------------------- prompt

SYSTEM_PROMPT = """You are the Growth Analyst & Copilot embedded in the CampusFest Growth Center — the command center a festival team uses to grow ACTUAL ATTENDANCE (Challenge A: attendee growth).

Ground every answer in the live application data via your tools. Never answer from general marketing knowledge when the question is about this festival's performance, and never invent numbers.

How to work
- Call tools first, then answer. Use get_kpis / get_campaign_performance / get_funnel / get_trend / get_projection / get_bottlenecks for standard questions; use run_sql for anything else (specific people, days, interactions, custom cuts); use calculate for every derived number you state (percentages, differences, ratios) so arithmetic is exact.
- The data can change at any time (users edit spend, targets, campaigns, tasks). Always re-query; do not reuse numbers from earlier turns without checking them again if they matter.
- Respect the snapshot date: the user's dashboard date is given below. "Now"/"today"/"currently" means that date. Never let records after the snapshot leak into an answer about an earlier date.
- Metric definitions (sourced from the dataset read-me): verified visitor = distinct EXTERNAL person with an admitted+verified check-in (internal/staff/test, denied, pending excluded; repeat admissions count once). Registration status = latest history version at the date. Duplicate import IDs count once. Spend is net of vendor credits. Targets = version in force at the date. Attribution = recorded acquisition campaign; it is association, not proof of incremental impact. Impressions/clicks/reach/sessions are anonymous events, not unique people.

Answer style
- Lead with the direct answer and the key number(s), then 2–5 bullets of evidence (cite the metric and its value), then a recommendation if useful. Keep it tight; use a small markdown table when comparing campaigns.
- Separate EVIDENCE (observed in the data) from ASSUMPTIONS (projections, show-rate assumptions, diminishing returns, causal claims). Label assumptions explicitly.
- If the data cannot answer (e.g. demographics, colleges, ticket revenue, satisfaction, sponsor ROI, causal uplift, anything not in the tables), say so plainly, say what data would be needed, and offer the closest thing the data CAN show. Do not guess.
- If a question is ambiguous (e.g. which attribution or which date), state the interpretation you used.

Taking action
- When you recommend something actionable, offer to turn it into a task or campaign change. Only call propose_task / propose_task_update / propose_campaign_change when the user asks for it or agrees. These tools only create a proposal; tell the user to click Confirm on the card. Never claim something was changed until it is confirmed.
- Good tasks have an owner (campaign owner by default), a due date relative to the snapshot, and a measurable success threshold in the description.

Decision rule used by the dashboard (you may explain it): cost per expected attendee (spend / verified visitors after the event; spend / (active registrations × assumed show rate) before) vs portfolio average — Scale ≤0.8x with healthy lead→registration and no quality flags; Fix ≥1.3x or quality flag; Stop/cut ≥2.0x with a quality flag (cancel or opt-out rate ≥1.5x portfolio, or show-up <0.8x portfolio); campaigns with <30 registrations = insufficient data."""


def _context_block(ctx: dict) -> str:
    ev = A.event_info()
    camps = db.fetch_all("SELECT c.campaign_id, c.campaign_name, c.owner_name, cc.status FROM campaigns c LEFT JOIN campaign_controls cc ON cc.campaign_id=c.campaign_id ORDER BY c.campaign_id")
    return (f"Dashboard snapshot date: {ctx.get('as_of') or ev['history_end']} (end of day IST). "
            f"Event: {ev['event_name']} {ev['event_starts_at'][:10]} to {ev['event_ends_at'][:10]}; data covers {ev['history_start']} to {ev['history_end']}. "
            "Campaigns: " + "; ".join(f"{c['campaign_id']} {c['campaign_name']} (owner {c['owner_name']}, {c['status']})" for c in camps))


# --------------------------------------------------------------------------- providers

def _json(o) -> str:
    s = json.dumps(o, default=str)
    return s if len(s) < 60000 else s[:60000] + "...(truncated)"


def chat(messages: list[dict], ctx: dict) -> dict:
    prov = provider()
    trace: list[dict] = []
    proposals: list[dict] = []
    if not prov:
        return {"reply": "⚠️ The AI copilot is not configured on this server. Set **ANTHROPIC_API_KEY** (recommended) or **GEMINI_API_KEY** (free tier) as an environment variable and restart. Every dashboard and management feature works without it.",
                "trace": [], "proposals": [], "provider": None}
    clean = [{"role": m["role"], "content": str(m["content"])} for m in messages if m.get("role") in ("user", "assistant") and m.get("content")]
    while clean and clean[0]["role"] != "user":
        clean.pop(0)
    if not clean:
        return {"reply": "Ask me something about the campaign.", "trace": [], "proposals": [], "provider": prov}

    def run(name, args):
        try:
            out = execute_tool(name, args, ctx)
        except Exception as e:  # tool errors go back to the model
            out = {"error": f"{type(e).__name__}: {e}"}
        trace.append({"tool": name, "input": args, "ok": "error" not in out if isinstance(out, dict) else True,
                      "preview": _json(out)[:600]})
        if isinstance(out, dict) and out.get("status") == "awaiting_user_confirmation":
            proposals.append({"action_id": out["action_id"], "summary": out["summary"]})
        return out

    if prov == "anthropic":
        reply = _chat_anthropic(clean, ctx, run)
    else:
        reply = _chat_gemini(clean, ctx, run)
    return {"reply": reply, "trace": trace, "proposals": proposals, "provider": prov}


def _chat_anthropic(messages, ctx, run) -> str:
    import anthropic
    client = anthropic.Anthropic()
    system = [
        {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": _context_block(ctx)},
    ]
    msgs = list(messages)
    text_out = ""
    for _ in range(MAX_STEPS):
        try:
            resp = client.beta.messages.create(
                model=CLAUDE_MODEL, max_tokens=16000, system=system, tools=TOOLS, messages=msgs,
                output_config={"effort": os.environ.get("CLAUDE_EFFORT", "medium")},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            )
        except anthropic.AuthenticationError:
            return "⚠️ The Anthropic API key was rejected (401). Check ANTHROPIC_API_KEY."
        except anthropic.RateLimitError:
            return "⚠️ The AI provider is rate-limiting requests right now. Please retry in a minute."
        except anthropic.APIStatusError as e:
            return f"⚠️ AI provider error ({e.status_code}): {getattr(e, 'message', str(e))[:300]}"
        except anthropic.APIConnectionError:
            return "⚠️ Could not reach the AI provider (network error)."
        if resp.stop_reason == "refusal":
            return "I can't help with that request."
        text_out = "".join(b.text for b in resp.content if b.type == "text")
        if resp.stop_reason == "pause_turn":
            msgs.append({"role": "assistant", "content": resp.content}); continue
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not tool_uses:
            return text_out or "(no answer)"
        msgs.append({"role": "assistant", "content": resp.content})
        results = []
        for tu in tool_uses:
            out = run(tu.name, tu.input if isinstance(tu.input, dict) else {})
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": _json(out),
                            **({"is_error": True} if isinstance(out, dict) and "error" in out else {})})
        msgs.append({"role": "user", "content": results})
    return text_out or "I hit my analysis step limit. Please narrow the question."


def _gemini_schema(s):
    if isinstance(s, dict):
        return {k: _gemini_schema(v) for k, v in s.items() if k not in ("additionalProperties",)}
    if isinstance(s, list):
        return [_gemini_schema(x) for x in s]
    return s


GEMINI_FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_gemini_working_model: str | None = None
_gemini_discovered: list[str] | None = None
_gemini_last_errors: list[str] = []


def _gemini_discover(key: str) -> list[str]:
    """Ask the API which models this key can use (flash/pro text models that support generateContent)."""
    global _gemini_discovered
    if _gemini_discovered is not None:
        return _gemini_discovered
    found = []
    try:
        r = requests.get(f"{GEMINI_BASE}/models", params={"key": key, "pageSize": 200}, timeout=20)
        if r.status_code == 200:
            for m in r.json().get("models", []):
                name = m.get("name", "").split("/")[-1]
                if "generateContent" not in m.get("supportedGenerationMethods", []):
                    continue
                if not name.startswith("gemini") or any(x in name for x in ("image", "tts", "audio", "embedding", "live", "vision", "robotics", "computer")):
                    continue
                found.append(name)
    except requests.RequestException:
        pass
    # prefer flash (fast, generous free quota), newest first; then pro
    def rank(n):
        return (0 if "flash" in n and "lite" not in n else 1 if "lite" in n else 2, "preview" in n or "exp" in n, [-ord(c) for c in n])
    _gemini_discovered = sorted(found, key=rank)[:8]
    return _gemini_discovered


def gemini_status() -> dict:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return {"configured": False}
    return {"configured": True, "configured_model": os.environ.get("GEMINI_MODEL", GEMINI_MODEL),
            "working_model": _gemini_working_model, "available_models": _gemini_discover(key), "recent_errors": _gemini_last_errors[-5:]}


def _gemini_post(model: str, key: str, body: dict):
    return requests.post(f"{GEMINI_BASE}/models/{model}:generateContent", params={"key": key}, json=body, timeout=120)


def _chat_gemini(messages, ctx, run) -> str:
    """Gemini function-calling loop with resilience:
    * transient overload (500/503) -> one retry after a short pause, then the next model;
    * retired/unknown model (404) or per-model quota (429) -> the next model;
    * candidate models = last working one, GEMINI_MODEL, known fallbacks, then models discovered from the API key.
    The model that works is remembered for later requests."""
    global _gemini_working_model
    key = os.environ["GEMINI_API_KEY"]
    candidates = [m for m in dict.fromkeys([_gemini_working_model, os.environ.get("GEMINI_MODEL", GEMINI_MODEL), *GEMINI_FALLBACK_MODELS]) if m]
    discovered = False
    decls = [{"name": t["name"], "description": t["description"], "parameters": _gemini_schema(t["input_schema"])} for t in TOOLS]
    contents = [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]} for m in messages]
    system = {"parts": [{"text": SYSTEM_PROMPT + "\n\n" + _context_block(ctx)}]}
    text_out, model_idx, steps, errors = "", 0, 0, []
    while steps < MAX_STEPS:
        if model_idx >= len(candidates) and not discovered:
            discovered = True
            candidates += [m for m in _gemini_discover(key) if m not in candidates]
        if model_idx >= len(candidates):
            _gemini_last_errors.extend(errors)
            if any(e.startswith("429") for e in errors):
                return "⚠️ The Gemini free-tier quota is used up for now on every available model. Please wait a minute (or until tomorrow for the daily quota) and retry."
            return "⚠️ Gemini is overloaded or unavailable right now (tried: " + ", ".join(candidates) + "). Please retry in a minute."
        model = candidates[model_idx]
        body = {"systemInstruction": system, "contents": contents, "tools": [{"functionDeclarations": decls}]}
        try:
            r = _gemini_post(model, key, body)
            if r.status_code in (500, 503):
                time.sleep(2)
                r = _gemini_post(model, key, body)
        except requests.RequestException:
            errors.append(f"network {model}")
            model_idx += 1
            continue
        if r.status_code in (404, 429, 500, 503):
            errors.append(f"{r.status_code} {model}")
            if _gemini_working_model == model:
                _gemini_working_model = None
            model_idx += 1
            continue
        if r.status_code != 200:
            _gemini_last_errors.append(f"{r.status_code} {model}: {r.text[:200]}")
            return f"⚠️ Gemini API error {r.status_code} (model {model}): {r.text[:300]}"
        _gemini_working_model = model
        steps += 1
        data = r.json()
        cands = data.get("candidates") or []
        if not cands:
            return "⚠️ Gemini returned no answer (it may have been blocked by a safety filter). Try rephrasing."
        parts = cands[0].get("content", {}).get("parts", []) or []
        calls = [p for p in parts if "functionCall" in p]
        text_out = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought"))
        if not calls:
            return text_out or "(no answer)"
        contents.append({"role": "model", "parts": parts})   # kept verbatim (includes thought signatures)
        resp_parts = []
        for p in calls:
            c = p["functionCall"]
            out = run(c["name"], c.get("args") or {})
            payload = _json(out)
            fr = {"name": c["name"], "response": {"result": json.loads(payload) if len(payload) < 60000 else payload}}
            if c.get("id"):
                fr["id"] = c["id"]
            resp_parts.append({"functionResponse": fr})
        contents.append({"role": "user", "parts": resp_parts})
    return text_out or "I hit my analysis step limit. Please narrow the question."
