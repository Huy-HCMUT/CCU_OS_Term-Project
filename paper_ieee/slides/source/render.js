// Print build/deck.html to ../final_presentation.pdf (one 1920 x 1080 page per slide).
// Needs Node and Playwright:  npm install playwright && npx playwright install chromium
// Optional argument: a path prefix for one PNG per slide, e.g. build/shot -> build/shot-01.png ...
const path = require('path');
const { pathToFileURL } = require('url');
const { chromium } = require('playwright');

(async () => {
  const src = path.join(__dirname, 'build', 'deck.html');
  const pdf = path.join(__dirname, '..', 'final_presentation.pdf');
  const png = process.argv[2];
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  await page.goto(pathToFileURL(src).href, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  await page.pdf({ path: pdf, width: '1920px', height: '1080px', printBackground: true });
  if (png) {
    const slides = await page.$$('section');
    for (let i = 0; i < slides.length; i++) {
      await slides[i].screenshot({ path: `${png}-${String(i + 1).padStart(2, '0')}.png` });
    }
  }
  await browser.close();
  console.log(`wrote ${pdf}`);
})();
