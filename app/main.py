"""FastAPI app: REST API + static single-page UI."""
from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path
from typing import Optional

import pandas as pd
from fastapi import FastAPI, HTTPException, UploadFile, File, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import analytics as A
from . import chat as C
from . import db

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    db.init_db(force_reset=False)
    yield


app = FastAPI(title="CampusFest Growth Center", version="1.0", lifespan=lifespan)
STATIC = Path(__file__).resolve().parent.parent / "static"
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")


def _admin(token: Optional[str]):
    if ADMIN_TOKEN and token != ADMIN_TOKEN:
        raise HTTPException(403, "Admin token required (header X-Admin-Token).")


# ------------------------------------------------------------------ read APIs
@app.get("/api/health")
def health():
    return {"ok": True, "data_version": db.data_version(), "db": db.engine().dialect.name}


@app.get("/api/meta")
def meta():
    return {"event": A.event_info(), "ai_provider": C.provider(), "data_version": db.data_version(),
            "db": db.engine().dialect.name,
            "settings": db.fetch_all("SELECT key, value, description FROM settings ORDER BY key"),
            "rules": A.RULES, "reset_protected": bool(ADMIN_TOKEN)}


@app.get("/api/ai-status")
def ai_status():
    """Which AI provider/model is in use (no secrets returned)."""
    return {"provider": C.provider(), "gemini": C.gemini_status()}


@app.get("/api/kpis")
def kpis(asof: Optional[str] = None):
    return A.kpis(asof)


@app.get("/api/campaigns")
def campaigns(asof: Optional[str] = None):
    return A.campaigns(asof)


@app.get("/api/funnel")
def funnel(asof: Optional[str] = None, campaign_id: Optional[str] = None):
    return A.funnel(asof, campaign_id or None)


@app.get("/api/timeseries")
def timeseries(asof: Optional[str] = None, campaign_id: Optional[str] = None):
    return A.timeseries(asof, campaign_id or None)


@app.get("/api/projection")
def projection(asof: Optional[str] = None, lookback_days: int = 14):
    return A.projection(asof, lookback_days)


@app.get("/api/bottlenecks")
def bottlenecks(asof: Optional[str] = None):
    return A.bottlenecks(asof)


@app.get("/api/allocate")
def allocate(amount: float, asof: Optional[str] = None, saturation: float = 0.5):
    return A.allocate_budget(amount, asof, saturation=saturation)


@app.get("/api/data-quality")
def data_quality():
    return A.data_quality()


@app.get("/api/activity")
def activity(limit: int = 100):
    return db.fetch_all("SELECT * FROM activity_log ORDER BY id DESC LIMIT :l", {"l": limit})


# ------------------------------------------------------------------ campaigns mgmt
class CampaignIn(BaseModel):
    campaign_name: str
    channel: str = "other"
    target_audience: str = ""
    objective: str = ""
    owner_name: str = "Unassigned"
    planned_start_at: Optional[str] = None
    planned_end_at: Optional[str] = None
    planned_budget_inr: Optional[int] = None


class CampaignPatch(BaseModel):
    campaign_name: Optional[str] = None
    owner_name: Optional[str] = None
    channel: Optional[str] = None
    objective: Optional[str] = None
    status: Optional[str] = None
    planned_budget_inr: Optional[int] = None
    decision_note: Optional[str] = None


@app.post("/api/campaigns")
def create_campaign(c: CampaignIn):
    ids = [r["campaign_id"] for r in db.fetch_all("SELECT campaign_id FROM campaigns")]
    n = max([int(i[1:]) for i in ids if i[1:].isdigit()] + [0]) + 1
    cid = f"C{n:02d}"
    now = db.now_iso()
    db.execute("""INSERT INTO campaigns(campaign_name,channel,target_audience,objective,owner_name,created_at,planned_start_at,planned_end_at,campaign_id,owner_id)
                  VALUES(:n,:ch,:ta,:ob,:o,:now,:ps,:pe,:cid,NULL)""",
               {"n": c.campaign_name, "ch": c.channel, "ta": c.target_audience, "ob": c.objective, "o": c.owner_name, "now": now,
                "ps": c.planned_start_at, "pe": c.planned_end_at, "cid": cid}, "user", ("create", f"campaign {cid}", c.campaign_name))
    db.execute("INSERT INTO campaign_controls(campaign_id,status,planned_budget_inr,updated_at) VALUES(:c,'active',:b,:t)",
               {"c": cid, "b": c.planned_budget_inr, "t": now})
    return {"campaign_id": cid}


@app.patch("/api/campaigns/{cid}")
def patch_campaign(cid: str, p: CampaignPatch):
    if not db.fetch_all("SELECT 1 FROM campaigns WHERE campaign_id=:c", {"c": cid}):
        raise HTTPException(404, "campaign not found")
    d = p.model_dump(exclude_unset=True)
    base = {k: d[k] for k in ("campaign_name", "owner_name", "channel", "objective") if k in d}
    ctrl = {k: d[k] for k in ("status", "planned_budget_inr", "decision_note") if k in d}
    if base:
        db.execute(f"UPDATE campaigns SET {', '.join(f'{k}=:{k}' for k in base)} WHERE campaign_id=:cid", {**base, "cid": cid},
                   "user", ("update", f"campaign {cid}", str(base)))
        if "campaign_name" in base or "owner_name" in base:
            for t in ("daily_marketing",):
                sets = {k: base[k] for k in ("campaign_name", "owner_name") if k in base}
                db.execute(f"UPDATE {t} SET {', '.join(f'{k}=:{k}' for k in sets)} WHERE campaign_id=:cid", {**sets, "cid": cid})
    if ctrl:
        db.execute(f"UPDATE campaign_controls SET {', '.join(f'{k}=:{k}' for k in ctrl)}, updated_at=:t WHERE campaign_id=:cid",
                   {**ctrl, "t": db.now_iso(), "cid": cid}, "user", ("update", f"campaign {cid}", str(ctrl)))
    return {"ok": True}


# ------------------------------------------------------------------ daily marketing data
class DailyIn(BaseModel):
    campaign_id: str
    activity_date: str
    impressions: int = 0
    clicks: int = 0
    reported_reach: int = 0
    landing_page_sessions: int = 0
    registration_starts: int = 0
    marketing_spend_inr: int = 0
    platform: str = "manual entry"


class DailyPatch(BaseModel):
    impressions: Optional[int] = None
    clicks: Optional[int] = None
    reported_reach: Optional[int] = None
    landing_page_sessions: Optional[int] = None
    registration_starts: Optional[int] = None
    marketing_spend_inr: Optional[int] = None


@app.get("/api/daily")
def list_daily(campaign_id: Optional[str] = None, limit: int = 500):
    sql = "SELECT DISTINCT activity_id, campaign_id, campaign_name, activity_date, impressions, clicks, reported_reach, landing_page_sessions, registration_starts, marketing_spend_inr, platform FROM daily_marketing"
    p = {"l": limit}
    if campaign_id:
        sql += " WHERE campaign_id=:c"; p["c"] = campaign_id
    return db.fetch_all(sql + " ORDER BY activity_date DESC, campaign_id LIMIT :l", p)


@app.post("/api/daily")
def add_daily(r: DailyIn):
    c = db.fetch_all("SELECT campaign_name, owner_name, owner_id FROM campaigns WHERE campaign_id=:c", {"c": r.campaign_id})
    if not c:
        raise HTTPException(404, "campaign not found")
    day = pd.Timestamp(r.activity_date[:10])
    base = f"AD-{r.campaign_id}-{day.strftime('%m%d')}"
    aid, i = base, 1
    while db.fetch_all("SELECT 1 FROM daily_marketing WHERE activity_id=:a", {"a": aid}):
        i += 1; aid = f"{base}-M{i}"
    row = {**r.model_dump(), "activity_date": day.strftime("%Y-%m-%dT00:00:00"), "activity_id": aid, **c[0]}
    db.execute("""INSERT INTO daily_marketing(campaign_name,owner_name,activity_date,impressions,clicks,reported_reach,landing_page_sessions,registration_starts,marketing_spend_inr,platform,activity_id,campaign_id,owner_id)
                  VALUES(:campaign_name,:owner_name,:activity_date,:impressions,:clicks,:reported_reach,:landing_page_sessions,:registration_starts,:marketing_spend_inr,:platform,:activity_id,:campaign_id,:owner_id)""",
               row, "user", ("create", f"daily {aid}", f"spend ₹{r.marketing_spend_inr}, clicks {r.clicks}"))
    return {"activity_id": aid}


@app.patch("/api/daily/{aid}")
def patch_daily(aid: str, p: DailyPatch):
    d = p.model_dump(exclude_unset=True)
    if not d:
        return {"ok": True}
    if not db.fetch_all("SELECT 1 FROM daily_marketing WHERE activity_id=:a", {"a": aid}):
        raise HTTPException(404, "row not found")
    db.execute(f"UPDATE daily_marketing SET {', '.join(f'{k}=:{k}' for k in d)} WHERE activity_id=:a", {**d, "a": aid},
               "user", ("update", f"daily {aid}", str(d)))
    return {"ok": True}


@app.delete("/api/daily/{aid}")
def delete_daily(aid: str):
    db.execute("DELETE FROM daily_marketing WHERE activity_id=:a", {"a": aid}, "user", ("delete", f"daily {aid}", ""))
    return {"ok": True}


# ------------------------------------------------------------------ targets & settings
class TargetIn(BaseModel):
    effective_at: str
    identified_external_people_goal: int
    registration_goal: int
    unique_external_visitors_goal: int
    marketing_budget_inr: int
    target_version: str = "Manual revision"


@app.get("/api/targets")
def get_targets():
    return db.fetch_all("SELECT * FROM targets ORDER BY effective_at")


@app.post("/api/targets")
def add_target(t: TargetIn):
    d = t.model_dump()
    d["effective_at"] = pd.Timestamp(d["effective_at"]).strftime("%Y-%m-%dT%H:%M:%S")
    db.execute("DELETE FROM targets WHERE effective_at=:effective_at", {"effective_at": d["effective_at"]})
    db.execute("""INSERT INTO targets(effective_at,identified_external_people_goal,registration_goal,unique_external_visitors_goal,marketing_budget_inr,target_version)
                  VALUES(:effective_at,:identified_external_people_goal,:registration_goal,:unique_external_visitors_goal,:marketing_budget_inr,:target_version)""",
               d, "user", ("upsert", "targets", str(d)))
    return {"ok": True}


@app.delete("/api/targets/{effective_at}")
def delete_target(effective_at: str):
    rows = db.fetch_all("SELECT effective_at FROM targets")
    if len(rows) <= 1:
        raise HTTPException(400, "At least one target version must remain.")
    ts = pd.Timestamp(effective_at).strftime("%Y-%m-%dT%H:%M:%S")
    if not any(str(r["effective_at"])[:19] == ts for r in rows):
        raise HTTPException(404, "target version not found")
    db.execute("DELETE FROM targets WHERE effective_at=:e", {"e": ts}, "user", ("delete", "targets", ts))
    return {"ok": True}


class SettingIn(BaseModel):
    value: str


@app.put("/api/settings/{key}")
def put_setting(key: str, s: SettingIn):
    if not db.fetch_all("SELECT 1 FROM settings WHERE key=:k", {"k": key}):
        raise HTTPException(404, "unknown setting")
    db.execute("UPDATE settings SET value=:v WHERE key=:k", {"v": s.value, "k": key}, "user", ("update", f"setting {key}", s.value))
    return {"ok": True}


# ------------------------------------------------------------------ tasks
class TaskIn(BaseModel):
    title: str
    description: Optional[str] = None
    campaign_id: Optional[str] = None
    owner_name: Optional[str] = None
    due_date: Optional[str] = None
    status: str = "todo"
    priority: str = "medium"


class TaskPatch(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    campaign_id: Optional[str] = None
    owner_name: Optional[str] = None
    due_date: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None


@app.get("/api/tasks")
def list_tasks():
    return db.fetch_all("""SELECT t.*, c.campaign_name FROM tasks t LEFT JOIN campaigns c ON c.campaign_id=t.campaign_id ORDER BY
        CASE t.status WHEN 'blocked' THEN 0 WHEN 'in_progress' THEN 1 WHEN 'todo' THEN 2 ELSE 3 END, t.due_date""")


@app.post("/api/tasks")
def create_task(t: TaskIn):
    now = db.now_iso()
    db.execute("""INSERT INTO tasks(title,description,campaign_id,owner_name,due_date,status,priority,source,created_at,updated_at)
                  VALUES(:title,:description,:campaign_id,:owner_name,:due_date,:status,:priority,'manual',:now,:now)""",
               {**t.model_dump(), "now": now}, "user", ("create", "task", t.title))
    return {"ok": True}


@app.patch("/api/tasks/{tid}")
def patch_task(tid: int, p: TaskPatch):
    d = p.model_dump(exclude_unset=True)
    if d:
        db.execute(f"UPDATE tasks SET {', '.join(f'{k}=:{k}' for k in d)}, updated_at=:now WHERE id=:id", {**d, "now": db.now_iso(), "id": tid},
                   "user", ("update", f"task #{tid}", str(d)))
    return {"ok": True}


@app.delete("/api/tasks/{tid}")
def delete_task(tid: int):
    db.execute("DELETE FROM tasks WHERE id=:id", {"id": tid}, "user", ("delete", f"task #{tid}", ""))
    return {"ok": True}


# ------------------------------------------------------------------ chat
class ChatIn(BaseModel):
    messages: list[dict]
    as_of: Optional[str] = None


@app.post("/api/chat")
def chat(c: ChatIn):
    return C.chat(c.messages[-20:], {"as_of": c.as_of})


@app.post("/api/actions/{aid}/confirm")
def confirm(aid: str):
    try:
        return C.apply_action(aid)
    except KeyError:
        raise HTTPException(404, "action not found")


@app.post("/api/actions/{aid}/reject")
def reject(aid: str):
    return C.reject_action(aid)


@app.get("/api/actions")
def actions():
    return db.fetch_all("SELECT * FROM pending_actions ORDER BY created_at DESC LIMIT 50")


# ------------------------------------------------------------------ data admin
@app.post("/api/reset")
def reset(x_admin_token: Optional[str] = Header(None)):
    _admin(x_admin_token)
    db.init_db(force_reset=True)
    return {"ok": True, "data_version": db.data_version()}


SHEETS = {"Event": "event", "Targets": "targets", "Campaigns": "campaigns", "Daily Marketing": "daily_marketing", "People": "people",
          "Interest and Engagement": "interactions", "Registrations": "registrations", "Registration History": "registration_history", "Check-ins": "checkins"}


@app.post("/api/import")
async def import_xlsx(file: UploadFile = File(...), x_admin_token: Optional[str] = Header(None)):
    """Replace working data with an uploaded workbook in the original RISA format (same sheet names).
    The heavy parse + write runs in a worker thread so the server keeps answering (including the
    host's health checks) while it works; otherwise a slow free-tier CPU gets the app restarted mid-import."""
    _admin(x_admin_token)
    raw = await file.read()
    return await run_in_threadpool(_import_workbook, raw, file.filename or "workbook.xlsx")


def _import_workbook(raw: bytes, filename: str) -> dict:
    import gc
    try:
        x = pd.ExcelFile(io.BytesIO(raw), engine="openpyxl")
    except Exception:
        raise HTTPException(400, "Could not read workbook (.xlsx expected).")
    missing = [s for s in SHEETS if s not in x.sheet_names]
    if missing:
        raise HTTPException(400, f"Missing sheets: {missing}")
    frames = {}
    for s, t in SHEETS.items():   # parse everything first: a bad sheet must not leave a half-written database
        d = x.parse(s)
        for col in d.columns:
            if str(d[col].dtype).startswith("datetime"):
                d[col] = d[col].dt.strftime("%Y-%m-%dT%H:%M:%S")
        frames[t] = d
    del x, raw
    A._cache.update({"version": None, "data": None}); A._memo.clear(); gc.collect()
    with db._lock:
        with db.engine().begin() as conn:
            for t, d in frames.items():
                db.write_table(d, t, conn)
            db.log(conn, "user", "import", "dataset", f"Imported workbook {filename}")
            db.bump_version(conn)
    del frames
    gc.collect()
    db.init_db(force_reset=False)
    return {"ok": True, "data_version": db.data_version()}


@app.get("/api/export/tasks.csv")
def export_tasks():
    df = pd.DataFrame(db.fetch_all("SELECT * FROM tasks ORDER BY id"))
    buf = io.StringIO(); df.to_csv(buf, index=False)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=tasks.csv"})


# ------------------------------------------------------------------ static
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
