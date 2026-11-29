"""Analytics engine: point-in-time (as-of) funnel metrics for CampusFest.

Rules implemented from the dataset's Read-me (sourced) — see README "Metric definitions":
  * A selected date D means end of day D in Asia/Kolkata. Every record is filtered to <= D 23:59:59.
  * Exact duplicate IDs (activity_id, history_id, event_id, interaction_id) are import copies -> counted once.
  * Registration status at D = latest registration_history version with effective_at <= D.
  * Verified visitor = distinct EXTERNAL person with >=1 check-in where result='admitted' AND verification='verified'.
    Internal / staff / test people, denied and pending scans are excluded. Multiple admissions = one visitor.
  * Identified people = distinct external people with first_seen_at <= D.
  * Spend = sum of net ledger marketing_spend_inr with activity_date <= D (credits are negative).
  * Targets/budget = latest target version with effective_at <= D.
  * Attribution (default): registration -> its recorded acquisition campaign; visitor -> campaign on the
    admission record (= the registration's campaign). Walk-ins have no campaign (unattributed).
Anything forward-looking (projections, allocation) is an ASSUMPTION and labelled as such.
"""
from __future__ import annotations

import math
import threading
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import db

_cache_lock = threading.Lock()
_cache: dict = {"version": None, "data": None}

ACTIVE_STATUSES = {"confirmed", "waitlisted", "interested"}

RULES = {
    "min_regs_for_decision": 30,
    "scale_cpea_ratio": 0.80,   # cost per expected attendee <= 80% of portfolio -> SCALE
    "fix_cpea_ratio": 1.30,     # >= 130% of portfolio -> FIX
    "stop_cpea_ratio": 2.00,    # >= 200% of portfolio AND a quality red flag -> STOP / cut
    "quality_flag_ratio": 1.50, # cancel or opt-out rate >= 150% of portfolio = quality red flag
}


# --------------------------------------------------------------------------- loading

import copy
import functools

_memo: dict = {}
_memo_lock = threading.Lock()


def memo(fn):
    """Cache results per data version: any write bumps the version and invalidates everything."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        v = db.data_version()
        key = (fn.__name__, v, args, tuple(sorted(kwargs.items())))
        with _memo_lock:
            if key in _memo:
                return copy.deepcopy(_memo[key])
        out = fn(*args, **kwargs)
        with _memo_lock:
            if len(_memo) > 500 or any(k[1] != v for k in list(_memo)[:1]):
                for k in [k for k in _memo if k[1] != v]:
                    _memo.pop(k, None)
                if len(_memo) > 500:
                    _memo.clear()
            _memo[key] = out
        return copy.deepcopy(out)
    return wrapper


def _load() -> dict:
    v = db.data_version()
    with _cache_lock:
        if _cache["version"] == v and _cache["data"] is not None:
            return _cache["data"]
    d = {name: db.read_table(name) for name in db.SOURCE_TABLES}
    d["controls"] = db.read_table("campaign_controls")
    d["settings"] = {r["key"]: r["value"] for r in db.fetch_all("SELECT key, value FROM settings")}
    # dedupe import copies
    d["daily_marketing"] = d["daily_marketing"].drop_duplicates("activity_id")
    d["registration_history"] = d["registration_history"].drop_duplicates("history_id")
    d["checkins"] = d["checkins"].drop_duplicates("event_id")
    d["interactions"] = d["interactions"].drop_duplicates("interaction_id")
    d["people"] = d["people"].drop_duplicates("person_id")
    d["registrations"] = d["registrations"].drop_duplicates("registration_id")
    ptype = d["people"].set_index("person_id")["person_type"]
    d["ptype"] = ptype
    for t in ("registrations", "checkins", "registration_history", "interactions"):
        d[t]["person_type"] = d[t]["person_id"].map(ptype).fillna("unknown")
    for c in ("impressions", "clicks", "reported_reach", "landing_page_sessions", "registration_starts", "marketing_spend_inr"):
        d["daily_marketing"][c] = pd.to_numeric(d["daily_marketing"][c], errors="coerce").fillna(0)
    with _cache_lock:
        _cache["version"], _cache["data"] = v, d
    return d


def settings() -> dict:
    return dict(_load()["settings"])


def _sf(key: str, default: float) -> float:
    try:
        return float(_load()["settings"].get(key, default))
    except (TypeError, ValueError):
        return default


def event_info() -> dict:
    e = _load()["event"].iloc[0]
    return {
        "event_name": e["event_name"],
        "history_start": e["history_start"].date().isoformat(),
        "history_end": e["history_end"].date().isoformat(),
        "event_starts_at": e["event_starts_at"].isoformat(),
        "event_ends_at": e["event_ends_at"].isoformat(),
        "timezone": e["timezone"], "currency": e["currency"],
    }


def parse_asof(asof: str | None) -> pd.Timestamp:
    """End of the selected day (IST, naive timestamps are IST)."""
    if not asof:
        asof = event_info()["history_end"]
    d = pd.Timestamp(str(asof)[:10])
    return d + pd.Timedelta(hours=23, minutes=59, seconds=59)


# --------------------------------------------------------------------------- snapshot

def _snapshot(asof: str | None) -> dict:
    d = _load()
    end = parse_asof(asof)
    s = {"end": end, "asof": end.date().isoformat()}
    people = d["people"]
    s["people_ext"] = people[(people.person_type == "external") & (people.first_seen_at <= end)]
    regs = d["registrations"]
    regs = regs[(regs.person_type == "external") & (regs.registered_at <= end)].copy()
    hist = d["registration_history"]
    hist = hist[hist.effective_at <= end].sort_values(["effective_at", "history_id"])
    latest = hist.groupby("registration_id").tail(1).set_index("registration_id")["status"]
    regs["status"] = regs["registration_id"].map(latest).fillna("interested")
    chk = d["checkins"]
    chk_d = chk[chk.occurred_at <= end]
    verified = chk_d[(chk_d.result == "admitted") & (chk_d.verification == "verified") & (chk_d.person_type == "external")]
    visitors = verified.sort_values("occurred_at").groupby("person_id").head(1)
    regs["attended"] = regs["person_id"].isin(set(visitors.person_id))
    s["regs"] = regs
    s["checkins_all"] = chk_d
    s["visitors"] = visitors
    dm = d["daily_marketing"]
    s["daily"] = dm[dm.activity_date <= end]
    inter = d["interactions"]
    s["interactions"] = inter[(inter.occurred_at <= end) & (inter.person_type == "external")]
    t = d["targets"]
    t = t[t.effective_at <= end].sort_values("effective_at")
    s["target"] = t.iloc[-1].to_dict() if len(t) else None
    return s


def _target_dict(t) -> dict | None:
    if t is None:
        return None
    return {
        "target_version": t["target_version"],
        "effective_at": pd.Timestamp(t["effective_at"]).isoformat(),
        "identified_external_people_goal": int(t["identified_external_people_goal"]),
        "registration_goal": int(t["registration_goal"]),
        "unique_external_visitors_goal": int(t["unique_external_visitors_goal"]),
        "marketing_budget_inr": int(t["marketing_budget_inr"]),
    }


def _div(a, b):
    try:
        if b in (0, None) or (isinstance(b, float) and math.isnan(b)):
            return None
        return a / b
    except Exception:
        return None


def _r(x, n=4):
    if x is None:
        return None
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        if math.isnan(x) or math.isinf(x):
            return None
        return round(float(x), n)
    return x


# --------------------------------------------------------------------------- KPIs

@memo
def kpis(asof: str | None = None) -> dict:
    s = _snapshot(asof)
    regs, vis, daily = s["regs"], s["visitors"], s["daily"]
    tgt = _target_dict(s["target"])
    n_people = int(s["people_ext"].person_id.nunique())
    n_regs = int(regs.person_id.nunique())
    st = regs.status.value_counts().to_dict()
    n_vis = int(vis.person_id.nunique())
    n_walk = int(vis.registration_id.isna().sum())
    n_reg_vis = n_vis - n_walk
    spend = float(daily.marketing_spend_inr.sum())
    active = sum(int(st.get(k, 0)) for k in ACTIVE_STATUSES)
    chk = s["checkins_all"]
    out = {
        "as_of": s["asof"],
        "identified_external_people": n_people,
        "registered_external_people": n_regs,
        "active_registrations": active,
        "status_breakdown": {k: int(st.get(k, 0)) for k in ["confirmed", "waitlisted", "interested", "cancelled"]},
        "verified_unique_external_visitors": n_vis,
        "registered_visitors": n_reg_vis,
        "walk_in_visitors": n_walk,
        "show_up_rate_of_registrations": _r(_div(n_reg_vis, n_regs)) if n_vis else None,
        "show_up_rate_of_confirmed": _r(_div(int(regs[(regs.status == "confirmed") & regs.attended].shape[0]), int(st.get("confirmed", 0)))) if n_vis else None,
        "lead_to_registration_rate": _r(_div(n_regs, n_people)),
        "marketing_spend_inr": int(round(spend)),
        "impressions": int(daily.impressions.sum()),
        "clicks": int(daily.clicks.sum()),
        "landing_page_sessions": int(daily.landing_page_sessions.sum()),
        "anonymous_registration_starts": int(daily.registration_starts.sum()),
        "cost_per_identified_person_inr": _r(_div(spend, n_people), 2),
        "cost_per_registration_inr": _r(_div(spend, n_regs), 2),
        "cost_per_verified_visitor_inr": _r(_div(spend, n_vis), 2) if n_vis else None,
        "targets": tgt,
        "excluded_checkin_records": {
            "non_external_admissions": int(chk[(chk.person_type != "external")].shape[0]),
            "denied": int((chk.result == "denied").sum()),
            "pending_or_unverified": int(((chk.result == "pending") | (chk.verification == "unverified")).sum()),
            "repeat_admissions_same_person": int(chk[(chk.result == "admitted") & (chk.verification == "verified") & (chk.person_type == "external")].shape[0] - n_vis),
        },
    }
    if tgt:
        out["progress_vs_target"] = {
            "identified_people_pct": _r(_div(n_people, tgt["identified_external_people_goal"])),
            "registrations_pct": _r(_div(n_regs, tgt["registration_goal"])),
            "visitors_pct": _r(_div(n_vis, tgt["unique_external_visitors_goal"])),
            "budget_used_pct": _r(_div(spend, tgt["marketing_budget_inr"])),
            "budget_remaining_inr": int(tgt["marketing_budget_inr"] - spend),
        }
    return out


# --------------------------------------------------------------------------- campaigns

@memo
def _campaign_frame(asof: str | None) -> tuple[pd.DataFrame, dict]:
    d = _load()
    s = _snapshot(asof)
    camps = d["campaigns"][["campaign_id", "campaign_name", "channel", "owner_name", "target_audience", "objective", "planned_start_at", "planned_end_at"]].copy()
    ctrl = d["controls"].set_index("campaign_id") if len(d["controls"]) else pd.DataFrame()
    daily = s["daily"].groupby("campaign_id")[["marketing_spend_inr", "impressions", "clicks", "landing_page_sessions", "registration_starts"]].sum()
    leads = s["people_ext"].groupby("first_campaign_id").size()
    regs = s["regs"]
    g = regs.groupby("campaign_id")
    reg_n = g.size()
    stat = regs.pivot_table(index="campaign_id", columns="status", values="registration_id", aggfunc="count").fillna(0)
    att = regs[regs.attended].groupby("campaign_id").size()
    vis_c = s["visitors"].groupby("campaign_id").size()
    inter = s["interactions"]
    optout = inter[inter.event_type == "opted_out"].groupby("campaign_id").person_id.nunique()
    end = s["end"]
    last7 = regs[regs.registered_at > end - pd.Timedelta(days=7)].groupby("campaign_id").size()
    prev7 = regs[(regs.registered_at <= end - pd.Timedelta(days=7)) & (regs.registered_at > end - pd.Timedelta(days=14))].groupby("campaign_id").size()
    spend7 = s["daily"][s["daily"].activity_date > end - pd.Timedelta(days=7)].groupby("campaign_id").marketing_spend_inr.sum()
    show_assume = _sf("assumed_show_rate", 0.70)
    event_started = end >= d["event"].iloc[0]["event_starts_at"]

    rows = []
    for _, c in camps.iterrows():
        cid = c.campaign_id
        dm = daily.loc[cid] if cid in daily.index else pd.Series(dtype=float)
        spend = float(dm.get("marketing_spend_inr", 0) or 0)
        n_leads = int(leads.get(cid, 0)); n_regs = int(reg_n.get(cid, 0))
        sts = stat.loc[cid] if cid in stat.index else pd.Series(dtype=float)
        conf = int(sts.get("confirmed", 0)); canc = int(sts.get("cancelled", 0)); wait = int(sts.get("waitlisted", 0)); intr = int(sts.get("interested", 0))
        active = conf + wait + intr
        n_att = int(att.get(cid, 0))
        n_vis = int(vis_c.get(cid, 0))
        expected_att = n_vis if event_started else active * show_assume
        row = {
            "campaign_id": cid, "campaign_name": c.campaign_name, "channel": c.channel, "owner_name": c.owner_name,
            "status": (ctrl.loc[cid, "status"] if cid in ctrl.index else "active"),
            "planned_budget_inr": (None if cid not in ctrl.index or pd.isna(ctrl.loc[cid, "planned_budget_inr"]) else int(ctrl.loc[cid, "planned_budget_inr"])),
            "decision_note": (None if cid not in ctrl.index or pd.isna(ctrl.loc[cid, "decision_note"]) else ctrl.loc[cid, "decision_note"]),
            "spend_inr": int(round(spend)),
            "impressions": int(dm.get("impressions", 0) or 0), "clicks": int(dm.get("clicks", 0) or 0),
            "landing_page_sessions": int(dm.get("landing_page_sessions", 0) or 0),
            "anonymous_registration_starts": int(dm.get("registration_starts", 0) or 0),
            "identified_leads": n_leads, "registrations": n_regs, "active_registrations": active,
            "confirmed": conf, "waitlisted": wait, "interested": intr, "cancelled": canc,
            "verified_visitors": n_vis, "registrants_attended": n_att,
            "opted_out_people": int(optout.get(cid, 0)),
            "ctr": _r(_div(dm.get("clicks", 0), dm.get("impressions", 0))),
            "lead_to_registration": _r(_div(n_regs, n_leads)),
            "cancel_rate": _r(_div(canc, n_regs)),
            "opt_out_rate": _r(_div(int(optout.get(cid, 0)), n_leads)),
            "show_up_rate": _r(_div(n_att, n_regs)) if event_started else None,
            "cost_per_lead_inr": _r(_div(spend, n_leads), 2),
            "cost_per_registration_inr": _r(_div(spend, n_regs), 2),
            "cost_per_verified_visitor_inr": _r(_div(spend, n_vis), 2) if event_started else None,
            "expected_attendees": _r(expected_att, 1),
            "expected_attendees_basis": "actual verified visitors" if event_started else f"active registrations x assumed show rate {show_assume:.0%} (assumption)",
            "cost_per_expected_attendee_inr": _r(_div(spend, expected_att), 2),
            "regs_last_7d": int(last7.get(cid, 0)), "regs_prev_7d": int(prev7.get(cid, 0)),
            "regs_wow_change": _r(_div(int(last7.get(cid, 0)) - int(prev7.get(cid, 0)), int(prev7.get(cid, 0)))),
            "spend_last_7d_inr": int(spend7.get(cid, 0)),
        }
        rows.append(row)
    df = pd.DataFrame(rows)
    tot_spend = df.spend_inr.sum(); tot_exp = df.expected_attendees.fillna(0).sum()
    port = {
        "spend_inr": int(tot_spend),
        "registrations": int(df.registrations.sum()),
        "verified_visitors_attributed": int(df.verified_visitors.sum()),
        "cost_per_expected_attendee_inr": _r(_div(tot_spend, tot_exp), 2),
        "cost_per_registration_inr": _r(_div(tot_spend, df.registrations.sum()), 2),
        "lead_to_registration": _r(_div(df.registrations.sum(), df.identified_leads.sum())),
        "cancel_rate": _r(_div(df.cancelled.sum(), df.registrations.sum())),
        "opt_out_rate": _r(_div(df.opted_out_people.sum(), df.identified_leads.sum())),
        "show_up_rate": _r(_div(df.registrants_attended.sum(), df.registrations.sum())) if event_started else None,
        "event_started": bool(event_started),
    }
    return df, port


def recommend(row: dict, port: dict) -> dict:
    """Transparent Scale / Keep / Fix / Stop rule. Returns verdict + reasons."""
    reasons = []
    if row["registrations"] < RULES["min_regs_for_decision"]:
        return {"verdict": "insufficient data", "reasons": [f"only {row['registrations']} registrations (< {RULES['min_regs_for_decision']}); keep testing before deciding"]}
    pc = port.get("cost_per_expected_attendee_inr") or 0
    c = row.get("cost_per_expected_attendee_inr")
    ratio = _div(c, pc) if (c is not None and pc) else None
    qflags = []
    for k in ("cancel_rate", "opt_out_rate"):
        if row.get(k) is not None and port.get(k) and row[k] >= RULES["quality_flag_ratio"] * port[k]:
            qflags.append(f"{k.replace('_', ' ')} {row[k]:.1%} vs portfolio {port[k]:.1%}")
    if port.get("show_up_rate") and row.get("show_up_rate") is not None and row["show_up_rate"] < 0.8 * port["show_up_rate"]:
        qflags.append(f"show-up rate {row['show_up_rate']:.1%} vs portfolio {port['show_up_rate']:.1%}")
    if ratio is None:
        if row["spend_inr"] <= 0:
            return {"verdict": "keep", "reasons": ["no paid spend recorded; registrations are free"]}
        return {"verdict": "insufficient data", "reasons": ["no expected attendees yet"]}
    reasons.append(f"cost per expected attendee ₹{c:,.0f} = {ratio:.2f}x portfolio (₹{pc:,.0f})")
    lr = row.get("lead_to_registration"); plr = port.get("lead_to_registration")
    if ratio >= RULES["stop_cpea_ratio"] and qflags:
        v = "stop / cut"
    elif ratio <= RULES["scale_cpea_ratio"] and (lr is None or plr is None or lr >= plr * 0.95) and not qflags:
        v = "scale"
    elif ratio >= RULES["fix_cpea_ratio"] or qflags:
        v = "fix"
    else:
        v = "keep"
    reasons += qflags
    if lr is not None and plr:
        reasons.append(f"lead→registration {lr:.1%} vs portfolio {plr:.1%}")
    return {"verdict": v, "reasons": reasons, "cost_ratio_vs_portfolio": _r(ratio, 3)}


@memo
def campaigns(asof: str | None = None) -> dict:
    df, port = _campaign_frame(asof)
    out = []
    for row in df.to_dict("records"):
        row = {k: _r(v) if not isinstance(v, str) else v for k, v in row.items()}
        row["recommendation"] = recommend(row, port)
        row["spend_share"] = _r(_div(row["spend_inr"], port["spend_inr"]))
        row["registration_share"] = _r(_div(row["registrations"], port["registrations"]))
        out.append(row)
    return {"as_of": parse_asof(asof).date().isoformat(), "portfolio": port, "campaigns": out, "rules": RULES}


# --------------------------------------------------------------------------- funnel

@memo
def funnel(asof: str | None = None, campaign_id: str | None = None) -> dict:
    s = _snapshot(asof)
    daily, people, regs, vis = s["daily"], s["people_ext"], s["regs"], s["visitors"]
    if campaign_id:
        daily = daily[daily.campaign_id == campaign_id]
        people = people[people.first_campaign_id == campaign_id]
        regs = regs[regs.campaign_id == campaign_id]
        vis = vis[vis.campaign_id == campaign_id]
    n_regs = int(regs.person_id.nunique())
    stages = [
        ("Impressions (anonymous events)", int(daily.impressions.sum()), "platform"),
        ("Clicks (anonymous events)", int(daily.clicks.sum()), "platform"),
        ("Landing-page sessions (anonymous)", int(daily.landing_page_sessions.sum()), "platform"),
        ("Registration form starts (anonymous)", int(daily.registration_starts.sum()), "platform"),
        ("Identified external people", int(people.person_id.nunique()), "person-level"),
        ("Registered external people", n_regs, "person-level"),
        ("Active registrations (not cancelled)", int(regs[regs.status.isin(ACTIVE_STATUSES)].shape[0]), "person-level"),
        ("Confirmed", int((regs.status == "confirmed").sum()), "person-level"),
        ("Verified unique external visitors", int(vis.person_id.nunique()), "person-level"),
    ]
    out = []
    prev = None
    for name, val, kind in stages:
        out.append({"stage": name, "value": val, "kind": kind, "conversion_from_previous": _r(_div(val, prev)) if prev else None})
        prev = val
    note = ("Anonymous platform counts (impressions→form starts) are events, not unique people; the step from "
            "anonymous form starts to identified people is NOT a true conversion rate. Visitors include walk-ins "
            "with no campaign when no campaign filter is applied.")
    return {"as_of": s["asof"], "campaign_id": campaign_id, "stages": out, "note": note}


# --------------------------------------------------------------------------- time series

@memo
def timeseries(asof: str | None = None, campaign_id: str | None = None) -> dict:
    d = _load()
    s = _snapshot(asof)
    start = pd.Timestamp(event_info()["history_start"])
    days = pd.date_range(start, s["end"].normalize(), freq="D")
    people, regs, daily, vis = s["people_ext"], s["regs"], s["daily"], s["visitors"]
    if campaign_id:
        people = people[people.first_campaign_id == campaign_id]
        regs = regs[regs.campaign_id == campaign_id]
        daily = daily[daily.campaign_id == campaign_id]
        vis = vis[vis.campaign_id == campaign_id]
    def cum(series_dates):
        c = series_dates.dt.normalize().value_counts().reindex(days, fill_value=0).sort_index()
        return c.cumsum().astype(int).tolist(), c.astype(int).tolist()
    leads_c, leads_d = cum(people.first_seen_at)
    regs_c, regs_d = cum(regs.registered_at)
    vis_c, vis_d = cum(vis.occurred_at)
    sp = daily.groupby(daily.activity_date.dt.normalize()).marketing_spend_inr.sum().reindex(days, fill_value=0)
    # target pace (linear from history start to event start) using target version in force each day
    t = d["targets"].sort_values("effective_at")
    ev_start = d["event"].iloc[0]["event_starts_at"].normalize()
    span = max((ev_start - start).days, 1)
    pace_regs, pace_vis, budget = [], [], []
    for day in days:
        tv = t[t.effective_at <= day + pd.Timedelta(hours=23, minutes=59)]
        if not len(tv):
            pace_regs.append(None); pace_vis.append(None); budget.append(None); continue
        tv = tv.iloc[-1]
        frac = min(max((day - start).days / span, 0), 1)
        pace_regs.append(round(float(tv.registration_goal) * frac, 1))
        pace_vis.append(int(tv.unique_external_visitors_goal))
        budget.append(int(tv.marketing_budget_inr))
    # weekly registrations by campaign
    wk = s["regs"].copy()
    wk["week"] = wk.registered_at.dt.to_period("W-SUN").apply(lambda p: p.start_time.date().isoformat())
    weekly = wk.pivot_table(index="week", columns="campaign_id", values="registration_id", aggfunc="count").fillna(0).astype(int)
    return {
        "as_of": s["asof"], "campaign_id": campaign_id,
        "dates": [x.date().isoformat() for x in days],
        "cumulative_identified_people": leads_c, "daily_identified_people": leads_d,
        "cumulative_registrations": regs_c, "daily_registrations": regs_d,
        "cumulative_verified_visitors": vis_c,
        "daily_spend_inr": [int(x) for x in sp.tolist()],
        "cumulative_spend_inr": [int(x) for x in sp.cumsum().tolist()],
        "registration_target_linear_pace": pace_regs,
        "visitor_goal": pace_vis, "budget_inr": budget,
        "weekly_registrations_by_campaign": {"weeks": list(weekly.index), "series": {c: weekly[c].tolist() for c in weekly.columns}},
    }


# --------------------------------------------------------------------------- projections

@memo
def projection(asof: str | None = None, lookback_days: int = 14) -> dict:
    d = _load()
    s = _snapshot(asof)
    k = kpis(asof)
    end = s["end"]
    ev = d["event"].iloc[0]
    reg_close = pd.Timestamp(d["settings"].get("registration_close", "2025-04-11")) + pd.Timedelta(hours=23, minutes=59, seconds=59)
    ev_end = ev["event_ends_at"]
    show = _sf("assumed_show_rate", 0.70)
    walk = _sf("assumed_walk_in_share", 0.06)
    regs = s["regs"]
    recent = regs[regs.registered_at > end - pd.Timedelta(days=lookback_days)]
    rate = len(recent) / lookback_days
    days_left_reg = max(0, (reg_close.normalize() - end.normalize()).days)
    proj_regs = k["registered_external_people"] + rate * days_left_reg
    active_ratio = _div(k["active_registrations"], k["registered_external_people"]) or 0.93
    daily = s["daily"]
    spend_rate = float(daily[daily.activity_date > end - pd.Timedelta(days=lookback_days)].marketing_spend_inr.sum()) / lookback_days
    days_left_spend = max(0, (ev_end.normalize() - end.normalize()).days)
    proj_spend = k["marketing_spend_inr"] + spend_rate * days_left_spend
    tgt = k["targets"] or {}
    event_over = end >= ev_end
    event_started = end >= ev["event_starts_at"]
    if event_over:
        proj_vis = k["verified_unique_external_visitors"]
        basis = "event finished: actual verified visitors"
    elif event_started:
        # day-1 actuals + remaining expected
        expected_total = proj_regs * active_ratio * show * (1 + walk)
        proj_vis = max(k["verified_unique_external_visitors"], expected_total)
        basis = "event in progress: max(actual so far, projected registrations x active share x assumed show rate x (1+walk-in share))"
    else:
        proj_vis = proj_regs * active_ratio * show * (1 + walk)
        basis = "projected registrations x active share x assumed show rate x (1 + assumed walk-in share)"
    goal_r = tgt.get("registration_goal"); goal_v = tgt.get("unique_external_visitors_goal")
    need_rate = _div((goal_r or 0) - k["registered_external_people"], days_left_reg) if days_left_reg else None
    cap = _sf("venue_capacity_per_day", 2500)
    return {
        "as_of": s["asof"],
        "assumptions": {"assumed_show_rate": show, "assumed_walk_in_share": walk, "registration_close": reg_close.date().isoformat(),
                        "lookback_days": lookback_days, "venue_capacity_per_day": cap,
                        "label": "Projections are model estimates built on the assumptions above, not sourced facts."},
        "registration_run_rate_per_day": _r(rate, 2),
        "days_left_for_registration": days_left_reg,
        "projected_final_registrations": int(round(proj_regs)),
        "registration_goal": goal_r,
        "required_registrations_per_day_to_hit_goal": _r(need_rate, 2) if need_rate is not None and need_rate > 0 else (0 if goal_r and k["registered_external_people"] >= goal_r else None),
        "projected_unique_visitors": int(round(proj_vis)),
        "visitor_goal": goal_v,
        "projected_visitor_gap_vs_goal": (int(round(proj_vis)) - goal_v) if goal_v else None,
        "visitor_projection_basis": basis,
        "spend_run_rate_per_day_inr": _r(spend_rate, 0),
        "projected_total_spend_inr": int(round(proj_spend)),
        "budget_inr": tgt.get("marketing_budget_inr"),
        "projected_budget_headroom_inr": (tgt.get("marketing_budget_inr") - int(round(proj_spend))) if tgt.get("marketing_budget_inr") else None,
        "capacity_check": {"two_day_gate_capacity": int(cap * 2), "projected_visitors": int(round(proj_vis)),
                           "within_capacity": bool(proj_vis <= cap * 2)},
    }


# --------------------------------------------------------------------------- diagnosis

@memo
def bottlenecks(asof: str | None = None) -> dict:
    df, port = _campaign_frame(asof)
    findings = []
    reg_close = pd.Timestamp(_load()["settings"].get("registration_close", "2025-04-11")) + pd.Timedelta(hours=23, minutes=59, seconds=59)
    registration_open = parse_asof(asof) <= reg_close
    p_click_sess = _div(df.landing_page_sessions.sum(), df.clicks.sum())
    p_sess_start = _div(df.anonymous_registration_starts.sum(), df.landing_page_sessions.sum())
    p_lead_reg = port["lead_to_registration"]
    p_cancel = port["cancel_rate"]
    p_show = port["show_up_rate"]
    p_ctr = _div(df.clicks.sum(), df.impressions.sum())
    for r in df.to_dict("records"):
        stages = {
            "click-through (clicks/impressions)": (_div(r["clicks"], r["impressions"]), p_ctr, True),
            "landing (sessions/clicks)": (_div(r["landing_page_sessions"], r["clicks"]), p_click_sess, True),
            "form engagement (starts/sessions)": (_div(r["anonymous_registration_starts"], r["landing_page_sessions"]), p_sess_start, True),
            "lead→registration": (r["lead_to_registration"], p_lead_reg, True),
            "registration retention (1 - cancel rate)": ((1 - r["cancel_rate"]) if r["cancel_rate"] is not None else None, (1 - p_cancel) if p_cancel is not None else None, True),
        }
        if p_show:
            stages["show-up (attended/registered)"] = (r["show_up_rate"], p_show, True)
        gaps = []
        for name, (val, ref, _) in stages.items():
            if val is None or not ref:
                continue
            gaps.append((val / ref - 1, name, val, ref))
        gaps.sort()
        worst = gaps[0] if gaps else None
        if worst and worst[0] < -0.10:
            findings.append({
                "campaign_id": r["campaign_id"], "campaign_name": r["campaign_name"],
                "weakest_stage": worst[1], "value": _r(worst[2]), "portfolio": _r(worst[3]),
                "gap_vs_portfolio": _r(worst[0]),
                "evidence": f"{r['campaign_name']}: {worst[1]} {worst[2]:.1%} vs portfolio {worst[3]:.1%} ({worst[0]:+.0%})",
            })
        if registration_open and r["regs_prev_7d"] >= 10 and r["regs_wow_change"] is not None and r["regs_wow_change"] <= -0.30:
            findings.append({
                "campaign_id": r["campaign_id"], "campaign_name": r["campaign_name"], "weakest_stage": "momentum",
                "value": r["regs_last_7d"], "portfolio": r["regs_prev_7d"], "gap_vs_portfolio": r["regs_wow_change"],
                "evidence": f"{r['campaign_name']}: registrations last 7d {r['regs_last_7d']} vs prior 7d {r['regs_prev_7d']} ({r['regs_wow_change']:+.0%}); spend last 7d ₹{r['spend_last_7d_inr']:,}",
            })
    findings.sort(key=lambda f: f["gap_vs_portfolio"] if f["gap_vs_portfolio"] is not None else 0)
    k = kpis(asof)
    overall = []
    if k["verified_unique_external_visitors"]:
        overall.append(f"Registration→attendance leak: {k['registered_external_people'] - k['registered_visitors']:,} registered people did not attend "
                       f"(show-up {k['show_up_rate_of_registrations']:.1%}).")
    pv = k.get("progress_vs_target") or {}
    if pv:
        overall.append(f"Registrations at {pv['registrations_pct']:.0%} of goal, identified people at {pv['identified_people_pct']:.0%}, "
                       f"visitors at {pv['visitors_pct']:.0%}, budget used {pv['budget_used_pct']:.0%}.")
    return {"as_of": parse_asof(asof).date().isoformat(), "portfolio_reference": {
        "ctr": _r(p_ctr), "sessions_per_click": _r(p_click_sess), "starts_per_session": _r(p_sess_start),
        "lead_to_registration": p_lead_reg, "cancel_rate": p_cancel, "show_up_rate": p_show}, "overall": overall, "findings": findings}


def allocate_budget(amount_inr: float, asof: str | None = None, exclude_verdicts=("stop / cut",), saturation: float = 0.5, step: int = 1000) -> dict:
    """Greedy marginal allocation of an incremental budget.

    ASSUMPTION: marginal cost per attendee rises with scale:
        marginal CPEA = current CPEA x (1 + saturation x added_spend / current_spend)
    """
    res = campaigns(asof)
    port = res["portfolio"]
    cands = []
    for c in res["campaigns"]:
        if c["recommendation"]["verdict"] in exclude_verdicts or c["status"] in ("stopped", "paused"):
            continue
        if not c["cost_per_expected_attendee_inr"] or c["spend_inr"] <= 0:
            continue
        cands.append({"campaign_id": c["campaign_id"], "campaign_name": c["campaign_name"], "base_cpea": c["cost_per_expected_attendee_inr"],
                      "base_spend": c["spend_inr"], "added": 0.0, "attendees": 0.0})
    remaining = float(amount_inr)
    if not cands:
        return {"error": "No eligible campaigns with spend and expected attendees."}
    while remaining >= step:
        best = min(cands, key=lambda x: x["base_cpea"] * (1 + saturation * (x["added"] + step / 2) / x["base_spend"]))
        mc = best["base_cpea"] * (1 + saturation * (best["added"] + step / 2) / best["base_spend"])
        best["added"] += step; best["attendees"] += step / mc; remaining -= step
    alloc = [{"campaign_id": c["campaign_id"], "campaign_name": c["campaign_name"], "allocated_inr": int(c["added"]),
              "expected_incremental_attendees": round(c["attendees"], 1), "current_cost_per_expected_attendee_inr": c["base_cpea"]}
             for c in sorted(cands, key=lambda x: -x["added"])]
    return {"as_of": res["as_of"], "amount_inr": int(amount_inr), "allocation": alloc,
            "total_expected_incremental_attendees": round(sum(a["expected_incremental_attendees"] for a in alloc), 1),
            "assumption": f"Diminishing returns: marginal cost rises by {saturation:.0%} for every 100% increase on current spend. Campaigns with verdict {list(exclude_verdicts)} or status stopped/paused excluded. Estimate, not a sourced fact."}


@memo
def data_quality() -> dict:
    d = _load()
    raw = {n: db.read_table(n) for n in ("daily_marketing", "registration_history", "checkins")}
    return {
        "duplicate_import_rows_removed": {
            "daily_marketing": int(raw["daily_marketing"].activity_id.duplicated().sum()),
            "registration_history": int(raw["registration_history"].history_id.duplicated().sum()),
            "checkins": int(raw["checkins"].event_id.duplicated().sum()),
        },
        "people_by_type": d["people"].person_type.value_counts().to_dict(),
        "negative_spend_rows_vendor_credits": int((d["daily_marketing"].marketing_spend_inr < 0).sum()),
        "unattributed_walk_in_people": int(d["people"][(d["people"].person_type == "external") & (d["people"].first_touch_source == "walk_in")].shape[0]),
        "notes": [
            "Reach / impressions / clicks are anonymous events; summing reach does not give unique people.",
            "Campaign attribution is the recorded acquisition source, not proof of incremental (causal) impact.",
            "No ticket revenue, demographics, college names, or survey data exist in the source dataset.",
        ],
    }
