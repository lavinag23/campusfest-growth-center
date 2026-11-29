"""Generate strategy/slides.html (3 slides, 1280x720 CSS px = 13.333x7.5in).
Numbers come from strategy/model.py and the 2025 dataset (see README §4-6).
Then render: node strategy/build_slides.js "Your Name"
"""
from pathlib import Path

INK, MUTED, RULE, SOFT = "#16181d", "#646a73", "#d7dbe0", "#f3f4f6"
NAVY, ORANGE, GREY = "#1f3a5f", "#d9480f", "#b8bec6"
GREEN, AMBER, RED = "#2b8a3e", "#e8a317", "#c92a2a"


def fmt(n):
    return f"{n:,}"


# ------------------------------------------------------------------ SVG helpers
def ladder():
    """Horizontal bars: 2025 vs base vs stretch with venue ceiling."""
    W, H, x0, maxv = 470, 150, 92, 3400
    rows = [("2025 actual", 2050, GREY, "₹134 / visitor"), ("2027 base", 2611, NAVY, "₹115 / visitor"), ("2027 stretch", 3150, ORANGE, "₹95 / visitor")]
    sc = (W - x0 - 70) / maxv
    out = [f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Inter">']
    for i, (lab, v, col, sub) in enumerate(rows):
        y = 14 + i * 40
        out.append(f'<text x="0" y="{y+13}" font-size="11.5" fill="{INK}" font-weight="600">{lab}</text>')
        out.append(f'<text x="0" y="{y+27}" font-size="9.5" fill="{MUTED}">{sub}</text>')
        out.append(f'<rect x="{x0}" y="{y}" width="{v*sc:.1f}" height="24" fill="{col}"/>')
        out.append(f'<text x="{x0+v*sc+6:.1f}" y="{y+17}" font-size="15" font-weight="800" fill="{INK}">{fmt(v)}</text>')
    cx = x0 + 3150 * sc
    out.append(f'<line x1="{cx:.1f}" y1="6" x2="{cx:.1f}" y2="{H-14}" stroke="{INK}" stroke-dasharray="3 3"/>')
    out.append(f'<text x="{cx-4:.1f}" y="{H-3}" font-size="9.5" fill="{INK}" text-anchor="end">venue ceiling ≈ 3,150 unique visitors</text>')
    out.append("</svg>")
    return "".join(out)


def funnel():
    """Stylised funnel with base / stretch / 2025 values per stage."""
    stages = [
        ("Reach", "≈2.9 lakh", "≈2.9 lakh", "1.03M impr.*", "people in 7 priority audiences"),
        ("Identified leads", "3,485", "3,485", "3,500", "1.2% of reach"),
        ("Registrations", "2,997", "≈3,490", "2,800", "86% of leads (2025: 80%)"),
        ("Attended", "2,452", "≈2,970", "1,925", "82% show-up (2025: 69%)"),
        ("Verified visitors", "2,611", "3,150", "2,050", "+ walk-ins at 6.5%"),
    ]
    W, H = 720, 168
    n = len(stages); cw = W / n
    out = [f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Inter">']
    top_h = [64, 52, 42, 34, 28]
    for i, (name, base, stretch, y25, note) in enumerate(stages):
        x = i * cw
        h1 = top_h[i]; h2 = top_h[i + 1] if i + 1 < n else top_h[i] - 4
        cy = 36
        pts = f"{x:.1f},{cy-h1/2:.1f} {x+cw-2:.1f},{cy-h2/2:.1f} {x+cw-2:.1f},{cy+h2/2:.1f} {x:.1f},{cy+h1/2:.1f}"
        shade = ["#1f3a5f", "#2b4a73", "#3a5d88", "#4c709b", ORANGE][i]
        out.append(f'<polygon points="{pts}" fill="{shade}"/>')
        out.append(f'<text x="{x+8:.1f}" y="{cy+4:.1f}" font-size="11" font-weight="700" fill="#fff">{name}</text>')
        out.append(f'<text x="{x+2:.1f}" y="92" font-size="19" font-weight="800" fill="{NAVY}">{base}</text>')
        out.append(f'<text x="{x+2:.1f}" y="111" font-size="11.5" font-weight="700" fill="{ORANGE}">{stretch} <tspan fill="{MUTED}" font-weight="400">stretch</tspan></text>')
        out.append(f'<text x="{x+2:.1f}" y="127" font-size="11" fill="{MUTED}">{y25} <tspan>in 2025</tspan></text>')
        out.append(f'<text x="{x+2:.1f}" y="146" font-size="9.5" fill="{INK}">{note}</text>')
    out.append(f'<text x="0" y="{H-4}" font-size="8.5" fill="{MUTED}">Base in navy, stretch in orange, 2025 actuals in grey. *2025 reach is anonymous impressions, not people.</text>')
    out.append("</svg>")
    return "".join(out)


def inline_bar(v, vmax, w=78, col=NAVY):
    return f'<span class="ib"><i style="width:{v/vmax*w:.0f}px;background:{col}"></i></span>'


def waterfall():
    steps = [("2025 plan\nat ₹3L", 1983, "base"), ("#3 Club\npasses", 130, "inc"), ("#5 Ambass-\nadors", 40, "inc"),
             ("#2 Squad\nreferrals", 544, "inc"), ("#1 Show-up\nengine", 307, "inc"), ("#4 Paid\nrescope", 156, "inc"), ("2027\nstretch", 3160, "tot")]
    W, H, top, bot = 350, 200, 18, 158
    lo, hi = 1700, 3300
    sc = (bot - top) / (hi - lo)
    bw = W / len(steps)
    y = lambda v: bot - (v - lo) * sc
    out = [f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Inter">']
    cy = y(3150)
    out.append(f'<line x1="0" y1="{cy:.1f}" x2="{W}" y2="{cy:.1f}" stroke="{INK}" stroke-dasharray="3 3"/>')
    run = 0
    for i, (lab, v, kind) in enumerate(steps):
        x = i * bw + 6; w = bw - 12
        if kind == "base":
            a, b, col = lo, v, GREY; run = v; txt = fmt(v)
        elif kind == "inc":
            a, b, col = run, run + v, NAVY; run += v; txt = f"+{v}"
        else:
            a, b, col = lo, v, ORANGE; txt = fmt(v)
        out.append(f'<rect x="{x:.1f}" y="{y(b):.1f}" width="{w:.1f}" height="{y(a)-y(b):.1f}" fill="{col}"/>')
        out.append(f'<text x="{x+w/2:.1f}" y="{y(b)-4:.1f}" font-size="11" font-weight="800" fill="{INK}" text-anchor="middle" stroke="#fff" stroke-width="3" paint-order="stroke">{txt}</text>')
        for j, line in enumerate(lab.split("\n")):
            out.append(f'<text x="{x+w/2:.1f}" y="{bot+14+j*11}" font-size="9.3" fill="{MUTED}" text-anchor="middle">{line}</text>')
    out.append(f'<text x="2" y="{cy-4:.1f}" font-size="9" fill="{INK}" stroke="#fff" stroke-width="3" paint-order="stroke">venue ceiling 3,150</text>')
    out.append(f'<line x1="0" y1="{bot}" x2="{W}" y2="{bot}" stroke="{RULE}"/>')
    out.append("</svg>")
    return "".join(out)


def budget_shift():
    rows = [("Paid social + creators", 152, 60), ("College club passes", 31, 70), ("Show-up engine", 0, 35), ("Squad referrals", 19, 50),
            ("Ambassadors", 42, 50), ("Communities", 16, 20), ("Organic / SEO", 14, 15)]
    W, x0, mid, sc = 340, 108, 262, 0.5
    H = len(rows) * 19 + 8
    out = [f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Inter">']
    out.append(f'<line x1="{mid}" y1="0" x2="{mid}" y2="{H}" stroke="{RULE}"/>')
    for i, (lab, a, b) in enumerate(rows):
        yy = 4 + i * 19; d = b - a
        out.append(f'<text x="0" y="{yy+11}" font-size="10" fill="{INK}">{lab}</text>')
        out.append(f'<text x="{x0}" y="{yy+11}" font-size="9.5" fill="{MUTED}">₹{a}K → ₹{b}K</text>')
        if d >= 0:
            out.append(f'<rect x="{mid}" y="{yy+2}" width="{d*sc:.1f}" height="12" fill="{NAVY}"/>')
            out.append(f'<text x="{mid+d*sc+4:.1f}" y="{yy+12}" font-size="10" font-weight="700" fill="{NAVY}">+{d}K</text>')
        else:
            out.append(f'<rect x="{mid+d*sc:.1f}" y="{yy+2}" width="{-d*sc:.1f}" height="12" fill="{ORANGE}"/>')
            out.append(f'<text x="{mid+d*sc-4:.1f}" y="{yy+12}" font-size="10" font-weight="700" fill="{ORANGE}" text-anchor="end">{d}K</text>')
    out.append("</svg>")
    return "".join(out)


def gantt(build, live, marks=()):
    """12-week strip T-12 .. T. build/live = (start_weeks_before, end_weeks_before)."""
    W, n = 112, 12
    cw = W / n
    out = [f'<svg width="{W}" height="22" viewBox="0 0 {W} 22">']
    for k in range(n):
        out.append(f'<rect x="{k*cw:.1f}" y="4" width="{cw-1:.1f}" height="9" fill="{SOFT}"/>')
    def seg(a, b, col):
        x1 = (12 - a) * cw; x2 = (12 - b) * cw
        out.append(f'<rect x="{x1:.1f}" y="4" width="{x2-x1-1:.1f}" height="9" fill="{col}"/>')
    if build: seg(*build, GREY)
    if live: seg(*live, NAVY)
    for m in marks:
        x = (12 - m) * cw
        out.append(f'<rect x="{x-1:.1f}" y="1" width="2" height="15" fill="{ORANGE}"/>')
    out.append(f'<text x="0" y="21.5" font-size="7.5" fill="{MUTED}" font-family="Inter">T-12w</text><text x="{W}" y="21.5" font-size="7.5" fill="{MUTED}" text-anchor="end" font-family="Inter">event</text>')
    out.append("</svg>")
    return "".join(out)


def gauge(lo, hi, zones, ticks, unit_fmt, reverse=False):
    """zones = [(from, to, color, label)] in metric units."""
    W, x0 = 262, 14
    sc = (W - 2 * x0) / (hi - lo)
    out = [f'<svg width="{W}" height="40" viewBox="0 0 {W} 40" font-family="Inter">']
    for a, b, col, lab in zones:
        x1 = x0 + (a - lo) * sc; x2 = x0 + (b - lo) * sc
        out.append(f'<rect x="{x1:.1f}" y="4" width="{x2-x1:.1f}" height="13" fill="{col}"/>')
        out.append(f'<text x="{(x1+x2)/2:.1f}" y="14" font-size="9" font-weight="800" fill="#fff" text-anchor="middle">{lab}</text>')
    for t in ticks:
        x = x0 + (t - lo) * sc
        out.append(f'<line x1="{x:.1f}" y1="17" x2="{x:.1f}" y2="22" stroke="{INK}"/>')
        out.append(f'<text x="{x:.1f}" y="32" font-size="9.5" font-weight="600" fill="{INK}" text-anchor="middle">{unit_fmt(t)}</text>')
    out.append("</svg>")
    return "".join(out)


pct = lambda t: f"{t:.0f}%"

CSS = f"""
@page {{ size: 13.333in 7.5in; margin: 0; }}
* {{ box-sizing: border-box; border-radius: 0 !important; }}
body {{ margin: 0; font-family: Inter, sans-serif; color: {INK}; background: #fff; -webkit-font-smoothing: antialiased; }}
.slide {{ width: 1280px; height: 720px; padding: 26px 40px 20px; position: relative; overflow: hidden; page-break-after: always; display: flex; flex-direction: column; }}
.top {{ display: flex; justify-content: space-between; font-size: 10.5px; letter-spacing: .12em; text-transform: uppercase; color: {MUTED}; border-bottom: 2px solid {INK}; padding-bottom: 6px; }}
.top b {{ color: {INK}; letter-spacing: .02em; text-transform: none; font-size: 12px; }}
h1 {{ font-family: "Inter Display", Inter, sans-serif; font-weight: 800; font-size: 30px; line-height: 1.12; letter-spacing: -.015em; margin: 12px 0 6px; max-width: 1150px; }}
h1 em {{ font-style: normal; color: {ORANGE}; }}
.lede {{ font-size: 13.5px; line-height: 1.45; color: #3b4048; max-width: 1120px; margin: 0 0 12px; }}
.lede b {{ color: {INK}; }}
h2 {{ font-size: 10.5px; letter-spacing: .1em; text-transform: uppercase; color: {MUTED}; margin: 0 0 6px; font-weight: 700; }}
.row {{ display: flex; gap: 30px; }}
.rule {{ border-top: 1px solid {RULE}; padding-top: 9px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 10.6px; line-height: 1.32; }}
th {{ text-align: left; font-size: 8.8px; letter-spacing: .07em; text-transform: uppercase; color: {MUTED}; font-weight: 700; padding: 0 6px 4px 0; border-bottom: 1px solid {INK}; }}
td {{ padding: 4px 6px 4px 0; border-bottom: 1px solid {RULE}; vertical-align: top; }}
td.n, th.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
tr.total td {{ border-bottom: 2px solid {INK}; font-weight: 700; }}
.ib {{ display: inline-block; width: 78px; height: 8px; background: {SOFT}; vertical-align: middle; margin-left: 5px; }}
.ib i {{ display: block; height: 8px; }}
.num {{ font-family: "Inter Display", Inter; font-weight: 800; }}
.muted {{ color: {MUTED}; }}
.foot {{ margin-top: auto; font-size: 8.8px; color: {MUTED}; border-top: 1px solid {RULE}; padding-top: 5px; line-height: 1.4; }}
.call {{ font-weight: 800; font-size: 9.5px; letter-spacing: .04em; text-transform: uppercase; white-space: nowrap; }}
.c-dd {{ color: {GREEN}; }} .c-k {{ color: #b07d00; }} .c-dp {{ color: {MUTED}; }} .c-x {{ color: {RED}; }}
.mk {{ display: inline-block; width: 8px; height: 8px; margin-right: 5px; vertical-align: 0; }}
.big {{ font-family: "Inter Display", Inter; font-weight: 800; font-size: 26px; line-height: 1; }}
.flow {{ display: flex; align-items: stretch; }}
.step {{ flex: 1; padding: 0 12px 0 0; font-size: 10.6px; line-height: 1.38; }}
.step .k {{ font-family: "Inter Display"; font-weight: 800; font-size: 13px; color: {NAVY}; margin-bottom: 2px; }}
.arrow {{ width: 22px; display: flex; align-items: center; color: {ORANGE}; font-size: 18px; font-weight: 800; }}
.s3 td {{ padding-top: 7px; padding-bottom: 7px; }}
.hl {{ border-left: 4px solid {ORANGE}; padding: 2px 0 2px 12px; }}
"""

# ------------------------------------------------------------------ slide 1
AUD = [
    ("College club members", "40 partner clubs, group passes", "60,000", "Best 2025 show-up (86%); groups travel together", 70, 790, 699, 81, 100),
    ("Friends of registrants", "squad referrals", "9,000", "Cheapest 2025 attendees (₹69), 79% show-up", 50, 670, 555, 69, 90),
    ("Students at non-partner colleges", "ambassadors", "30,000", "87% of leads register", 50, 605, 484, 108, 103),
    ("Interest communities", "dance, music, coding groups", "15,000", "83% show-up at low cost", 20, 241, 207, 97, 96),
    ("Active searchers", "organic / SEO", "2,000", "Highest intent per rupee", 15, 269, 222, 72, 68),
    ("Warm site visitors", "retargeting only", "25,000", "Already engaged; paid capped here", 40, 301, 203, 274, 197),
    ("Creator audiences", "paid per registration", "1.5 lakh", "Big reach, low intent: pay on outcome", 20, 122, 82, 337, 243),
]
aud_rows = "".join(
    f'<tr><td><b>{i+1}. {a}</b> <span class="muted">· {b}</span></td><td class="n">{size}</td><td>{why}</td>'
    f'<td class="n">₹{bud}K</td><td class="n">{fmt(r)}</td><td class="n">{fmt(att)}{inline_bar(att, 700, 60, NAVY if i < 5 else GREY)}</td>'
    f'<td class="n"><span class="muted">₹{c25} →</span> <b>₹{c27}</b></td></tr>'
    for i, (a, b, size, why, bud, r, att, c25, c27) in enumerate(AUD))

S1 = f"""
<section class="slide">
  <div class="top"><span>1 / 3 &nbsp;·&nbsp; How high can we aim &nbsp;·&nbsp; Challenge A: attendee growth &nbsp;·&nbsp; Bengaluru</span><b>{{{{NAME}}}} · Growth APM, RISA Labs</b></div>
  <h1>We can bring <em>3,150 people</em> through the gates of CampusFest 2027, 54% more than 2025, on the same ₹3L budget</h1>
  <p class="lede">Base case: <b>2,600</b>. The growth doesn't come from buying more reach. It comes from the <b>875 people who registered in 2025 and never showed up</b>, and from moving money into the channels that actually produced attendees.</p>
  <div class="row">
    <div style="width:720px">
      <h2>The funnel, from reach to people at the gate</h2>
      {funnel()}
    </div>
    <div style="flex:1">
      <h2>Target: 2025 vs 2027</h2>
      {ladder()}
      <div style="font-size:10.4px;line-height:1.4;margin-top:2px"><b>Why Bengaluru:</b> its district has <b>1,106 colleges, the most in India</b>¹ (≈4.8 lakh students²). Our best 2025 channels, clubs and referrals, depend on that density. The metro also shortens the trip to the gate.</div>
    </div>
  </div>
  <div class="rule" style="margin-top:8px">
    <h2>Who we target, how many there are, and what each delivers (base case)</h2>
    <table>
      <thead><tr><th>Audience · channel</th><th class="n">Est. size</th><th>Why prioritise (2025 evidence)</th><th class="n">Budget</th><th class="n">Regs</th><th class="n">Attendees</th><th class="n">₹ per attendee, 2025 → 2027</th></tr></thead>
      <tbody>{aud_rows}
        <tr><td><b>+ Show-up engine</b> <span class="muted">· reminders, QR pass, timed entry</span></td><td class="n">all regs</td><td>Recovers 20% of no-shows (35% stretch)</td><td class="n">₹35K</td><td class="n" colspan="3" style="text-align:left;color:{MUTED}">effect is built into each row's attendees</td></tr>
        <tr class="total"><td>Total</td><td class="n">≈2.9 lakh</td><td></td><td class="n">₹3.00L</td><td class="n">2,997</td><td class="n">2,452 + 159 walk-ins</td><td class="n">₹134 → ₹115 per visitor</td></tr>
      </tbody>
    </table>
  </div>
  <div class="foot"><b>Capacity is the ceiling:</b> 2,500 gate admissions/day (assumption) × 2 days ÷ 1.59 admissions per visitor (2025) ≈ 3,150 unique visitors. More needs a third gate or timed entry, not more marketing.
  &nbsp;<b>Assumptions:</b> per-channel cost per lead, lead→registration and show-up start from 2025 actuals; marginal cost +50% per doubling of spend; median free-event no-show is 28%³ (we lost 31%).
  &nbsp;<b>Sources:</b> ¹ AISHE 2021-22 via Deccan Herald · ² 1,106 × 433 average enrolment, AISHE 2023-24 · ³ Pheedloop Event Data Lab #05 · all 2025 figures from the RISA dataset · model: strategy/model.py</div>
</section>"""

# ------------------------------------------------------------------ slide 2
BETS = [
    ("1", "Show-Up Engine", "WhatsApp confirm at T-7d, reminder at T-2d, QR pass with an entry slot. Unconfirmed seats go to the waitlist.",
     "31% of registrants never came. Confirmed ones attended at 77%, the rest at 0%.", 307, "₹35K · ops owner + automation",
     gantt((6, 4), (4, 0), (3,)), "10% holdout. Reconfirm rate, show-up lift, opt-outs", "4·5·5 = 100", "Double down", "c-dd"),
    ("2", "Squad Referrals", "Squads of 3+ get fast-lane entry and merch. The referrer is rewarded only when the friend checks in.",
     "Cheapest 2025 attendees (₹69), 79% show-up. Paying on check-in rewards attendance, not signups.", 544, "₹50K · growth PM + designer",
     gantt(None, (10, 0), (5,)), "A/B vs plain link. k, friend confirm rate, ₹ per referred attendee", "5·3·4 = 60", "Double down", "c-dd"),
    ("3", "Club Group Passes", "MoUs with 40 clubs. Groups of 8+ get group entry, perks and a leaderboard.",
     "Best 2025 show-up (86%) and lead→reg (90%), at ₹81 per attendee.", 130, "₹70K · 2 partnership leads",
     gantt((12, 9), (8, 1)), "Per club: signed by week 3, group size, regs, show-up", "3·4·3 = 36", "Double down", "c-dd"),
    ("4", "Paid → retargeting only", "Retarget site visitors only; creators paid per verified registration via unique codes.",
     "₹274 and ₹337 per attendee in 2025, 50% show-up. Clicks are cheap (₹6–35 CPC⁴), intent isn't.", 156, "₹60K (was ₹152K) · 1 marketer",
     gantt(None, (8, 0)), "Audience holdout. CPL ≤ ₹90, lead→reg ≥ 75%, opt-out ≤ 8%", "3·2·4 = 24", "Keep small", "c-k"),
    ("5", "Ambassador 2.0", "One ambassador per non-partner college, paid per verified attendee.",
     "₹108 per attendee, 75% show-up, but overlaps clubs and referrals.", 40, "₹50K · community manager",
     gantt((11, 10), (10, 0)), "Unique links. ≥ 8 regs a week each; show-up by quartile", "2·3·3 = 18", "Deprioritise", "c-dp"),
]
bet_rows = "".join(
    f'<tr><td class="num" style="font-size:18px;color:{NAVY};width:22px">{r}</td>'
    f'<td style="width:190px"><b style="font-size:11.4px">{name}</b><br>{concept}</td>'
    f'<td style="width:170px">{why}</td>'
    f'<td class="n" style="width:70px"><span class="num" style="font-size:16px">+{inc}</span><br>{inline_bar(inc, 544, 56, NAVY)}</td>'
    f'<td style="width:96px">{bud}</td>'
    f'<td style="width:120px">{g}</td>'
    f'<td style="width:118px">{test}</td>'
    f'<td style="width:78px"><span class="muted">ICE {ice}</span><br><span class="call {cls}">{call}</span></td></tr>'
    for (r, name, concept, why, inc, bud, g, test, ice, call, cls) in BETS)

S2 = f"""
<section class="slide">
  <div class="top"><span>2 / 3 &nbsp;·&nbsp; Where we place our bets</span><b>CampusFest 2027 · Bengaluru</b></div>
  <h1>Fix the leak first, then fund the channels that already work: <em>three bets carry 84% of the uplift</em></h1>
  <p class="lede">Five bets ranked by <b>Impact × Confidence × Ease</b> (each 1–5; confidence is set by how directly the 2025 data supports the bet). Together they take a re-run of the 2025 playbook from 1,983 to 3,160 visitors on the same ₹3L, paid for by cutting ₹92K of paid prospecting and creator spend.</p>
  <div class="row" style="gap:22px">
    <div style="width:838px">
      <table style="font-size:10.2px">
        <thead><tr><th>#</th><th>Bet and concept</th><th>Why it can work</th><th class="n">+ Attendees</th><th>Budget · team</th><th>Timeline</th><th>How we test it · KPIs</th><th>Score · call</th></tr></thead>
        <tbody>{bet_rows}</tbody>
      </table>
      <div style="font-size:8.6px;color:{MUTED};margin-top:3px">Timeline: grey = build, navy = live, orange tick = test readout or reward change. + Attendees are stacked in the order shown in the waterfall, so each depends on the bets before it.</div>
    </div>
    <div style="flex:1">
      <h2>Where the +1,177 visitors come from</h2>
      {waterfall()}
      <h2 style="margin-top:6px">Budget moves, 2025 → 2027</h2>
      {budget_shift()}
    </div>
  </div>
  <div class="row rule" style="margin-top:auto;font-size:10.4px;line-height:1.4;gap:26px">
    <div style="flex:1.1"><span class="call c-dd">Double down on 1–3:</span> strongest evidence and +981 of the +1,177. Bet 1 ships first because it makes every other channel's registrations worth more. <span class="call c-k">Keep 4 small</span> behind a weekly kill-switch. <span class="call c-dp">Deprioritise 5:</span> fund only top-quartile ambassadors.</div>
    <div style="flex:1"><b>Dependencies and overlap:</b> #2's reward needs #1's QR check-in. #3 and #5 chase the same students, so ambassadors work only colleges without a club partner. <b>Risks:</b> WhatsApp template approval (#1), referral fraud (#2), exam calendars (#3).</div>
    <div style="flex:1"><span class="call c-x">Reject:</span> a celebrity or headline-creator reveal (₹1–2L for an audience that showed up at 50%), lucky draws for signups ("interested" registrants attended at 0%), and hoardings (can't be measured or switched off).</div>
  </div>
  <div class="foot">⁴ India Instagram CPC range from upGrowth 2026 pricing guide (vendor benchmark). All other evidence from the 2025 RISA dataset. Contributions from strategy/model.py (assumptions in README §5).</div>
</section>"""

# ------------------------------------------------------------------ slide 3
Z = lambda a, b, c, l: (a, b, c, l)
G = [
    ("1 · Show-Up Engine", "<b>Reconfirm rate.</b> Risk: message fatigue and opt-outs; WhatsApp template rejected.",
     "Reconfirm % of the first 500 registrants vs holdout · test week 1",
     gauge(0, 100, [Z(0, 40, RED, "STOP"), Z(40, 60, AMBER, "CHANGE"), Z(60, 100, GREEN, "SCALE")], [0, 40, 60, 100], pct),
     "<b>Scale:</b> add a morning-of nudge and group check-in (needs ≥ 8 pt show-up lift). <b>Change:</b> new copy; ambassadors call the unconfirmed. <b>Stop:</b> after 2 failed variants or opt-out > 5%."),
    ("2 · Squad Referrals", "<b>Referrals per registrant (k).</b> Risk: fake friends and duplicate identities.",
     "Referred registrations per registrant · first 10 days",
     gauge(0, 0.4, [Z(0, 0.10, RED, "STOP"), Z(0.10, 0.25, AMBER, "CHANGE"), Z(0.25, 0.4, GREEN, "SCALE")], [0, 0.1, 0.25, 0.4], lambda t: f"{t:.2f}"),
     "<b>Scale:</b> +₹15K rewards if ≤ ₹90 per referred attendee. <b>Change:</b> swap the reward, make sharing one tap. <b>Stop:</b> or if > 10% of referrals are duplicates. Paying on check-in caps fraud losses."),
    ("3 · Club Group Passes", "<b>Clubs signed and group size.</b> Risk: exam calendars, slow MoUs.",
     "Clubs signed of 40 · by week 3",
     gauge(0, 40, [Z(0, 15, RED, "STOP"), Z(15, 25, AMBER, "CHANGE"), Z(25, 40, GREEN, "SCALE")], [0, 15, 25, 40], lambda t: f"{t:.0f}"),
     "<b>Scale:</b> sign the next 20 clubs. <b>Change:</b> lower the minimum group from 8 to 5, add club-vs-club prizes. <b>Stop</b> new signings and drop any club with < 10 regs after 3 weeks."),
    ("4 · Paid retargeting + creators", "<b>Cost per expected attendee vs portfolio.</b> Risk: cheap clicks that never show.",
     "CPEA ÷ portfolio CPEA, plus opt-out and cancel rates · every week",
     gauge(0, 3, [Z(0, 1, GREEN, "SCALE"), Z(1, 2, AMBER, "CHANGE"), Z(2, 3, RED, "STOP")], [0, 1, 2, 3], lambda t: f"{t:.0f}×"),
     "<b>Scale</b> if no quality flag. <b>Change:</b> new creative or audience when CTR < 2% or lead→reg < 75%. <b>Stop</b> at ≥ 2× with a quality flag for 2 weeks; the allocator moves the money."),
    ("5 · Ambassador 2.0", "<b>Registrations per ambassador.</b> Risk: attrition, spammy outreach.",
     "Registrations per ambassador per week · from week 3",
     gauge(0, 12, [Z(0, 3, RED, "STOP"), Z(3, 8, AMBER, "CHANGE"), Z(8, 12, GREEN, "SCALE")], [0, 3, 8, 12], lambda t: f"{t:.0f}"),
     "<b>Scale:</b> bonus and a second college for the top quartile. <b>Change:</b> coaching and shared scripts. <b>Stop</b> after 3 weeks below 3; move commissions to squad rewards."),
]
g_rows = "".join(
    f'<tr><td style="width:150px"><b style="font-size:11.4px">{a}</b></td><td style="width:215px">{b}</td><td style="width:170px">{c}</td><td style="width:262px">{g}</td><td>{e}</td></tr>'
    for a, b, c, g, e in G)

S3 = f"""
<section class="slide s3">
  <div class="top"><span>3 / 3 &nbsp;·&nbsp; How we'll know what's working</span><b>CampusFest 2027 · Bengaluru</b></div>
  <h1>Each bet gets one early number that tells us to <em>scale, change or stop it</em> within two weeks</h1>
  <p class="lede">Attendance is only visible on event day, so we steer on the signals that predicted it in 2025: <b>confirmation</b> (confirmed registrants attended at 77%, everyone else at 0%), <b>cost per expected attendee</b>, and <b>quality flags</b> (cancellations, opt-outs). Thresholds are agreed before launch, so decisions aren't argued after the fact.</p>
  <table>
    <thead><tr><th>Bet</th><th>Critical variable · biggest risk</th><th>Early signal · when we read it</th><th>Threshold</th><th>What we do when it moves</th></tr></thead>
    <tbody>{g_rows}</tbody>
  </table>
  <div class="row" style="margin-top:12px;gap:30px">
    <div style="flex:1.65">
      <h2>The Growth Center runs this loop every Monday</h2>
      <div class="flow">
        <div class="step"><div class="k">1 Detect</div>The verdict board applies these thresholds to every campaign, at any snapshot date, with no future data leaking in.</div><div class="arrow">→</div>
        <div class="step"><div class="k">2 Diagnose</div>Ask the AI copilot “why?”. It answers from live data, shows the queries it ran, and says when the data can't answer.</div><div class="arrow">→</div>
        <div class="step"><div class="k">3 Decide</div>The allocator shows where the next ₹ adds the most attendees. Every assumption is labelled and editable.</div><div class="arrow">→</div>
        <div class="step"><div class="k">4 Act</div>The copilot drafts the task or budget change. It saves only when someone clicks Confirm, and every change is logged.</div>
      </div>
    </div>
    <div style="flex:1" class="hl">
      <h2 style="margin-bottom:2px">Back-test on 2025 data</h2>
      <div style="display:flex;gap:12px;align-items:flex-start">
        <div class="big" style="color:{ORANGE}">+380</div>
        <div style="font-size:10.6px;line-height:1.4">The same rules flag Creator Partners on <b>28 Feb</b> and Paid Social on <b>15 Mar</b>, yet ₹42K more went to them. Moved to referrals and clubs (≈₹80 per attendee), 2025 lands near <b>2,430 visitors</b>, past the 2,200 goal (estimate).</div>
      </div>
    </div>
  </div>
  <div class="foot">CPEA = cost per expected attendee: spend ÷ verified visitors after the event starts, or spend ÷ (active registrations × assumed show-up) before it. Quality flag = cancel or opt-out rate ≥ 1.5× portfolio, or show-up &lt; 0.8× portfolio. Live in the app's Diagnose &amp; Decide tab.</div>
</section>"""

html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>CampusFest 2027 Growth Strategy</title><style>{CSS}</style></head><body>{S1}{S2}{S3}</body></html>"""
Path(__file__).with_name("slides.html").write_text(html)
print("wrote slides.html")
