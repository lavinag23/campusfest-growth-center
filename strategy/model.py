"""Growth model behind Slide 1 (CampusFest 2026, Bengaluru). Run: python strategy/model.py
Sourced inputs = 2025 per-channel actuals computed by the app from the RISA dataset.
Everything else is an ASSUMPTION and labelled."""
import json

# 2025 actuals (sourced from dataset via app/analytics.py): spend, identified leads, registrations, attended registrants
B = {
 "College Partnerships": (31000, 500, 450, 385),
 "Student Referrals":    (19000, 410, 350, 275),
 "Campus Ambassadors":   (42000, 600, 520, 390),
 "Organic Search":       (14000, 290, 250, 195),
 "Community Groups":     (16000, 250, 200, 165),
 "Paid Social":          (93000, 960, 680, 340),
 "Creator Partners":     (59000, 490, 350, 175),
}
WALKIN_2025 = 125 / 1925  # walk-ins per registered visitor (sourced)

# 2026 plan: budget ₹3,00,000 (same as 2025 revised approved budget). ASSUMPTIONS below.
PLAN = {  # new spend, lead->reg uplift (pts), show-up uplift (pts) base / stretch
 "College Partnerships": 70000,
 "Student Referrals":    50000,
 "Campus Ambassadors":   50000,
 "Organic Search":       15000,
 "Community Groups":     20000,
 "Paid Social":          40000,   # retargeting + lookalikes only
 "Creator Partners":     20000,   # pay-per-registration contracts only
}
SHOWUP_PROGRAM = 35000          # reminders, WhatsApp confirm, QR pass, group check-in perks
SAT = 0.5                         # diminishing returns: marginal cost +50% per +100% spend (assumption)
SCEN = {
  # show_up_uplift = share of 2025 no-shows recovered by the show-up programme (relative, not points)
  "base":    {"show_up_uplift": 0.20, "l2r_uplift": 0.02, "paid_quality_fix": 0.15, "referral_k": 0.00},
  "stretch": {"show_up_uplift": 0.35, "l2r_uplift": 0.04, "paid_quality_fix": 0.30, "referral_k": 0.12},
}
CAPACITY_PER_DAY = 2500           # assumption (venue gate)
ADMISSIONS_PER_VISITOR = 3250 / 2050   # sourced 2025: verified external admissions / unique visitors

def run(name):
    s = SCEN[name]; rows = []; tot = dict(spend=0, leads=0, regs=0, att=0)
    for ch, (s0, l0, r0, a0) in B.items():
        sp = PLAN[ch]; cpl0 = s0 / l0
        ratio = sp / s0
        mult = 1 + SAT / 2 * max(0, ratio - 1)       # avg cost multiplier when scaling up
        leads = sp / (cpl0 * mult)
        l2r = min(0.95, r0 / l0 + s["l2r_uplift"])
        k = s["show_up_uplift"] + (s["paid_quality_fix"] if ch in ("Paid Social", "Creator Partners") else 0)
        show = min(0.92, 1 - (1 - a0 / r0) * (1 - k))   # recover share k of no-shows
        regs = leads * l2r; att = regs * show
        rows.append(dict(channel=ch, spend=sp, cpl=round(cpl0 * mult), leads=round(leads), l2r=round(l2r, 3), regs=round(regs), show=round(show, 3), attendees=round(att), cost_per_attendee=round(sp / att)))
        for k, v in (("spend", sp), ("leads", leads), ("regs", regs), ("att", att)): tot[k] += v
    viral = tot["regs"] * s["referral_k"] * (sum(r["show"] for r in rows) / len(rows))   # unpaid friend-of-friend attendees
    walk = (tot["att"] + viral) * WALKIN_2025
    visitors = tot["att"] + viral + walk
    spend = tot["spend"] + SHOWUP_PROGRAM
    cap_unique = CAPACITY_PER_DAY * 2 / ADMISSIONS_PER_VISITOR
    return dict(scenario=name, rows=rows, total_spend=spend, leads=round(tot["leads"]), registrations=round(tot["regs"] + viral / 0.75),
                registered_attendees=round(tot["att"]), viral_attendees=round(viral), walk_ins=round(walk), unique_visitors=round(visitors),
                cost_per_visitor=round(spend / visitors), unique_capacity=round(cap_unique), within_capacity=visitors <= cap_unique)

if __name__ == "__main__":
    base0 = dict(spend=274000, visitors=2050, cpv=round(274000 / 2050))
    print("2025 actual:", base0)
    for n in SCEN:
        r = run(n); print(json.dumps({k: v for k, v in r.items() if k != "rows"}))
        for row in r["rows"]: print("   ", row)


def contributions():
    """Sequential attribution of the stretch plan to the five bets (each step adds one lever)."""
    import copy
    global PLAN, SCEN
    saved_plan, saved_scen = dict(PLAN), copy.deepcopy(SCEN)
    zero = {"show_up_uplift": 0, "l2r_uplift": 0, "paid_quality_fix": 0, "referral_k": 0}
    budget = 300000 - SHOWUP_PROGRAM
    scaled = {ch: B[ch][0] * budget / 274000 for ch in B}     # 2025 mix scaled to same budget
    steps = []
    def visitors(plan, scen):
        PLAN.clear(); PLAN.update(plan); SCEN["tmp"] = scen
        return run("tmp")["unique_visitors"]
    v0 = visitors(scaled, zero); steps.append(("Counterfactual: 2025 playbook, same ₹3L", v0))
    # Bet 2 + 4: reallocation to college clubs + ambassadors (and away from paid/creator volume)
    p = dict(scaled); 
    for ch in ("College Partnerships", "Campus Ambassadors", "Paid Social", "Creator Partners", "Organic Search", "Community Groups"):
        p[ch] = saved_plan[ch]
    v1 = visitors(p, {**zero, "l2r_uplift": 0.02}); steps.append(("College club group passes + ambassador 2.0 (reallocate)", v1))
    p2 = dict(saved_plan)
    v2 = visitors(p2, {**zero, "l2r_uplift": 0.02, "referral_k": 0.12}); steps.append(("Squad referrals paid on verified check-in", v2))
    v3 = visitors(p2, {**zero, "l2r_uplift": 0.02, "referral_k": 0.12, "show_up_uplift": 0.35}); steps.append(("Show-up engine (reminders, QR pass, slot booking)", v3))
    v4 = visitors(p2, {"l2r_uplift": 0.04, "referral_k": 0.12, "show_up_uplift": 0.35, "paid_quality_fix": 0.30}); steps.append(("Paid social → retargeting + pay-per-registration creators", v4))
    PLAN.clear(); PLAN.update(saved_plan); SCEN.clear(); SCEN.update(saved_scen)
    prev = None
    for n, v in steps:
        print(f"{n:60s} {v:5d}  {'+' + str(v - prev) if prev else ''}")
        prev = v

if __name__ == "__main__":
    contributions()
