const { chromium } = require('playwright');
const D = process.argv[2];
const fn = () => {
  const parse = c => { const m = c.match(/[\d.]+/g).map(Number); return m.length >= 4 && c.startsWith('rgba') ? m : [...m.slice(0,3), 1]; };
  const cv = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgb = c => { cv.clearRect(0,0,1,1); cv.fillStyle = c; cv.fillRect(0,0,1,1); const d = cv.getImageData(0,0,1,1).data; return [d[0], d[1], d[2], d[3]/255]; };
  const lum = ([r,g,b]) => { const f = v => { v/=255; return v <= .03928 ? v/12.92 : ((v+.055)/1.055)**2.4; }; return .2126*f(r)+.7152*f(g)+.0722*f(b); };
  const bgOf = el => { let stack = []; for (let e = el; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c[3] > 0) { stack.push(c); if (c[3] >= 1) break; } } let out = [255,255,255]; for (const c of stack.reverse()) out = out.map((v,i) => v*(1-c[3]) + c[i]*c[3]); return out; };
  const seen = new Map(), sizes = {};
  for (const el of document.querySelectorAll('body *')) {
    if (!el.checkVisibility || !el.checkVisibility()) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1); if (!own) continue;
    const cs = getComputedStyle(el), fg = rgb(cs.color), bg = bgOf(el);
    const f = fg.slice(0,3).map((v,i) => v*fg[3] + bg[i]*(1-fg[3]));
    const a = lum(f), b = lum(bg), ratio = (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
    sizes[cs.fontSize] = (sizes[cs.fontSize]||0)+1;
    if (ratio < 4.5) { const k = (el.className||el.tagName)+'|'+ratio.toFixed(2); if (!seen.has(k)) seen.set(k, `${ratio.toFixed(2)}  ${cs.fontSize}  <${el.tagName.toLowerCase()} class="${el.className}"> "${el.textContent.trim().slice(0,40)}"`); }
  }
  const small = []; for (const el of document.querySelectorAll('button,a,select,input,summary')) { if (!el.checkVisibility()) continue; const r = el.getBoundingClientRect(); if (r.width && (r.height < 40 || r.width < 40) && r.top < innerHeight) small.push(`${Math.round(r.width)}x${Math.round(r.height)} ${(el.getAttribute('aria-label')||el.title||el.textContent.trim()).slice(0,24)||el.className}`); }
  const noname = [...document.querySelectorAll('button,a')].filter(e => e.checkVisibility() && !e.textContent.trim() && !e.getAttribute('aria-label') && !e.title).map(e => e.id || e.className || e.outerHTML.slice(0,60));
  return { low: [...seen.values()], sizes, small, noname };
};
(async () => {
  const b = await chromium.launch();
  for (const [name, opts, dark, routes] of [['desktop-light', { viewport: { width: 1440, height: 900 } }, false, ['home','browse/Documents/Home','review','status','settings']], ['desktop-dark', { viewport: { width: 1440, height: 900 } }, true, ['home','browse/Documents/Home','review']], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }, false, ['home','browse/Documents/Home','review','photos']]]) {
    const ctx = await b.newContext({ storageState: D + '/../state.json', colorScheme: dark ? 'dark' : 'light', ...opts }); const p = await ctx.newPage();
    for (const r of routes) {
      await p.goto('http://127.0.0.1:8080/#/' + r); await p.waitForTimeout(1300);
      const o = await p.evaluate(fn);
      console.log(`\n== ${name} ${r} mode=${await p.evaluate(() => document.documentElement.dataset.mode)}`);
      console.log(' low contrast:\n  ' + o.low.join('\n  '));
      if (name === 'phone') console.log(' targets under 40px: ' + o.small.join(' | '));
      if (o.noname.length) console.log(' unnamed controls: ' + [...new Set(o.noname)].join(' | '));
      if (r === 'settings' || r === 'home') console.log(' font sizes: ' + JSON.stringify(o.sizes));
    }
    await ctx.close();
  }
  await b.close();
})();
