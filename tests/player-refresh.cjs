// Optional offline Chromium check. Run node tests/player-refresh.cjs with
// Playwright installed. Set CHROMIUM to use a local executable.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    const epochMs = Date.parse("2026-12-26T12:00:00Z");
    const channel = { id: "news", number: 1, name: "News", versions: [
      { v: 1, epochMs, manifest: "news.json", details: "details.json" },
    ] };
    const items = ["Morning", "Evening"].map(title => ({ title, id: title, duration: 3600 }));
    let release;
    const details = new Promise(resolve => { release = resolve; });
    await context.route("**/*", async route => {
      const url = new URL(route.request().url());
      if (url.host !== "guide.test") return route.abort();
      const path = url.pathname;
      if (url.searchParams.has("_clock") || path === "/other") return route.fulfill({ body: "" });
      if (path === "/data/lineup.json") return route.fulfill({ json: { channels: [channel] } });
      if (path === "/data/news.json") return route.fulfill({ json: { items } });
      if (path === "/data/details.json") {
        await details;
        return route.fulfill({ json: { items: [{ description: "Late arrival" }] } });
      }
      if (["/", "/app.js", "/style.css"].includes(path)) {
        return route.fulfill({ path: path === "/" ? "client/index.html" : "client" + path });
      }
      return route.abort();
    });
    await page.addInitScript(epoch => {
      window.time = epoch;
      Date.now = () => window.time;
      window.setInterval = (fn, ms) => { if (ms === 10000) window.sync = fn; };
    }, epochMs);
    await page.goto("http://guide.test/?debug");
    await page.waitForFunction(() => window.latv);
    assert.equal(await page.textContent("#infoTitle"), "Morning");
    release();
    await page.waitForFunction(() => document.querySelector("#infoNowDesc").textContent === "Late arrival");

    for (const rate of [1, 6]) {
      await cdp.send("Emulation.setCPUThrottlingRate", { rate });
      for (const keys of [0, 50000]) {
        const result = await page.evaluate(count => {
          localStorage.setItem("neonstartv:reactions", JSON.stringify(Object.fromEntries(
            Array.from({ length: count }, (_, i) => ["news/" + i, { laugh: 1 }]))));
          const tick = () => { window.time += 10000; window.sync(); void document.body.offsetHeight; };
          for (let i = 0; i < 5; i++) tick();
          const observer = new MutationObserver(() => {});
          observer.observe(document.body, { subtree: true, childList: true });
          const start = performance.now();
          for (let i = 0; i < 50; i++) tick();
          const ms = (performance.now() - start) / 50;
          const nodes = observer.takeRecords().reduce((n, r) => n + r.addedNodes.length, 0) / 50;
          observer.disconnect();
          return { ms, nodes };
        }, keys);
        console.log({ rate, keys, ...result });
      }
    }
    assert.equal(await page.textContent("#vcrElapsed"), "36:40");
    assert.equal(await page.$eval("#osdFill", e => e.style.width), "61.1%");
    const button = "#reactions button:first-child";
    const count = button + " .reaction-count";
    const original = await page.$(button);
    await page.evaluate(() => window.sync());
    assert(await original.evaluate(el => el.isConnected), "unchanged programme replaced buttons");
    await page.evaluate(() => { latv.setMode("paused"); window.sync(); });
    assert.equal(await page.evaluate(() => navigator.mediaSession.playbackState), "paused");
    await page.evaluate(() => { latv.setMode("standby"); window.sync(); });
    await page.evaluate(() => { localStorage.setItem("neonstartv:reactions", "{}"); });
    await page.$eval(button, el => el.click());
    assert.equal(await page.textContent(count), "1");
    const other = await context.newPage();
    await other.goto("http://guide.test/other");
    await other.evaluate(() => localStorage.setItem("neonstartv:reactions", '{"news/Morning":{"laugh":7}}'));
    await page.waitForFunction(s => document.querySelector(s).textContent === "7", count);
    await other.evaluate(() => localStorage.clear());
    await page.waitForFunction(s => document.querySelector(s).textContent === "0", count);
    await page.evaluate(epoch => { window.time = epoch + 3600000; window.sync(); }, epochMs);
    assert.equal(await page.textContent("#infoTitle"), "Evening");
    assert.equal(await page.evaluate(() => navigator.mediaSession.metadata.title), "Evening");
    assert.equal(await page.textContent("#osdTitle"), "Evening");
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
