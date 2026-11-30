// Screenshot the demo video's title and closing cards at 1920 x 1080.
// Needs Node and Playwright (npm install playwright && npx playwright install chromium);
// or open each .html in Chrome at 1920 x 1080 and take a screenshot.
// Usage (repo root): node benchmarks/demo/cards/render_cards.js [out_dir=results/demo/video]
const path = require('path');
const { pathToFileURL } = require('url');
const { chromium } = require('playwright');

(async () => {
  const out = process.argv[2] || path.join('results', 'demo', 'video');
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  for (const name of ['title', 'closing']) {
    await page.goto(pathToFileURL(path.join(__dirname, `${name}.html`)).href, { waitUntil: 'networkidle' });
    await page.evaluate(() => document.fonts.ready);
    const file = path.join(out, `card_${name}.png`);
    await page.screenshot({ path: file });
    console.log(`wrote ${file}`);
  }
  await browser.close();
})();
