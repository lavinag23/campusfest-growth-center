"""Database layer.

SQLite by default (file in ./data/growth.db); set DATABASE_URL to a Postgres URL
(e.g. Supabase / Neon / Render Postgres) for durable hosted persistence.

Source tables are loaded once from data/source/*.csv (the original RISA dataset,
kept untouched on disk). The app reads and writes the *working* copies in the DB,
so edits made in the UI or by the AI copilot flow straight into the analytics.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text, inspect

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "data" / "source"

SOURCE_TABLES = [
    "event", "targets", "campaigns", "daily_marketing", "people",
    "interactions", "registrations", "registration_history", "checkins",
]

DATE_COLS = {
    "event": ["history_start", "history_end", "event_starts_at", "event_ends_at"],
    "targets": ["effective_at"],
    "campaigns": ["created_at", "planned_start_at", "planned_end_at"],
    "daily_marketing": ["activity_date"],
    "people": ["first_seen_at"],
    "interactions": ["occurred_at"],
    "registrations": ["registered_at"],
    "registration_history": ["effective_at"],
    "checkins": ["occurred_at"],
}

DEFAULT_SETTINGS = {
    # Planning assumptions (NOT sourced facts) used only for forward projections.
    "assumed_show_rate": ("0.70", "Assumed share of active registrations that will attend (used pre-event). Sourced 2025 actual was 68.75% of all external registrations."),
    "assumed_walk_in_share": ("0.06", "Assumed walk-ins as a share of registered visitors (2025 actual: 125 walk-ins vs 1,925 registered visitors = 6.5%)."),
    "registration_close": ("2025-04-11", "Last day registrations are expected (2025 data: last registration 10 Apr)."),
    "venue_capacity_per_day": ("2500", "Assumed venue gate capacity per day (assumption; not in source data)."),
}

_lock = threading.RLock()
_engine = None


def _db_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url
    path = Path(os.environ.get("SQLITE_PATH", ROOT / "data" / "growth.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


def engine():
    global _engine
    if _engine is None:
        url = _db_url()
        kw = {"future": True}
        if url.startswith("sqlite"):
            kw["connect_args"] = {"check_same_thread": False}
        else:
            kw["pool_pre_ping"] = True
        _engine = create_engine(url, **kw)
    return _engine


def is_sqlite() -> bool:
    return engine().dialect.name == "sqlite"


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


APP_DDL = [
    """CREATE TABLE IF NOT EXISTS meta (key VARCHAR(64) PRIMARY KEY, value TEXT)""",
    """CREATE TABLE IF NOT EXISTS settings (key VARCHAR(64) PRIMARY KEY, value TEXT, description TEXT)""",
    """CREATE TABLE IF NOT EXISTS campaign_controls (
        campaign_id VARCHAR(16) PRIMARY KEY,
        status VARCHAR(16) NOT NULL DEFAULT 'active',
        planned_budget_inr INTEGER,
        decision_note TEXT,
        updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY {autoinc},
        title TEXT NOT NULL,
        description TEXT,
        campaign_id VARCHAR(16),
        owner_name TEXT,
        due_date TEXT,
        status VARCHAR(16) NOT NULL DEFAULT 'todo',
        priority VARCHAR(8) NOT NULL DEFAULT 'medium',
        source VARCHAR(16) NOT NULL DEFAULT 'manual',
        created_at TEXT,
        updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS activity_log (
        id INTEGER PRIMARY KEY {autoinc},
        at TEXT, actor TEXT, action TEXT, entity TEXT, detail TEXT)""",
    """CREATE TABLE IF NOT EXISTS pending_actions (
        id VARCHAR(40) PRIMARY KEY,
        kind VARCHAR(32), payload TEXT, summary TEXT,
        status VARCHAR(16) DEFAULT 'proposed', created_at TEXT, resolved_at TEXT)""",
]


def _autoinc() -> str:
    return "AUTOINCREMENT" if is_sqlite() else ""


def _pg_fix(sql: str) -> str:
    if is_sqlite():
        return sql.replace("{autoinc}", "AUTOINCREMENT")
    return sql.replace("INTEGER PRIMARY KEY {autoinc}", "SERIAL PRIMARY KEY")


def read_source_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(SOURCE_DIR / f"{name}.csv")


def write_table(df: pd.DataFrame, name: str, conn) -> None:
    """Replace a table with df.
    SQLite: pandas executemany (fast locally).
    Postgres: create the empty table with pandas, then stream rows with COPY. COPY needs far less CPU
    than building multi-row INSERT statements, which matters on small free-tier instances."""
    if conn.dialect.name == "sqlite":
        df.to_sql(name, conn, if_exists="replace", index=False)
        return
    df.head(0).to_sql(name, conn, if_exists="replace", index=False)
    cols = ", ".join('"' + c.replace('"', '""') + '"' for c in df.columns)
    clean = df.astype(object).where(pd.notna(df), None)
    raw = conn.connection.dbapi_connection
    with raw.cursor() as cur:
        with cur.copy(f'COPY "{name}" ({cols}) FROM STDIN') as cp:
            for row in clean.itertuples(index=False, name=None):
                cp.write_row([v.item() if hasattr(v, "item") else v for v in row])


def load_source_tables(conn) -> None:
    """(Re)load the original dataset into working tables."""
    import gc
    for name in SOURCE_TABLES:
        df = read_source_csv(name)
        write_table(df, name, conn)
        del df
        gc.collect()


SEED_TASKS = [
    ("Cap Paid Social at current weekly spend; move ₹15K to Student Referrals", "C02", "Arjun Verma", "2025-03-20", "high",
     "Paid Social cost/registration is ~2x portfolio average and only 50% of its registrants attend (2025 data)."),
    ("Launch referral double-reward for confirmed friends", "C05", "Dev Malhotra", "2025-03-22", "high",
     "Referrals have the lowest cost per attendee; test a 2-sided reward on confirmed status, not on form-start."),
    ("Creator brief v2: drive to registration, not views", "C03", "Nisha Rao", "2025-03-25", "medium",
     "Creator Partners has the highest cost per attendee; tighten CTA and track code-level registrations."),
    ("Add 20 more college clubs to group-registration programme", "C04", "Meera Iyer", "2025-03-28", "medium",
     "College Partnerships have the best show-up rate (~86%)."),
    ("Reminder sequence (D-7, D-2, D-0) to confirmed registrants", None, "Meera Iyer", "2025-04-05", "high",
     "Show-up is the biggest leak between registration and attendance."),
]


def init_db(force_reset: bool = False) -> None:
    with _lock:
        eng = engine()
        with eng.begin() as conn:
            for ddl in APP_DDL:
                conn.execute(text(_pg_fix(ddl)))
            existing = set(inspect(conn).get_table_names())
            need_load = force_reset or not all(t in existing for t in SOURCE_TABLES)
            if need_load:
                load_source_tables(conn)
                conn.execute(text("DELETE FROM campaign_controls"))
                conn.execute(text("DELETE FROM pending_actions"))
                conn.execute(text("DELETE FROM tasks"))
                conn.execute(text("DELETE FROM activity_log"))
                conn.execute(text("DELETE FROM settings"))
            for k, (v, d) in DEFAULT_SETTINGS.items():
                row = conn.execute(text("SELECT 1 FROM settings WHERE key=:k"), {"k": k}).first()
                if not row:
                    conn.execute(text("INSERT INTO settings(key,value,description) VALUES(:k,:v,:d)"), {"k": k, "v": v, "d": d})
            # campaign controls for any campaign missing one
            camps = conn.execute(text("SELECT campaign_id FROM campaigns")).fetchall()
            for (cid,) in camps:
                row = conn.execute(text("SELECT 1 FROM campaign_controls WHERE campaign_id=:c"), {"c": cid}).first()
                if not row:
                    conn.execute(text("INSERT INTO campaign_controls(campaign_id,status,updated_at) VALUES(:c,'active',:t)"), {"c": cid, "t": now_iso()})
            if need_load:
                for title, cid, owner, due, prio, desc in SEED_TASKS:
                    conn.execute(text("""INSERT INTO tasks(title,description,campaign_id,owner_name,due_date,status,priority,source,created_at,updated_at)
                        VALUES(:t,:d,:c,:o,:due,'todo',:p,'seed',:now,:now)"""),
                                 {"t": title, "d": desc, "c": cid, "o": owner, "due": due, "p": prio, "now": now_iso()})
                log(conn, "system", "reset", "dataset", "Loaded original RISA attendee dataset into working tables")
            bump_version(conn)


def log(conn, actor: str, action: str, entity: str, detail: str) -> None:
    conn.execute(text("INSERT INTO activity_log(at,actor,action,entity,detail) VALUES(:a,:b,:c,:d,:e)"),
                 {"a": now_iso(), "b": actor, "c": action, "d": entity, "e": detail})


def bump_version(conn) -> None:
    row = conn.execute(text("SELECT value FROM meta WHERE key='data_version'")).first()
    v = int(row[0]) + 1 if row else 1
    if row:
        conn.execute(text("UPDATE meta SET value=:v WHERE key='data_version'"), {"v": str(v)})
    else:
        conn.execute(text("INSERT INTO meta(key,value) VALUES('data_version',:v)"), {"v": str(v)})


def data_version() -> int:
    with engine().connect() as conn:
        row = conn.execute(text("SELECT value FROM meta WHERE key='data_version'")).first()
        return int(row[0]) if row else 0


def read_table(name: str) -> pd.DataFrame:
    with engine().connect() as conn:
        df = pd.read_sql(text(f"SELECT * FROM {name}"), conn)
    for c in DATE_COLS.get(name, []):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


def execute(sql: str, params: dict | None = None, actor: str | None = None, log_entry: tuple | None = None):
    with _lock:
        with engine().begin() as conn:
            res = conn.execute(text(sql), params or {})
            if log_entry:
                log(conn, actor or "user", *log_entry)
            bump_version(conn)
            return res


def fetch_all(sql: str, params: dict | None = None) -> list[dict]:
    with engine().connect() as conn:
        res = conn.execute(text(sql), params or {})
        return [dict(r._mapping) for r in res]


def read_only_query(sql: str, limit: int = 200) -> dict:
    """Run a single read-only SELECT for the AI analyst."""
    s = sql.strip().rstrip(";").strip()
    low = s.lower()
    if ";" in s:
        raise ValueError("Only a single statement is allowed.")
    if not (low.startswith("select") or low.startswith("with")):
        raise ValueError("Only SELECT / WITH queries are allowed.")
    banned = ["insert ", "update ", "delete ", "drop ", "alter ", "create ", "attach ", "pragma", "replace ", "vacuum", "grant ", "truncate"]
    if any(b in low for b in banned):
        raise ValueError("Query contains a forbidden keyword; the analyst SQL tool is read-only.")
    eng = engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            conn.exec_driver_sql("PRAGMA query_only = ON")
        else:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            res = conn.execute(text(s))
            cols = list(res.keys())
            rows = res.fetchmany(limit + 1)
        finally:
            if eng.dialect.name == "sqlite":
                conn.exec_driver_sql("PRAGMA query_only = OFF")
            conn.rollback()
    truncated = len(rows) > limit
    rows = rows[:limit]
    return {"columns": cols, "rows": [list(map(_jsonable, r)) for r in rows], "row_count": len(rows), "truncated": truncated}


def _jsonable(v):
    if v is None:
        return None
    if isinstance(v, (int, float, str, bool)):
        return v
    return str(v)
