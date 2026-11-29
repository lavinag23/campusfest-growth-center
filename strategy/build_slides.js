// Render strategy/slides.html -> CampusFest_Growth_Strategy.pdf (3 pages, 16:9).
// Usage: node strategy/build_slides.js "Your Name"     (needs: npm i playwright && npx playwright install chromium)
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
(async () => {
  const name = process.argv[2] || 'Your Name';
  const html = fs.readFileSync(path.join(__dirname, 'slides.html'), 'utf8').replace('{{NAME}}', name);
  const tmp = path.join(__dirname, '_rendered.html'); fs.writeFileSync(tmp, html);
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto('file://' + tmp);
  const out = path.join(__dirname, '..', 'CampusFest_Growth_Strategy.pdf');
  await p.pdf({ path: out, width: '13.333in', height: '7.5in', printBackground: true });
  await b.close(); fs.unlinkSync(tmp); console.log('wrote', out);
})();
