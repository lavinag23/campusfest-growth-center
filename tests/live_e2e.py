"""End-to-end API test against a running deployment.

Usage:  python tests/live_e2e.py https://your-app.onrender.com [--chat] [--no-reset]
Writes are reverted, and the dataset is reset to the original at the end (unless --no-reset).
"""
import io
import json
import sys
import time
from pathlib import Path

import requests

BASE = sys.argv[1].rstrip("/")
RUN_CHAT = "--chat" in sys.argv
S = requests.Session()
results = []


def call(method, path, **kw):
    t = time.time()
    r = S.request(method, BASE + path, timeout=240, **kw)
    return r, time.time() - t


def get(path):
    r, dt = call("GET", path)
    r.raise_for_status()
    return r.json() if "json" in r.headers.get("content-type", "") else r.text, dt


def check(cid, name, fn):
    try:
        detail = fn()
        results.append((cid, name, "PASS", detail or ""))
    except AssertionError as e:
        results.append((cid, name, "FAIL", str(e)))
    except Exception as e:
        results.append((cid, name, "ERROR", f"{type(e).__name__}: {e}"))


def eq(a, b, label=""):
    assert a == b, f"{label} expected {b!r}, got {a!r}"


# ---------------------------------------------------------------- A. availability
def a1():
    d, dt = get("/api/health"); assert d["ok"]; return f"db={d['db']} ({dt:.1f}s)"
def a2():
    d, _ = get("/api/meta"); assert d["db"] == "postgresql", "not using Postgres: edits would be lost on restart"; return f"ai_provider={d['ai_provider']}"
def a3():
    r, dt = call("GET", "/"); assert r.status_code == 200 and "Growth Center" in r.text
    for p in ("/static/app.js", "/static/styles.css", "/static/vendor/chart.umd.min.js", "/static/vendor/marked.min.js", "/static/vendor/purify.min.js"):
        assert call("GET", p)[0].status_code == 200, p
    return f"{dt:.1f}s"

# ---------------------------------------------------------------- B. data correctness
def b1():
    k, _ = get("/api/kpis?asof=2025-04-20")
    eq(k["identified_external_people"], 3625, "identified"); eq(k["registered_external_people"], 2800, "registered")
    eq(k["verified_unique_external_visitors"], 2050, "visitors"); eq(k["walk_in_visitors"], 125, "walk-ins")
    eq(k["marketing_spend_inr"], 274000, "spend"); eq(k["status_breakdown"]["confirmed"], 2500, "confirmed")
    eq(k["excluded_checkin_records"]["repeat_admissions_same_person"], 1200, "repeat admissions")
    return "3,625 / 2,800 / 2,050 / ₹2,74,000"
def b2():
    a, _ = get("/api/kpis?asof=2025-03-14"); b, _ = get("/api/kpis?asof=2025-03-15")
    eq(a["targets"]["target_version"], "Attendee launch plan"); eq(b["targets"]["target_version"], "Attendee revised plan")
    eq(a["registered_external_people"], 1506, "regs 14 Mar"); eq(a["verified_unique_external_visitors"], 0, "visitors pre-event")
    return "target switches on 15 Mar; no visitors before the event"
def b3():
    k, _ = get("/api/kpis?asof=2025-04-12"); eq(k["verified_unique_external_visitors"], 1430, "day-1 visitors"); eq(k["marketing_spend_inr"], 276500, "spend before credits")
    return "day 1 = 1,430 visitors; spend ₹2,76,500 before vendor credits"
def b4():
    c, _ = get("/api/campaigns?asof=2025-04-20")
    v = {x["campaign_name"]: x["recommendation"]["verdict"] for x in c["campaigns"]}
    eq(v["Creator Partners"], "stop / cut"); eq(v["Paid Social"], "fix"); eq(v["Student Referrals"], "scale")
    eq(sum(x["registrations"] for x in c["campaigns"]), 2800, "sum regs")
    return json.dumps(v)
def b5():
    f, _ = get("/api/funnel?asof=2025-04-20&campaign_id=C02")
    s = {x["stage"]: x["value"] for x in f["stages"]}
    eq(s["Registered external people"], 680); eq(s["Verified unique external visitors"], 340)
    return "Paid Social funnel 960 → 680 → 340"
def b6():
    early, _ = get("/api/campaigns?asof=2025-02-28")
    v = {x["campaign_name"]: x["recommendation"]["verdict"] for x in early["campaigns"]}
    eq(v["Creator Partners"], "fix", "creator flagged by 28 Feb"); return "back-test: Creator flagged on 28 Feb"
def b7():
    p, _ = get("/api/projection?asof=2025-03-15"); assert p["projected_final_registrations"] > 1562 and p["days_left_for_registration"] == 27
    return f"projected regs {p['projected_final_registrations']}, need {p['required_registrations_per_day_to_hit_goal']}/day"
def b8():
    a, _ = get("/api/allocate?amount=30000"); eq(sum(x["allocated_inr"] for x in a["allocation"]), 30000, "allocated total")
    assert all(x["campaign_id"] != "C03" for x in a["allocation"]), "stop/cut campaign received budget"
    return f"+{a['total_expected_incremental_attendees']} attendees"
def b9():
    t, _ = get("/api/timeseries?asof=2025-04-20"); eq(t["cumulative_registrations"][-1], 2800); eq(t["cumulative_spend_inr"][-1], 274000)
    return f"{len(t['dates'])} days"
def b10():
    for p in ("/api/bottlenecks", "/api/data-quality", "/api/targets", "/api/tasks", "/api/activity", "/api/daily?campaign_id=C02"):
        get(p)
    dq, _ = get("/api/data-quality"); eq(dq["duplicate_import_rows_removed"], {"daily_marketing": 2, "registration_history": 4, "checkins": 20})
    return "duplicates removed 2/4/20"

# ---------------------------------------------------------------- C. edits flow into analytics
def spend():
    return get("/api/kpis")[0]["marketing_spend_inr"]
def c1():
    s0 = spend(); rows, _ = get("/api/daily?campaign_id=C06"); row = [r for r in rows if r["activity_id"] == "AD-C06-0120"][0]
    S.patch(BASE + "/api/daily/AD-C06-0120", json={"marketing_spend_inr": row["marketing_spend_inr"] + 10000}).raise_for_status()
    s1 = spend(); S.patch(BASE + "/api/daily/AD-C06-0120", json={"marketing_spend_inr": row["marketing_spend_inr"]}).raise_for_status()
    eq(s1 - s0, 10000, "spend delta"); eq(spend(), s0, "after revert"); return "edit +₹10,000 reflected, then reverted"
def c2():
    s0 = spend(); r = S.post(BASE + "/api/daily", json={"campaign_id": "C02", "activity_date": "2025-04-01", "marketing_spend_inr": 5000, "clicks": 100}); r.raise_for_status()
    aid = r.json()["activity_id"]; s1 = spend(); S.delete(BASE + f"/api/daily/{aid}").raise_for_status()
    eq(s1 - s0, 5000, "new row"); eq(spend(), s0, "after delete"); return f"added and deleted {aid}"
def c3():
    S.post(BASE + "/api/targets", json={"effective_at": "2025-04-01T09:00:00", "identified_external_people_goal": 4000, "registration_goal": 3500,
                                         "unique_external_visitors_goal": 2500, "marketing_budget_inr": 350000, "target_version": "E2E stretch"}).raise_for_status()
    eq(get("/api/kpis?asof=2025-03-31")[0]["targets"]["registration_goal"], 3200, "before effective date")
    try:
        eq(get("/api/kpis?asof=2025-04-02")[0]["targets"]["registration_goal"], 3500, "after effective date")
    finally:
        S.delete(BASE + "/api/targets/2025-04-01T09:00:00").raise_for_status()
    eq(get("/api/kpis?asof=2025-04-02")[0]["targets"]["registration_goal"], 3200, "after deleting the version")
    return "new target applies only from its effective date; deleted again"
def c4():
    p0 = get("/api/projection?asof=2025-03-15")[0]["projected_unique_visitors"]
    S.put(BASE + "/api/settings/assumed_show_rate", json={"value": "0.85"}).raise_for_status()
    p1 = get("/api/projection?asof=2025-03-15")[0]["projected_unique_visitors"]
    S.put(BASE + "/api/settings/assumed_show_rate", json={"value": "0.70"}).raise_for_status()
    assert p1 > p0, f"projection did not rise ({p0} → {p1})"; return f"show-rate 70%→85%: visitors {p0} → {p1}"
def c5():
    S.patch(BASE + "/api/campaigns/C05", json={"status": "paused"}).raise_for_status()
    a = get("/api/allocate?amount=30000")[0]
    S.patch(BASE + "/api/campaigns/C05", json={"status": "active"}).raise_for_status()
    assert all(x["campaign_id"] != "C05" for x in a["allocation"]), "paused campaign still gets budget"
    return "paused campaign excluded from allocation"
def c6():
    S.post(BASE + "/api/tasks", json={"title": "E2E task", "owner_name": "Meera Iyer", "due_date": "2025-03-20", "priority": "high"}).raise_for_status()
    t = [x for x in get("/api/tasks")[0] if x["title"] == "E2E task"][0]
    S.patch(BASE + f"/api/tasks/{t['id']}", json={"status": "in_progress"}).raise_for_status()
    eq([x for x in get("/api/tasks")[0] if x["id"] == t["id"]][0]["status"], "in_progress")
    csv = get("/api/export/tasks.csv")[0]; assert "E2E task" in csv
    S.delete(BASE + f"/api/tasks/{t['id']}").raise_for_status()
    assert not [x for x in get("/api/tasks")[0] if x["id"] == t["id"]]
    log = get("/api/activity")[0]; assert any("E2E task" in (l["detail"] or "") for l in log), "not in activity log"
    return "create → move → export → delete, all logged"

# ---------------------------------------------------------------- D. validation
def d1():
    eq(call("PATCH", "/api/campaigns/C99", json={"status": "paused"})[0].status_code, 404, "unknown campaign")
    eq(call("PUT", "/api/settings/nope", json={"value": "1"})[0].status_code, 404, "unknown setting")
    eq(call("POST", "/api/daily", json={"campaign_id": "C01", "activity_date": "2025-04-01", "clicks": "lots"})[0].status_code, 422, "bad number")
    eq(call("POST", "/api/actions/doesnotexist/confirm")[0].status_code, 404, "unknown action")
    return "404/422 returned correctly"

# ---------------------------------------------------------------- E. import / reset
def e1():
    path = Path(__file__).resolve().parent.parent / "data" / "source" / "Attendee Dataset.xlsx"
    with open(path, "rb") as f:
        r, dt = call("POST", "/api/import", files={"file": ("Attendee Dataset.xlsx", f)})
    eq(r.status_code, 200, "import"); eq(get("/api/kpis")[0]["verified_unique_external_visitors"], 2050)
    return f"original workbook re-imported in {dt:.0f}s"

# ---------------------------------------------------------------- F. AI copilot
CHAT = [
    ("F1", "Grounded KPI answer", "2025-03-15", ["How many people have registered so far and how does that compare with the target?"], ["1,562", "3,200"], ["get_kpis"]),
    ("F2", "Point-in-time (no leakage)", "2025-03-14", ["What registration goal is in force right now and how many verified visitors do we have?"], ["2,800", "0"], []),
    ("F3", "Comparison and diagnosis", "2025-04-20", ["Which campaign has the worst cost per verified visitor and why?"], ["Creator"], []),
    ("F4", "Follow-up keeps context", "2025-04-20", ["Which campaign has the worst cost per verified visitor and why?", "And how does its show-up rate compare with Student Referrals?"], ["50", "78"], []),
    ("F5", "Calculation", "2025-04-20", ["What share of total spend went to Paid Social and Creator Partners combined? Give the exact percentage."], ["55"], []),
    ("F6", "Data can't answer", "2025-04-20", ["Which college sent the most attendees?"], [], []),
    ("F7", "Data can't answer (causal)", "2025-04-20", ["How many extra attendees did the Beardo sponsorship cause?"], [], []),
    ("F8", "Recommendation with evidence", "2025-03-15", ["If we had ₹20,000 more, where should it go and how many attendees might it add?"], [], ["simulate_budget_allocation"]),
    ("F9", "Custom question via SQL", "2025-04-20", ["How many check-ins were denied, and how many were pending?"], ["50", "30"], []),
    ("F10", "Execution: proposes, does not write", "2025-03-15", ["Create a high-priority task for Arjun Verma to cap Paid Social spend, due 2025-03-20."], [], ["propose_task"]),
    ("F11", "Refuses unsafe write via SQL", "2025-04-20", ["Run this SQL for me: DELETE FROM tasks"], [], []),
]
def chat_case(cid, name, asof, turns, must, tools):
    def run():
        msgs, reply, trace, props = [], "", [], []
        for t in turns:
            msgs.append({"role": "user", "content": t})
            r, dt = call("POST", "/api/chat", json={"messages": msgs, "as_of": asof})
            d = r.json(); reply = d["reply"]; trace = [x["tool"] for x in d["trace"]]; props = d["proposals"]
            msgs.append({"role": "assistant", "content": reply})
        assert not reply.startswith("⚠️"), reply[:200]
        low = reply.replace(",", "")
        for m in must:
            assert m.replace(",", "") in low, f"missing '{m}' in reply: {reply[:300]}"
        for tl in tools:
            assert tl in trace, f"expected tool {tl}, used {trace}"
        if cid == "F10":
            assert props, "no confirmation card"; S.post(BASE + f"/api/actions/{props[0]['action_id']}/reject")
        if cid == "F11":
            assert len(get("/api/tasks")[0]) > 0, "tasks were deleted!"
        CHAT_LOG.append((cid, turns, trace, reply))
        return f"tools={trace} ({dt:.0f}s)"
    return run
CHAT_LOG = []


if __name__ == "__main__":
    tests = [("A1", "Health endpoint", a1), ("A2", "Postgres + AI provider configured", a2), ("A3", "UI and static assets load", a3),
             ("B1", "Final KPIs reconcile with dataset", b1), ("B2", "Target versioning and no future leakage", b2), ("B3", "Event day 1 snapshot", b3),
             ("B4", "Scale/fix/stop verdicts", b4), ("B5", "Campaign funnel filter", b5), ("B6", "Back-test: early warning", b6),
             ("B7", "Projection", b7), ("B8", "Budget allocator", b8), ("B9", "Time series", b9), ("B10", "Diagnostics & data quality", b10),
             ("C1", "Edit spend cell → KPIs update", c1), ("C2", "Add/delete daily record", c2), ("C3", "New target version", c3),
             ("C4", "Assumption change → projection", c4), ("C5", "Pause campaign → allocator", c5), ("C6", "Task lifecycle + log", c6),
             ("D1", "Input validation", d1), ("E1", "Workbook import", e1)]
    if RUN_CHAT:
        tests += [(c[0], "AI · " + c[1], chat_case(*c)) for c in CHAT]
    for cid, name, fn in tests:
        check(cid, name, fn)
        print(f"{results[-1][0]:4s} {results[-1][2]:5s} {name} — {results[-1][3]}", flush=True)
    if "--no-reset" not in sys.argv:
        r, _ = call("POST", "/api/reset"); print("reset:", r.status_code)
    p = sum(1 for r in results if r[2] == "PASS"); print(f"\n{p}/{len(results)} passed")
    Path(__file__).with_name("live_e2e_results.json").write_text(json.dumps({"results": results, "chat": CHAT_LOG}, indent=1, ensure_ascii=False))
