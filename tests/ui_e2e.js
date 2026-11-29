// Browser end-to-end test of the deployed UI. Usage: node tests/ui_e2e.js https://your-app.onrender.com [outdir]
// Reverts its edits (spend cell, campaign status, task).
const { chromium } = require('playwright');
const BASE = (process.argv[2] || 'http://localhost:8000').replace(/\/$/, '');
const OUT = process.argv[3] || '.';
const results = [];
const step = async (id, name, fn) => {
  try { const d = await fn(); results.push([id, name, 'PASS', d || '']); }
  catch (e) { results.push([id, name, 'FAIL', String(e.message || e).slice(0, 200)]); }
  const r = results[results.length - 1]; console.log(`${r[0].padEnd(4)} ${r[2].padEnd(5)} ${r[1]} — ${r[3]}`);
};
const num = (s) => parseInt(String(s).replace(/[^\d-]/g, ''), 10);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
  const p = await ctx.newPage();
  const errors = []; p.on('pageerror', e => errors.push(e.message)); p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  p.setDefaultTimeout(90000);
  // wait until the app has finished its latest refresh (body[data-loading="0"])
  const idle = async () => { await p.waitForTimeout(200); await p.waitForSelector('body[data-loading="0"]', { timeout: 120000 }); };
  const tab = async (t) => { await p.click(`#tabs button[data-tab=${t}]`); await idle(); };
  const apiGet = (path) => p.evaluate(async (u) => (await fetch(u)).json(), path);
  const kpi = async (i) => num(await p.locator('#kpis .kpi .v').nth(i).innerText());

  await step('U1', 'App loads with KPI cards', async () => {
    await p.goto(BASE + '/'); await p.evaluate(() => localStorage.clear()); await p.reload();
    await p.waitForSelector('#kpis .kpi'); await idle();
    const v = await kpi(0); if (v !== 2050) throw new Error('visitors card shows ' + v); return 'visitors card = 2,050';
  });
  await step('U2', 'Snapshot date changes every number', async () => {
    await p.selectOption('#asofPreset', '2025-03-15'); await idle();
    const regs = await kpi(1); if (regs !== 1562) throw new Error('regs at 15 Mar = ' + regs);
    await p.screenshot({ path: `${OUT}/ui_overview_15mar.png` }); return 'registrations card = 1,562 on 15 Mar';
  });
  await step('U3', 'Funnel campaign filter', async () => {
    await p.selectOption('#asofPreset', '2025-04-20'); await idle();
    await p.selectOption('#funnelCampaign', 'C02'); await p.waitForFunction(() => document.querySelector('#funnel').innerText.includes('680'), null, { timeout: 60000 });
    const t = await p.locator('#funnel').innerText(); if (!t.includes('680')) throw new Error('funnel missing 680'); return 'Paid Social funnel shows 680 registrations';
  });
  await step('U4', 'Campaigns table + verdicts render', async () => {
    await tab('campaigns'); await p.waitForSelector('#campTable tbody tr.clickable');
    const rows = await p.locator('#campTable tbody tr.clickable').count();
    const v = await p.locator('#campTable').innerText(); if (!/stop \/ cut/i.test(v)) throw new Error('no stop verdict');
    await p.screenshot({ path: `${OUT}/ui_campaigns.png`, fullPage: true }); return `${rows} campaigns, verdicts visible`;
  });
  await step('U5', 'Change campaign status in UI (then revert)', async () => {
    await p.selectOption('[data-cstatus=C07]', 'paused'); await p.waitForSelector('#toast.show'); await idle();
    let st;
    try { st = (await apiGet('/api/campaigns')).campaigns.find(c => c.campaign_id === 'C07').status; }
    finally { await p.selectOption('[data-cstatus=C07]', 'active'); await p.waitForSelector('#toast.show'); await idle(); }
    if (st !== 'paused') throw new Error('status not saved: ' + st); return 'saved to database and reverted';
  });
  await step('U6', 'Campaign drill-down modal', async () => {
    await p.click('#campTable tr[data-cid=C03] td:first-child'); await p.waitForSelector('#modal.open');
    const t = await p.locator('#modalBody').innerText(); await p.click('#modalBody .btn.ghost');
    if (!t.includes('Creator Partners')) throw new Error('modal content'); return 'Creator Partners funnel + reasons';
  });
  await step('U7', 'Diagnose tab: bottlenecks, allocator, decision board', async () => {
    await tab('diagnose'); await p.waitForSelector('#findings'); await p.fill('#allocAmount', '20000'); await p.click('#allocBtn'); await p.waitForFunction(() => document.querySelector('#allocOut').innerText.includes('20,000'), null, { timeout: 60000 });
    const a = await p.locator('#allocOut').innerText(); if (!a.includes('20,000')) throw new Error('allocator output: ' + a.slice(0, 80));
    const lanes = await p.locator('#decisionBoard .lane').count();
    await p.screenshot({ path: `${OUT}/ui_diagnose.png`, fullPage: true }); return `allocator ran for ₹20,000; ${lanes} decision lanes`;
  });
  await step('U8', 'Decision board → task (create, move, delete)', async () => {
    await p.click('[data-mktask=C02]'); await p.waitForSelector('#modal.open');
    await p.fill('#tfTitle', 'UI E2E: cap Paid Social'); await p.click('#tfSave'); await p.waitForTimeout(1500);
    await tab('execution'); await p.waitForSelector('.tcard');
    const card = p.locator('.tcard', { hasText: 'UI E2E: cap Paid Social' }); if (await card.count() !== 1) throw new Error('task not on board');
    await card.locator('select').selectOption('done'); await p.waitForTimeout(2500);
    const done = await p.locator('#kanban .lane').nth(3).innerText(); if (!done.includes('UI E2E')) throw new Error('not moved to Done');
    p.once('dialog', d => d.accept()); await p.locator('.tcard', { hasText: 'UI E2E' }).locator('[data-tdel]').click(); await p.waitForTimeout(2500);
    return 'created from verdict, moved to Done, deleted';
  });
  await step('U9', 'Edit spend cell in Data tab → Overview updates (then revert)', async () => {
    const editCell = async (value) => {
      await tab('data'); await p.selectOption('#dailyCampaign', 'C06'); await idle();
      const cell = p.locator('td[data-aid="AD-C06-0120"][data-col=marketing_spend_inr]');
      const before = (await cell.innerText()).trim();
      await cell.click(); await p.keyboard.press('Control+A'); await p.keyboard.type(String(value)); await p.keyboard.press('Enter');
      await p.waitForSelector('#toast.show', { timeout: 60000 });
      return num(before);
    };
    const orig = await editCell(11400);
    let sp;
    try { await tab('overview'); sp = await kpi(3); }
    finally { await editCell(orig); await tab('overview'); }
    const back = await kpi(3);
    if (sp !== 274000 + (11400 - orig)) throw new Error('spend card after edit = ' + sp);
    if (back !== 274000) throw new Error('spend not restored: ' + back);
    return `spend card ${sp.toLocaleString('en-IN')} after edit, ${back.toLocaleString('en-IN')} after revert`;
  });
  await step('U10', 'Assumptions + targets panels render', async () => {
    const n = await p.locator('[data-setting]').count(); const t = await p.locator('#targetsTable').innerText();
    if (n < 4 || !t.includes('Attendee revised plan')) throw new Error('panels'); await p.screenshot({ path: `${OUT}/ui_data.png`, fullPage: true }); return `${n} editable assumptions; both target versions shown`;
  });
  await step('U11', 'AI panel opens and reports provider', async () => {
    await p.click('#chatToggle'); await p.waitForTimeout(500); const s = await p.locator('#aiProvider').innerText();
    await p.screenshot({ path: `${OUT}/ui_chat_panel.png` }); return s;
  });
  await step('U12', 'Chat round-trip from the UI', async () => {
    await p.fill('#chatText', 'How many verified visitors did we get versus the goal?'); await p.click('#chatSend');
    await p.waitForFunction(() => !document.querySelector('.typing'), null, { timeout: 180000 });
    const last = await p.locator('#chatBody .msg.bot').last().innerText(); await p.screenshot({ path: `${OUT}/ui_chat_answer.png` });
    if (last.startsWith('⚠️')) throw new Error(last.slice(0, 160)); if (!last.replace(/,/g, '').includes('2050')) throw new Error('answer lacks 2,050: ' + last.slice(0, 160));
    return last.slice(0, 120).replace(/\n/g, ' ');
  });
  await step('U13', 'Mobile layout (390px) has no horizontal scroll', async () => {
    await p.click('#chatClose'); await p.setViewportSize({ width: 390, height: 844 }); await tab('overview'); await p.waitForTimeout(1000);
    const w = await p.evaluate(() => document.documentElement.scrollWidth); await p.screenshot({ path: `${OUT}/ui_mobile.png` });
    if (w > 392) throw new Error('page width ' + w); return 'width ' + w + 'px';
  });
  await step('U14', 'No JavaScript errors during the run', async () => { if (errors.length) throw new Error(errors.slice(0, 3).join(' | ')); return 'none'; });
  await b.close();
  const pass = results.filter(r => r[2] === 'PASS').length; console.log(`\n${pass}/${results.length} passed`);
  require('fs').writeFileSync(require('path').join(__dirname, 'ui_e2e_results.json'), JSON.stringify(results, null, 1));
})();
