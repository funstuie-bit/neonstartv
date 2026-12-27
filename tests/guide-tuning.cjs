// Optional browser regression check. Run from a baked checkout with Playwright
// and Chromium available: node tests/guide-tuning.cjs
// Set CHROMIUM to use an installed browser. No requests leave the browser.
const { chromium } = require("playwright");
const fs = require("node:fs");
const assert = require("node:assert/strict");

async function run(browser, copies, rate) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  const lineup = JSON.parse(fs.readFileSync("data/lineup.json"));
  const original = lineup.channels.slice();
  for (let i = 1; i < copies; i++) {
    for (const ch of original) {
      const number = lineup.channels.length + 1;
      lineup.channels.push({ ...ch, id: "clone-" + number, number });
    }
  }

  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.hostname !== "guide.test") return route.abort();
    if (url.pathname === "/data/lineup.json") return route.fulfill({ json: lineup });
    if (url.searchParams.has("_clock")) return route.fulfill({ body: "" });
    const path = /^\/(assets|data)\//.test(url.pathname) ? "." + url.pathname
      : "client" + (url.pathname === "/" ? "/index.html" : url.pathname);
    return fs.existsSync(path) ? route.fulfill({ path }) : route.abort();
  });
  await page.addInitScript(() => {
    window.time = Date.parse("2026-12-26T22:30:00Z");
    Date.now = () => window.time;
    const interval = window.setInterval;
    window.setInterval = (fn, ms, ...args) => {
      if (ms === 15000) window.refreshGuide = fn;
      else return interval(fn, ms, ...args);
    };
  });
  await page.goto("http://guide.test/?debug");
  await page.waitForFunction(() => window.latv);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate });
  const result = await page.evaluate((samples) => {
    const grid = document.querySelector("#tvGrid");
    const first = grid.querySelector(".grid-row");
    const channels = latv.channels.filter((ch) => !ch.hidden);
    const times = [];
    for (let i = 0; i < samples + 2; i++) {
      void document.body.offsetHeight;
      const start = performance.now();
      latv.tune(channels[(i + 1) % channels.length].id);
      void document.body.offsetHeight;
      if (i >= 2) times.push(performance.now() - start);
    }
    times.sort((a, b) => a - b);
    const medianMs = +times[Math.floor(samples / 2)].toFixed(2);
    return { channels: channels.length, medianMs, reused: first.isConnected };
  }, copies === 1 ? 15 : 7);
  console.log({ rate, ...result });

  if (copies === 1 && rate === 1) await page.evaluate(() => {
    const grid = document.querySelector("#tvGrid");
    const channels = latv.channels.filter((ch) => !ch.hidden);
    const first = channels[0], last = channels.at(-1);
    function check(ok, message) { if (!ok) throw Error(message); }
    function active(id) {
      const rows = grid.querySelectorAll(".grid-row.active");
      check(rows.length === 1 && rows[0].dataset.channel === id, "wrong active row");
      const rect = rows[0].getBoundingClientRect();
      check(rect.top >= grid.querySelector(".grid-time-header").getBoundingClientRect().bottom &&
        rect.bottom <= grid.getBoundingClientRect().bottom, "active row obscured");
    }
    latv.tune(last.id);
    active(last.id);
    const top = grid.scrollTop;
    window.refreshGuide();
    check(grid.scrollTop === top, "refresh lost scroll position");
    active(last.id);
    latv.tune(first.id);
    active(first.id);
    latv.toggleFav(first.id);
    latv.toggleFavFilter();
    latv.tune(last.id);
    check(!grid.querySelector(".active"), "filtered channel highlighted");
    latv.toggleFavFilter();
    latv.setSearch("no results for this string");
    latv.tune(first.id);
    check(grid.querySelector(".grid-empty"), "search lost");
    latv.setSearch("");
    active(first.id);

    const pos = latv.positionAt(first.version, window.time);
    const end = pos.startMs + pos.seg.durationMs;
    window.time = end - 1;
    window.refreshGuide();
    const row = grid.querySelector(".grid-row");
    window.time = end;
    latv.tune(last.id);
    check(!row.isConnected, "segment boundary missed");
    active(last.id);
  });
  await page.close();
  return result.reused;
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    console.log("Chromium", browser.version());
    const results = [];
    for (const [copies, rate] of [[1, 1], [1, 6], [10, 1]]) results.push(await run(browser, copies, rate));
    assert(results.every(Boolean), "tuning replaced guide rows");
  } finally {
    await browser.close();
  }
})().catch((err) => { console.error(err); process.exitCode = 1; });
