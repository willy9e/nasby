const { chromium } = require('playwright');
const D = process.argv[2];
const pages = ['home','browse','browse/Documents','browse/Documents/Home','photos','review','deadlines','cleanup','history','music','library','addons','status','tasks','analytics','settings','settings/appearance','settings/accounts','settings/menu','settings/drives','ask','albums','people','scan','dupes','rules','changes','search'];
async function run(b, name, opts, list, dark) {
  const ctx = await b.newContext({ storageState: D + '/../state.json', ...opts }); const p = await ctx.newPage();
  const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text().slice(0, 160)));
  await p.goto('http://127.0.0.1:8080/#/home'); await p.waitForTimeout(1500);
  if (dark) { await p.evaluate(() => { localStorage.setItem('mode', 'dark'); document.documentElement.dataset.mode = 'dark'; }); }
  for (const r of list) {
    await p.goto('http://127.0.0.1:8080/#/' + r); await p.waitForTimeout(1300);
    await p.screenshot({ path: `${D}/${name}-${r.replace(/\//g, '_')}.png` });
    const h = await p.evaluate(() => [document.documentElement.scrollHeight, document.documentElement.scrollWidth, innerWidth]);
    console.log(name, r, 'h=' + h[0], h[1] > h[2] ? 'OVERFLOW-X ' + h[1] : '');
  }
  if (name === 'd') {
    await p.goto('http://127.0.0.1:8080/#/browse/Documents/Home'); await p.waitForTimeout(1200);
    await p.locator('.it').first().click(); await p.waitForTimeout(1500); await p.screenshot({ path: `${D}/d-preview.png` });
    await p.keyboard.press('Escape'); await p.goto('http://127.0.0.1:8080/#/home'); await p.waitForTimeout(800);
    await p.click('#meBtn'); await p.waitForTimeout(400); await p.screenshot({ path: `${D}/d-memenu.png` }); await p.keyboard.press('Escape'); await p.mouse.click(700, 600);
    await p.click('#themeBtn'); await p.waitForTimeout(400); await p.screenshot({ path: `${D}/d-theme.png` }); await p.mouse.click(700, 700);
    await p.keyboard.press('Control+k'); await p.waitForTimeout(500); await p.screenshot({ path: `${D}/d-palette.png` }); await p.keyboard.press('Escape');
    await p.goto('http://127.0.0.1:8080/#/home'); await p.waitForTimeout(600);
    await p.click('#qform'); await p.fill('#q', 'lease'); await p.keyboard.press('Enter'); await p.waitForTimeout(1800); await p.screenshot({ path: `${D}/d-search-lease.png` }); console.log(p.url());
    await p.goto('http://127.0.0.1:8080/#/home'); await p.waitForTimeout(1000); await p.screenshot({ path: `${D}/d-home-full.png`, fullPage: true });
    await p.goto('http://127.0.0.1:8080/#/settings'); await p.waitForTimeout(1000); await p.screenshot({ path: `${D}/d-settings-full.png`, fullPage: true });
  }
  console.log(name, 'errors:', [...new Set(errs)].slice(0, 8));
  await ctx.close();
}
(async () => {
  const b = await chromium.launch();
  await run(b, 'd', { viewport: { width: 1440, height: 900 } }, pages);
  await run(b, 'k', { viewport: { width: 1440, height: 900 } }, ['home','browse/Documents/Home','photos','review','settings','analytics'], true);
  await run(b, 'm', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }, ['home','browse','browse/Documents/Home','photos','review','settings','deadlines','analytics','status','search']);
  await run(b, 't', { viewport: { width: 900, height: 1100 } }, ['home','browse/Documents/Home','settings','review']);
  await b.close();
})();
