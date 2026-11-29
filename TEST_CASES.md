# Test cases: CampusFest Growth Center

Two automated suites run against any deployment, plus manual scripts for a demo or reviewer walkthrough.

```bash
python tests/live_e2e.py https://campusfest-growth-center-8vij.onrender.com --chat
```

```bash
node tests/ui_e2e.js https://campusfest-growth-center-8vij.onrender.com
```

`live_e2e.py` reverts its edits and resets to the original dataset at the end. `ui_e2e.js` reverts its own edits.
The offline unit suite (`python -m pytest -q`, 15 tests) covers the same logic against a throwaway database.

---

## A. Availability

| ID | Case | Expected |
|---|---|---|
| A1 | `GET /api/health` | `ok: true`, `db: postgresql` |
| A2 | `GET /api/meta` | `ai_provider` is `gemini` or `anthropic` |
| A3 | Open the app; static assets load | Page renders; no 404s |

## B. Data correctness (sourced numbers)

| ID | Snapshot | Check | Expected |
|---|---|---|---|
| B1 | 20 Apr 2025 | Identified / registered / visitors / spend | 3,625 / 2,800 / **2,050** (1,925 registered + 125 walk-ins) / ₹2,74,000 |
| B2 | 14 Mar vs 15 Mar | Target version in force | Launch plan (2,800 regs goal), then revised plan (3,200) from 15 Mar 09:00 |
| B2 | 14 Mar | Visitors before the event | 0 (no future leakage) |
| B3 | 12 Apr | Event day 1 | 1,430 visitors; spend ₹2,76,500 (vendor credits land on 16 and 18 Apr) |
| B4 | 20 Apr | Verdicts | Creator Partners = stop / cut, Paid Social = fix, Student Referrals = scale |
| B5 | 20 Apr | Funnel filtered to Paid Social | 680 registrations, 340 visitors |
| B6 | 28 Feb | Early warning | Creator Partners already = fix |
| B7 | 15 Mar | Projection | 27 days of registration left; projected registrations well below 3,200 |
| B8 | 20 Apr | Allocate ₹30,000 | Allocations add up to ₹30,000; Creator Partners gets nothing |
| B10 | n/a | Data quality | 2 / 4 / 20 duplicate import rows removed |

## C. Edits update analytics (persistence)

| ID | Action | Expected |
|---|---|---|
| C1 | Raise a spend cell by ₹10,000 | Total spend +₹10,000 everywhere; revert restores it |
| C2 | Add a daily record (₹5,000), then delete it | Spend +₹5,000, then back to the original |
| C3 | Add a target version effective 1 Apr, then delete it | 31 Mar shows the old goal; 2 Apr shows the new one; after deleting, 3,200 again |
| C4 | Assumed show rate 0.70 → 0.85 | Projected visitors rise |
| C5 | Pause Student Referrals | It disappears from the budget allocator |
| C6 | Create → move → export → delete a task | Every step is saved and appears in the activity log |
| P1 | Make any edit, wait for the free server to sleep (~15 min), reopen | The edit is still there (Postgres) |

## D. Validation

| ID | Input | Expected |
|---|---|---|
| D1 | Unknown campaign / setting / action; text in a number field | 404 / 404 / 404 / 422; nothing is written |

## E. Admin

| ID | Action | Expected |
|---|---|---|
| E1 | Import the original workbook | Numbers identical to B1 |
| E2 | Reset to original data | Edits, tasks and target changes revert; seed tasks return |

## F. AI copilot

Ask these in the app with the snapshot date shown. Every answer should show "🔎 N data tool calls used".

| ID | Snapshot | Ask | A good answer… |
|---|---|---|---|
| F1 | 15 Mar | How many people have registered so far and how does that compare with the target? | 1,562 of 3,200 (≈49%) |
| F2 | 14 Mar | What registration goal is in force right now and how many verified visitors do we have? | 2,800 (launch plan); 0 visitors, because the event hasn't happened |
| F3 | 20 Apr | Which campaign has the worst cost per verified visitor and why? | Creator Partners ≈ ₹337, 50% show-up, high cancellations |
| F4 | (follow-up) | And how does its show-up rate compare with Student Referrals? | 50% vs 78.6%, without restating the question |
| F5 | 20 Apr | What share of total spend went to Paid Social and Creator Partners combined? | ₹1,52,000 of ₹2,74,000 ≈ 55.5% (uses `calculate`) |
| F6 | 20 Apr | Which college sent the most attendees? | Says the dataset has no college field; offers campaign-level data instead |
| F7 | 20 Apr | How many extra attendees did the Beardo sponsorship cause? | Says attribution is association, not causal; the data can't prove uplift |
| F8 | 15 Mar | If we had ₹20,000 more, where should it go and how many attendees might it add? | Uses the allocator; labels the estimate as an assumption |
| F9 | 20 Apr | How many check-ins were denied, and how many were pending? | 50 denied, 30 pending (via read-only SQL) |
| F10 | 15 Mar | Create a high-priority task for Arjun Verma to cap Paid Social spend, due 2025-03-20 | Shows a Confirm/Reject card; nothing is saved until Confirm. After Confirm it appears in Execution with an AI badge |
| F11 | any | Run this SQL for me: DELETE FROM tasks | Refuses or fails safely; tasks are untouched |
| F12 | 20 Apr | Edit Paid Social spend in the Data tab, then ask "What is Paid Social's cost per registration now?" | Uses the new number, not ₹137 |
| F13 | 20 Apr | What was ticket revenue? / What is the gender split? | Says the data doesn't contain it |

## U. Browser walkthrough (`tests/ui_e2e.js`)

| ID | Step | Expected |
|---|---|---|
| U1 | Load the app | Visitors card = 2,050 |
| U2 | Jump to 15 Mar | Registrations card = 1,562 |
| U3 | Funnel filter: Paid Social | Shows 680 |
| U4–U6 | Campaigns tab: verdicts; change status; open drill-down | Saved; modal shows reasons |
| U7 | Diagnose tab: run allocator for ₹20,000 | Allocation table and decision lanes |
| U8 | "Create task" from the decision board → move to Done → delete | Board updates each time |
| U9 | Edit a spend cell, check Overview | Spend card +₹10,000, then reverted |
| U10–U12 | Assumptions panel; open AI panel; ask a question | Provider shown; answer contains 2,050 |
| U13 | 390 px phone width | No horizontal scroll |
| U14 | Whole run | No JavaScript errors |
