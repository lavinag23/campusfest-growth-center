# CampusFest Growth Center: RISA Labs Growth APM assignment

**Challenge chosen: A, Attendee Growth.** The goal is to maximise the number of people who actually attend.
**City: Bengaluru.** **Plan: CampusFest 2027.** Base case is 2,600 verified attendees and the stretch is 3,150 (the venue's limit). 2025 delivered 2,050.

| Deliverable | Where |
|---|---|
| 3-slide strategy (PDF) | `CampusFest_Growth_Strategy.pdf`. Source is `strategy/slides.html`; rebuild with `node strategy/build_slides.js "Your Name"` |
| Working product: dashboard, campaign and task manager, embedded AI copilot | `app/` (FastAPI backend) and `static/` (UI). Run locally or deploy (see §8) |
| Quantitative model behind slide 1 | `strategy/model.py` (run `python strategy/model.py`) |
| Tests | `tests/test_app.py` (15 tests, `python -m pytest -q`) |
| Original dataset (kept unchanged for chatbot testing) | `data/source/Attendee Dataset.xlsx` plus one CSV per sheet |

---

## 1. Why Challenge A

The attendee dataset contains the whole path from spend to people walking through the gate: daily spend, anonymous platform events, identified people, registrations with status history, and verified check-ins. That lets the product measure what the challenge asks for, which is *actual attendance per rupee*. The sponsor dataset has no cash-received records ("reported amount is not proof of bank receipt"), so "cash collected" could only ever be estimated.

## 2. Research and data sources

| Fact | Value | Source | Type |
|---|---|---|---|
| Colleges in Bengaluru Urban district | 1,106 (the most of any Indian district) | AISHE 2021-22, reported by [Deccan Herald](https://deccanherald.com/india/bangalore-urban-district-tops-list-with-highest-number-of-colleges-1186213.html) | Public source |
| Average enrolment per college, Karnataka | 433 | AISHE 2023-24, reported by [Deccan Herald](https://www.deccanherald.com/education/karnataka-continues-to-record-highest-college-density-in-india-past-5-years-aishe-report-4067791) | Public source |
| Students in Bengaluru Urban colleges | ≈ 4.8 lakh (1,106 × 433) | Derived | Estimate |
| Median no-show rate at free events | ≈ 28% | [Pheedloop Event Data Lab #05](https://pheedloop.com/blog/event-data-lab-report-5) | Public benchmark |
| Instagram CPC / CPM in India | ₹6–35 CPC, ₹50–350 CPM | [upGrowth 2026 pricing](https://upgrowth.in/instagram-ads-pricing-india-2026/) and similar vendor guides | Public benchmark (vendor blogs, low confidence) |
| Every 2025 funnel number | see §4 | RISA attendee dataset, computed by `app/analytics.py` | Sourced (dataset) |

Anything not in this table or the dataset is an **assumption**. Assumptions are tagged `A` on the slides, labelled in the app, and editable on the *Data & Assumptions* tab.

## 3. Metric definitions (from the dataset's read-me)

`app/analytics.py` applies these rules. Tests check every headline number against them.

* **Snapshot:** a selected date D means 23:59:59 IST on D. Every table is filtered to `≤ D`, so later outcomes never leak into earlier snapshots.
* **De-duplication:** repeated `activity_id`, `history_id` and `event_id` rows are import copies and count once (2, 4 and 20 rows respectively).
* **Identified people:** distinct *external* people with `first_seen_at ≤ D`.
* **Registered people:** distinct external people with a registration at D. The 40 internal registrations are excluded.
* **Registration status:** the latest `registration_history` version with `effective_at ≤ D`.
* **Verified unique visitor:** a distinct *external* person with at least one check-in where `result = admitted` and `verification = verified`. Internal, staff and test people, denied scans and pending/unverified scans are all excluded. Repeat admissions count once (1,200 repeats).
* **Spend:** the sum of net ledger `marketing_spend_inr` with `activity_date ≤ D`. Credits are negative. Spend on 12 Apr is ₹2,76,500 and falls to ₹2,74,000 after vendor credits on 16 and 18 Apr.
* **Targets and budget:** the version with `effective_at ≤ D`. The launch plan applies until 15 Mar 09:00, then the revised plan.
* **Attribution:** a registration belongs to its recorded acquisition campaign, and a visitor to the campaign on the admission record. Walk-ins are unattributed. This is association, not proof of incremental impact.
* **Anonymous counts** (impressions, clicks, reach, sessions, form starts) are events, not people. They are shown in grey on the funnel and never mixed into person-level conversion rates.

## 4. 2025 baseline (sourced, final snapshot 20 Apr 2025)

| Campaign | Spend | Leads | Regs | Lead→Reg | Visitors | Show-up | ₹/Reg | ₹/Visitor |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| College Partnerships | 31,000 | 500 | 450 | 90.0% | 385 | 85.6% | 69 | 81 |
| Student Referrals | 19,000 | 410 | 350 | 85.4% | 275 | 78.6% | 54 | 69 |
| Organic Search | 14,000 | 290 | 250 | 86.2% | 195 | 78.0% | 56 | 72 |
| Community Groups | 16,000 | 250 | 200 | 80.0% | 165 | 82.5% | 80 | 97 |
| Campus Ambassadors | 42,000 | 600 | 520 | 86.7% | 390 | 75.0% | 81 | 108 |
| Paid Social | 93,000 | 960 | 680 | 70.8% | 340 | 50.0% | 137 | 274 |
| Creator Partners | 59,000 | 490 | 350 | 71.4% | 175 | 50.0% | 169 | 337 |
| **Total** | **2,74,000** | **3,500** | **2,800** | **80.0%** | **1,925 + 125 walk-ins = 2,050** | **68.75%** | **98** | **134** |

Goals in force at the end were 3,600 identified people, 3,200 registrations, 2,200 visitors and a ₹3,00,000 budget. Actuals reached 101%, 88%, 93% and 91% of those.

The most important finding: **confirmed registrants attended at 77%, while "interested", "waitlisted" and "cancelled" registrants attended at 0%.** Confirmation is the step that predicts attendance.

## 5. Growth model and calculations (slide 1)

`strategy/model.py` builds a funnel for each channel: **spend → leads (spend ÷ CPL) → registrations (× lead→reg) → attendees (× show-up) → + walk-ins (6.5% of registered visitors)**.

* **CPL, lead→reg and show-up** start from each channel's 2025 actuals (table above).
* **Diminishing returns** (assumption): marginal cost rises 50% for every doubling of spend, so the average cost multiplier is `1 + 0.25 × (new/old − 1)` when a channel is scaled up. No efficiency gain is claimed when a channel is cut.
* **Show-up programme** (assumption): it recovers a share *k* of 2025's no-shows, `show = 1 − (1 − show₂₀₂₅)(1 − k)`. k = 20% in the base case and 35% in the stretch. Paid and creator channels get an extra +15% (base) or +30% (stretch) because they switch to retargeting and pay-per-registration. Show-up is capped at 92%.
* **Lead→reg uplift** (assumption): +2 points (base) or +4 points (stretch) from group and squad registration flows.
* **Viral referrals** (assumption, stretch only): k = 0.12 extra friend registrations per registrant at no extra spend.
* **Capacity** (assumption): 2,500 gate admissions per day. In 2025 each verified visitor generated 1.585 admissions (3,250 ÷ 2,050, sourced), so the unique-visitor ceiling is 5,000 ÷ 1.585 ≈ **3,150**.

Results with the same ₹3,00,000 budget:

| Scenario | Leads | Regs | Registered attendees | Viral | Walk-ins | **Unique visitors** | ₹/visitor |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 actual | 3,500 | 2,800 | 1,925 | n/a | 125 | **2,050** | 134 |
| 2025 playbook re-run at ₹3L (counterfactual) | n/a | n/a | n/a | n/a | n/a | 1,983 | n/a |
| **Base** | 3,485 | 2,997 | 2,452 | 0 | 159 | **2,611** | 115 |
| **Stretch** | 3,485 | ~3,490 | 2,652 | 315 | 193 | **3,160 → capped at ~3,150** | 95 |

Stretch attribution, adding one bet at a time from the counterfactual of 1,983: college clubs and ambassadors **+170** (≈ +130 clubs, +40 ambassadors), squad referrals **+544**, show-up engine **+307**, paid retargeting and creator pay-per-registration **+156**. Total **+1,177**.

The counterfactual comes in slightly below 2025's actual because ₹35K of the ₹3L is reserved for the show-up programme, leaving less for channels, and diminishing returns apply.

## 6. Prioritisation framework (slide 2)

Each bet gets **I·C·E = Impact × Confidence × Ease**, each scored 1–5.

* **Impact:** incremental attendees from the stacked model.
* **Confidence:** how directly 2025 data supports the bet. Direct dataset evidence scores high; vendor benchmarks score low.
* **Ease:** cost, effort and dependencies.

| Rank | Bet | Δ attendees | Budget | I·C·E | Call |
|---|---|---:|---:|---:|---|
| 1 | Show-Up Engine | +307 | ₹35K | 100 | Double down |
| 2 | Squad Referrals (paid on verified check-in) | +544 | ₹50K | 60 | Double down |
| 3 | College Club Group Passes | +130 | ₹70K | 36 | Double down |
| 4 | Paid → retargeting; creators paid per registration | +156 | ₹60K | 24 | Keep small, with a kill-switch |
| 5 | Ambassador 2.0 (paid per verified attendee) | +40 | ₹50K | 18 | Deprioritise |

Rejected: a celebrity or headline creator reveal, cash or lucky-draw incentives for signing up, and outdoor ads. Slide 2 gives the reasons.

## 7. The product: Growth Center

A single web app with five tabs and an AI side panel. Every view recomputes from the database at the chosen **snapshot date** (header date picker, with jump-to presets).

1. **Overview (measure):** KPI cards against the target in force, with % of goal and budget used. A full funnel from anonymous events to verified visitors, filterable by campaign. Cumulative registrations against linear target pace. Spend against the approved budget, which steps up when the target is revised. A projected outcome block (run-rate, required daily rate, projected visitors against the goal, spend headroom, capacity check), with its assumptions labelled.
2. **Campaigns (diagnose):** per-campaign spend, leads, registrations, lead→reg, cancel and opt-out rates, visitors, show-up, cost per registration, cost per expected attendee and 7-day momentum. The status and planned budget are editable inline, and a drill-down modal shows the campaign funnel plus owner and decision-note editing. Charts show cost per expected attendee (coloured by verdict) and weekly registrations by campaign.
3. **Diagnose & Decide (support decisions):** bottlenecks show each campaign's weakest stage against the portfolio, and momentum drops while registration is open. A budget allocator puts the next ₹X into campaigns greedily by marginal cost per expected attendee, with diminishing returns. The **Scale / Keep / Fix / Stop** board shows the reason for each verdict and a one-click "create task".
4. **Execution (manage):** a Kanban of tasks (to do, in progress, blocked, done) with owner, due date, priority, campaign and source (manual, seed or AI). Tasks can be edited, filtered and exported to CSV. An activity log records every change.
5. **Data & Assumptions:** target versions (add a new one and it applies from its effective date), editable planning assumptions, the decision rules, and an **editable daily marketing table** (edit any cell, or add or delete a day). Every chart and KPI updates. Also a data-quality and exclusions panel, **Import workbook** (replace the data with an .xlsx in the original RISA format) and **Reset to original data**.

**Decision rule.** CPEA (cost per expected attendee) = spend ÷ verified visitors once the event has started, or spend ÷ (active registrations × assumed show rate) before it.

* **Scale:** ≤ 0.8× portfolio, lead→reg ≥ 95% of portfolio, and no quality flag.
* **Fix:** ≥ 1.3× portfolio, or any quality flag.
* **Stop / cut:** ≥ 2.0× portfolio **and** a quality flag.
* **Quality flag:** cancel or opt-out rate ≥ 1.5× portfolio, or show-up < 0.8× portfolio.
* **Insufficient data:** fewer than 30 registrations.

**Back-test:** on 2025 data the rule flags Creator Partners by 28 Feb and Paid Social by 15 Mar.

### Embedded AI Growth Analyst & Copilot

* **Grounded:** it has no canned answers. The model (Claude via the Anthropic SDK, or Gemini as a free fallback) answers only by calling tools on the live database:
  * `get_kpis`, `get_campaign_performance`, `get_funnel`, `get_trend`, `get_projection`, `get_bottlenecks`, `simulate_budget_allocation`, `list_tasks`
  * `run_sql`: **read-only**, a single SELECT, enforced by keyword checks plus a read-only connection or transaction
  * `calculate`: exact arithmetic evaluated with Python's AST, so numbers aren't computed "in the model's head"
* **Transparent:** every answer has an expandable list of the tool calls it made, with their inputs and outputs.
* **Snapshot-aware:** the dashboard's date is passed in, so "now" means that date and there is no leakage.
* **Honest about uncertainty:** the system prompt makes it separate evidence from assumptions, state the interpretation it used, and say when the data cannot answer (demographics, colleges, ticket revenue, satisfaction, causal uplift). It then offers the closest answer the data can support.
* **Connected to execution:** `propose_task`, `propose_task_update` and `propose_campaign_change` only create a *proposal*. The UI shows a card with **Confirm / Reject**, and only Confirm writes to the database and the activity log.
* **Follow-ups:** the conversation history is sent with each turn, and the model re-queries current data.

**Demo workflow to show reviewers** (set the snapshot to *15 Mar 2025*):

1. "How are we tracking against target and what is the biggest gap?" It calls KPIs and projection: 1,562 of 3,200 registrations, with a projected shortfall.
2. "Why? Which campaigns are dragging?" It calls campaign performance and bottlenecks: Creator and Paid Social cost 1.0–2.0× portfolio with opt-out and cancel flags.
3. "Where should ₹20K go instead?" It calls the allocator (an estimate, with its assumption labelled).
4. "OK, create a task for Arjun to cap Paid Social and move ₹20K to referrals by 20 Mar." A proposal card appears. **Confirm**, then check *Execution*: the task is there with an AI badge, and the log has an entry.
5. "Which college sent the most attendees?" It explains that the dataset has no college field and offers the campaign-level view instead.
6. Change a spend cell on *Data & Assumptions*, then ask "what's Paid Social's cost per registration now?". The answer reflects the edit.

## 8. Setup

### Run locally (about 2 minutes)

```bash
cd growth-center
```

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

Use `export GEMINI_API_KEY=...` instead for the free Gemini tier.

```bash
uvicorn app.main:app --reload
```

Then open http://localhost:8000. On first start it loads `data/source/*.csv` into a SQLite file at `data/growth.db`.

### Deploy for a public link (Render + free Postgres)

1. Push this folder to a GitHub repository.
2. Create a free Postgres database on [Neon](https://neon.tech) or [Supabase](https://supabase.com) and copy its connection string.
3. On [Render](https://render.com): **New + → Blueprint**, then pick the repo. `render.yaml` configures everything.
4. Set the environment variables:
   * `ANTHROPIC_API_KEY` (or `GEMINI_API_KEY`)
   * `DATABASE_URL` (the Postgres string; `postgres://` and `postgresql://` URLs are both accepted)
   * optionally `ADMIN_TOKEN`
5. Deploy. The first boot loads the dataset into Postgres. Later restarts keep all edits.

Without `DATABASE_URL`, the app falls back to SQLite. On Render's free tier that file is wiped on every restart or redeploy, which means data resets to the original. That is fine for a demo but not durable.

A `Dockerfile` is included for Railway, Fly.io or Hugging Face Spaces.

### Environment variables

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Enables the copilot with Claude (default model `claude-opus-5-5`, override with `CLAUDE_MODEL`; effort `medium`, override with `CLAUDE_EFFORT`). Server-side refusal fallback is enabled. |
| `GEMINI_API_KEY` | Alternative provider, used if no Anthropic key is set (`GEMINI_MODEL`, default `gemini-3.8-flash`). `AI_PROVIDER=gemini` forces it. |
| `DATABASE_URL` | Postgres for durable hosted storage. If unset, SQLite. |
| `ADMIN_TOKEN` | If set, Reset and Import need the header `X-Admin-Token`. The UI prompts for it once. |

### Tests

```bash
python -m pytest -q
```

The 15 tests cover:

* reconciliation against sourced totals
* no point-in-time leakage
* event day 1 against the final snapshot
* campaign verdicts
* edits flowing into KPIs and reset
* target versioning
* assumptions changing projections
* task and campaign management
* the read-only SQL guard
* the calculator
* the proposal → confirm workflow
* the full chat tool loop, with a scripted fake model
* behaviour when no key is configured
* workbook import

The Postgres path was also exercised end to end against a local PostgreSQL 16.

## 9. Tools used

* **Backend:** Python 3.12, FastAPI, pandas, SQLAlchemy (SQLite / PostgreSQL via psycopg).
* **AI:** Anthropic Python SDK (Claude Messages API, a manual tool-use loop), with Google Gemini REST as an optional fallback.
* **Frontend:** vanilla HTML/CSS/JS. Chart.js 4.4.1, marked 12 and DOMPurify 3.1 are vendored in `static/vendor` (MIT / Apache licences), so there are no CDN dependencies.
* **Slides:** HTML rendered to PDF with Playwright and Chromium.
* **Built with:** Claude Code (an AI coding agent) wrote the code, model and deck. Every number was verified against the dataset by the analytics engine and the tests. No templates were reused.

## 10. Known limitations

* **AI keys:** the copilot needs an API key. Without one it says so, and every other feature still works.
* **Attribution is observational.** Campaign-level "cost per attendee" is association, not causal uplift; the copilot is told to say this. The 2027 plan uses holdouts (slide 2) to measure real lift.
* **Pre-event verdicts** depend on the assumed show-up rate, which is editable. After the event starts they use actual verified visitors.
* **Model assumptions** (diminishing returns, show-up recovery, the viral k, venue capacity) are estimates, labelled as such, and editable in `strategy/model.py` and on the app's Assumptions panel.
* **Person-level records** (people, registrations, check-ins) are read-only in the UI. They can be replaced by importing a workbook. Daily marketing, campaigns, targets, assumptions and tasks are fully editable.
* **No authentication:** anyone with the link can edit, which suits a demo. `ADMIN_TOKEN` protects only the destructive Reset and Import.
* **Timestamps** are treated as IST wall-clock times, as the dataset specifies. The "date" in the app is the snapshot date, not today's date.

## 11. Troubleshooting (hosted)

| Symptom | Check / fix |
|---|---|
| Chatbot says Gemini is overloaded or the quota is used up | Open `/api/ai-status`. It shows the model currently answering, every model your key can use, and recent errors. The app retries once and then falls back across models automatically, so wait a minute and ask again. |
| First page load takes 30–50 s | Render's free plan sleeps after ~15 minutes idle. Open the link a minute before a demo. A free uptime pinger hitting `/api/health` every 10 minutes keeps it awake. |
| Edits disappear after a restart | `/api/health` must show `"db":"postgresql"`. If it shows `sqlite`, `DATABASE_URL` isn't set. |
| A test or demo left extra data behind | Use **Reset to original data** on the Data & Assumptions tab. A target version can also be deleted with its ✕ button. |

To test a deployment end to end:

```bash
python tests/live_e2e.py https://<app>.onrender.com --chat
```

```bash
node tests/ui_e2e.js https://<app>.onrender.com
```

See `TEST_CASES.md` for every case and its expected result.
