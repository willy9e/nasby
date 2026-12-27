const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } }); const p = await ctx.newPage();
  const D = process.argv[2];
  await p.goto('http://127.0.0.1:8080/login'); await p.waitForTimeout(800);
  await p.screenshot({ path: D + '/00-create-account.png' });
  await p.fill('#on', 'Willy'); await p.fill('#ol', 'willy'); await p.fill('#n1', 'correct horse battery staple'); await p.fill('#n2', 'correct horse battery staple');
  await p.click('#go'); await p.waitForTimeout(2500);
  console.log(p.url()); await p.screenshot({ path: D + '/01-after-create.png' });
  console.log((await p.locator('body').innerText()).slice(0, 2500));
  await ctx.storageState({ path: D + '/../state.json' });
  await b.close();
})();
