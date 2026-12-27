// Offline guide timer check. Run node tests/hidden-guide.cjs with Playwright
// and a baked checkout. Set CHROMIUM for a local browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

async function check(browser) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: "no-preference" });
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.host !== "guide.test") return route.abort();
    if (url.searchParams.has("_clock")) return route.fulfill({ status: 204 });
    const path = /^\/(assets|data)\//.test(url.pathname) ? "." + url.pathname
      : "client" + (url.pathname === "/" ? "/index.html" : url.pathname);
    return fs.existsSync(path) ? route.fulfill({ path }) : route.abort();
  });
  await page.addInitScript(() => {
    window.now = Date.parse("2026-12-26T12:00:00Z");
    Date.now = () => window.now;
    window.timers = {};
    window.setInterval = (fn, ms) => { timers[ms] = fn; };
  });
  await page.goto("http://guide.test/?debug");
  await page.waitForFunction(() => window.latv);
  await page.evaluate(() => {
    const grid = document.querySelector("#tvGrid");
    window.rebuilds = window.scrolls = 0;
    grid.scrollTo = () => { window.scrolls++; };
    new MutationObserver(records => {
      for (const record of records) {
        if (record.addedNodes[0]?.matches(".grid-time-header")) window.rebuilds++;
      }
    }).observe(grid, { childList: true });
    window.tick = () => { window.now += 15000; timers[5000](); timers[15000](); };
    grid.scrollTop = 112;
    return document.querySelector("#videoCol").requestFullscreen();
  });
  const elapsed = await page.evaluate(() => {
    void document.body.offsetHeight;
    const t = performance.now();
    for (let i = 0; i < 12; i++) { tick(); void document.body.offsetHeight; }
    return performance.now() - t;
  });
  const counts = () => page.evaluate(() => [rebuilds, scrolls]);
  console.log({ fullscreenTicks: 12, elapsedMs: elapsed, rebuilds: (await counts())[0] });
  assert.deepEqual(await counts(), [0, 0]);
  await page.evaluate(() => document.exitFullscreen());
  await page.waitForFunction(() => window.rebuilds === 1);
  assert.equal(await page.evaluate(() => document.querySelector("#tvGrid").scrollTop), 112);

  // Simulate a hidden tab while an overlay is also hiding the guide.
  await page.evaluate(() => {
    document.querySelector('[data-nav="about"]').click();
    tick();
    Object.defineProperty(document, "hidden", { value: true, configurable: true });
    document.querySelector('[data-nav="guide"]').click();
    tick();
  });
  assert.deepEqual(await counts(), [1, 0]);
  await page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event("visibilitychange"));
    document.dispatchEvent(new Event("visibilitychange"));
  });
  assert.deepEqual(await counts(), [2, 0]);
  await page.evaluate(() => {
    document.querySelector('[data-nav="directory"]').click();
    tick();
    latv.setSearch(latv.tuned.name);
    document.querySelector('[data-nav="guide"]').click();
  });
  assert.deepEqual(await counts(), [3, 0], "search already rebuilt the guide");
  await page.evaluate(() => { latv.setSearch(""); tick(); });
  assert.deepEqual(await counts(), [5, 1], "visible guide timers resumed");
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try { await check(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
