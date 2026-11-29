"""Run: python -m pytest -q   (uses a throwaway SQLite DB)"""
import os
import tempfile
from types import SimpleNamespace

os.environ["SQLITE_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.pop("DATABASE_URL", None)

import pytest
from fastapi.testclient import TestClient

from app import analytics as A, chat as C, db
from app.main import app


@pytest.fixture(autouse=True)
def fresh():
    db.init_db(force_reset=True)
    yield


client = TestClient(app)


# ---------------------------------------------------------------- sourced-number reconciliation
def test_final_kpis_match_source():
    k = A.kpis("2025-04-20")
    assert k["identified_external_people"] == 3625
    assert k["registered_external_people"] == 2800          # 40 internal registrations excluded
    assert k["verified_unique_external_visitors"] == 2050   # 1925 registered + 125 walk-ins
    assert k["walk_in_visitors"] == 125
    assert k["marketing_spend_inr"] == 274000                # 2 duplicate ledger rows removed
    assert k["status_breakdown"] == {"confirmed": 2500, "waitlisted": 88, "interested": 29, "cancelled": 183}
    assert k["targets"]["target_version"] == "Attendee revised plan"


def test_point_in_time_no_leakage():
    early = A.kpis("2025-03-14")
    assert early["targets"]["target_version"] == "Attendee launch plan"
    assert early["verified_unique_external_visitors"] == 0
    assert A.kpis("2025-03-15")["targets"]["registration_goal"] == 3200
    # registrations are monotonic and never exceed final
    vals = [A.kpis(d)["registered_external_people"] for d in ("2025-02-01", "2025-03-01", "2025-04-01", "2025-04-20")]
    assert vals == sorted(vals) and vals[-1] == 2800


def test_event_day_one_only_counts_day_one():
    d1 = A.kpis("2025-04-12")["verified_unique_external_visitors"]
    assert 0 < d1 < 2050


def test_campaign_numbers_and_verdicts():
    res = A.campaigns("2025-04-20")
    by = {c["campaign_name"]: c for c in res["campaigns"]}
    assert by["Paid Social"]["spend_inr"] == 93000 and by["Paid Social"]["registrations"] == 680
    assert by["Paid Social"]["verified_visitors"] == 340
    assert by["Creator Partners"]["recommendation"]["verdict"] == "stop / cut"
    assert by["Student Referrals"]["recommendation"]["verdict"] == "scale"
    assert sum(c["registrations"] for c in res["campaigns"]) == 2800


# ---------------------------------------------------------------- edits flow into analytics
def test_edit_spend_updates_kpis():
    before = client.get("/api/kpis").json()["marketing_spend_inr"]
    r = client.patch("/api/daily/AD-C06-0120", json={"marketing_spend_inr": 11400})
    assert r.status_code == 200
    assert client.get("/api/kpis").json()["marketing_spend_inr"] == before + 10000
    client.post("/api/daily", json={"campaign_id": "C02", "activity_date": "2025-04-01", "marketing_spend_inr": 5000})
    assert client.get("/api/kpis").json()["marketing_spend_inr"] == before + 15000
    client.post("/api/reset")
    assert client.get("/api/kpis").json()["marketing_spend_inr"] == before


def test_new_target_version_applies_from_date():
    client.post("/api/targets", json={"effective_at": "2025-04-01T09:00:00", "identified_external_people_goal": 4000, "registration_goal": 3500,
                                      "unique_external_visitors_goal": 2500, "marketing_budget_inr": 350000, "target_version": "Stretch"})
    assert A.kpis("2025-03-31")["targets"]["registration_goal"] == 3200
    assert A.kpis("2025-04-02")["targets"]["registration_goal"] == 3500


def test_settings_change_projection():
    p1 = A.projection("2025-03-15")["projected_unique_visitors"]
    client.put("/api/settings/assumed_show_rate", json={"value": "0.9"})
    assert A.projection("2025-03-15")["projected_unique_visitors"] > p1


def test_task_crud_and_campaign_status():
    n = len(client.get("/api/tasks").json())
    client.post("/api/tasks", json={"title": "x", "owner_name": "Meera Iyer"})
    tasks = client.get("/api/tasks").json(); assert len(tasks) == n + 1
    tid = [t for t in tasks if t["title"] == "x"][0]["id"]
    client.patch(f"/api/tasks/{tid}", json={"status": "done"})
    assert [t for t in client.get("/api/tasks").json() if t["id"] == tid][0]["status"] == "done"
    client.patch("/api/campaigns/C03", json={"status": "stopped"})
    alloc = A.allocate_budget(20000)
    assert all(a["campaign_id"] != "C03" for a in alloc["allocation"])


# ---------------------------------------------------------------- AI tools & safety
def test_sql_tool_is_read_only():
    out = C.execute_tool("run_sql", {"sql": "SELECT COUNT(*) FROM tasks"}, {})
    assert out["rows"][0][0] >= 1
    for bad in ("DELETE FROM tasks", "SELECT 1; DROP TABLE tasks", "UPDATE tasks SET status='done'"):
        with pytest.raises(ValueError):
            C.execute_tool("run_sql", {"sql": bad}, {})


def test_calculate_tool():
    assert C.execute_tool("calculate", {"expression": "93000/680"}, {})["result"] == pytest.approx(136.7647, 1e-3)


def test_propose_requires_confirmation():
    n = len(client.get("/api/tasks").json())
    out = C.execute_tool("propose_task", {"title": "AI task", "description": "d", "owner_name": "Dev Malhotra"}, {})
    assert out["status"] == "awaiting_user_confirmation"
    assert len(client.get("/api/tasks").json()) == n            # nothing written yet
    client.post(f"/api/actions/{out['action_id']}/confirm")
    tasks = client.get("/api/tasks").json()
    assert len(tasks) == n + 1 and any(t["source"] == "ai" for t in tasks)
    out2 = C.execute_tool("propose_campaign_change", {"campaign_id": "C02", "status": "paused", "planned_budget_inr": 20000, "reason": "test"}, {})
    client.post(f"/api/actions/{out2['action_id']}/reject")
    assert [c for c in A.campaigns()["campaigns"] if c["campaign_id"] == "C02"][0]["status"] == "active"


# ---------------------------------------------------------------- chat loop with a scripted fake model
class _Block(SimpleNamespace):
    pass


class FakeMessages:
    def __init__(self):
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        if len(self.calls) == 1:
            return SimpleNamespace(stop_reason="tool_use", content=[
                _Block(type="tool_use", id="t1", name="get_kpis", input={}),
                _Block(type="tool_use", id="t2", name="calculate", input={"expression": "2050/2200"})])
        # second call must contain the tool results
        last = kw["messages"][-1]
        assert last["role"] == "user" and last["content"][0]["type"] == "tool_result"
        assert "2050" in last["content"][0]["content"]
        return SimpleNamespace(stop_reason="end_turn", content=[_Block(type="text", text="We reached 2,050 visitors (93.2% of 2,200).")])


def test_chat_loop_with_fake_claude(monkeypatch):
    import anthropic
    fake = FakeMessages()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: SimpleNamespace(beta=SimpleNamespace(messages=fake)))
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "How many visitors vs goal?"}], "as_of": "2025-04-20"}).json()
    assert "2,050" in r["reply"]
    assert [t["tool"] for t in r["trace"]] == ["get_kpis", "calculate"]
    assert fake.calls[0]["model"] == C.CLAUDE_MODEL
    assert "2025-04-20" in fake.calls[0]["system"][1]["text"]


def test_chat_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]}).json()
    assert r["provider"] is None and "not configured" in r["reply"]


def test_import_original_workbook():
    path = os.path.join(os.path.dirname(__file__), "..", "data", "source", "Attendee Dataset.xlsx")
    with open(path, "rb") as f:
        r = client.post("/api/import", files={"file": ("a.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200
    assert A.kpis()["verified_unique_external_visitors"] == 2050


def test_gemini_fallback_and_tool_loop(monkeypatch):
    """Retired model (404) -> falls back; then a function call -> tool runs -> final text."""
    import requests as rq
    calls = []

    class R:
        def __init__(self, code, body): self.status_code, self._b, self.text = code, body, str(body)
        def json(self): return self._b

    def fake_post(url, params=None, json=None, timeout=None):
        calls.append(url)
        if "gemini-2.5-flash" in url:
            return R(404, {"error": {"message": "no longer available"}})
        if len(json["contents"]) == 1:
            return R(200, {"candidates": [{"content": {"role": "model", "parts": [
                {"functionCall": {"name": "get_kpis", "args": {}}, "thoughtSignature": "abc"}]}}]})
        assert json["contents"][1]["parts"][0]["thoughtSignature"] == "abc"      # signature echoed back
        assert json["contents"][2]["parts"][0]["functionResponse"]["name"] == "get_kpis"
        return R(200, {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "2,050 visitors"}]}}]})

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(C, "_gemini_working_model", None)
    monkeypatch.setattr(rq, "post", fake_post)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "visitors?"}], "as_of": "2025-04-20"}).json()
    assert r["provider"] == "gemini" and r["reply"] == "2,050 visitors"
    assert [t["tool"] for t in r["trace"]] == ["get_kpis"]
    assert "gemini-2.5-flash" in calls[0] and "gemini-3.8-flash" in calls[1]


def test_gemini_overload_falls_back(monkeypatch):
    """503 on the preferred models -> retried once, then the next model answers."""
    import requests as rq
    seen = []

    class R:
        def __init__(self, code, body): self.status_code, self._b, self.text = code, body, str(body)
        def json(self): return self._b

    def fake_post(url, params=None, json=None, timeout=None):
        seen.append(url.split("/models/")[1].split(":")[0])
        if "gemini-3.8-flash" in url or "/gemini-flash-latest:" in url:
            return R(503, {"error": {"status": "UNAVAILABLE"}})
        return R(200, {"candidates": [{"content": {"parts": [{"text": "ok from " + seen[-1]}]}}]})

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(C, "_gemini_working_model", None)
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    monkeypatch.setattr(rq, "post", fake_post)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]}).json()
    assert r["reply"] == "ok from gemini-flash-lite-latest"
    assert seen == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-flash-latest", "gemini-flash-latest", "gemini-flash-lite-latest"]
    assert C._gemini_working_model == "gemini-flash-lite-latest"
