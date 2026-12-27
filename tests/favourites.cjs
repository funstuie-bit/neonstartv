// Optional offline client check. From a baked checkout with Playwright available,
// run node tests/favourites.cjs. Set CHROMIUM to use a system browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

async function run(browser, copies, rate) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  const lineup = JSON.parse(fs.readFileSync("data/lineup.json"));
  const now = Date.parse("2026-12-26T12:00:00Z");
  if (copies > 1) {
    const original = lineup.channels;
    lineup.channels = Array.from({ length: copies * original.length }, (_, i) => {
      const ch = structuredClone(original[i % original.length]);
      ch.versions[0].epochMs = now - 3600000;
      ch.id += "-" + i;
      ch.number = i + 1;
      return ch;
    });
  }
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.hostname !== "guide.test") return route.abort();
    if (url.pathname === "/data/lineup.json") return route.fulfill({ json: lineup });
    if (url.searchParams.has("_clock")) return route.fulfill({ status: 204 });
    const path = /^\/(assets|data)\//.test(url.pathname) ? "." + url.pathname
      : "client" + (url.pathname === "/" ? "/index.html" : url.pathname);
    return fs.existsSync(path) ? route.fulfill({ path }) : route.abort();
  });
  await page.addInitScript(ms => { Date.now = () => ms; }, now);
  await page.goto("http://guide.test/?debug");
  await page.waitForFunction(() => window.latv);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate });
  const result = await page.evaluate(() => {
    latv.setMode("paused");
    const button = document.querySelector("#favBtn");
    const row = document.querySelector(".grid-row");
    const click = () => { button.click(); void document.body.offsetHeight; };
    click(); click();
    const start = performance.now();
    for (let i = 0; i < 30; i++) click();
    return { meanMs: (performance.now() - start) / 30, reused: row.isConnected };
  });
  console.log({ channels: lineup.channels.length, rate, ...result });
  if (copies === 1 && rate === 1) await page.evaluate(() => {
    const $ = s => document.querySelector(s);
    const check = (ok, msg) => { if (!ok) throw Error(msg); };
    const [first, second] = latv.channels.filter(c => !c.hidden);
    const star = id => $('.directory-card-fav[data-channel="' + CSS.escape(id) + '"]');
    const key = key => document.dispatchEvent(new KeyboardEvent("keydown", { key }));
    key("f");
    $('[data-nav="directory"]').click();
    check(star(first.id).getAttribute("aria-pressed") === "true", "missing favourite on open");
    const mark = star(first.id).firstChild;
    star(second.id).click();
    check(star(second.id).textContent === "★" && latv.tuned === first, "directory toggle tuned a channel");
    check(mark.isConnected, "unrelated star replaced");
    $('[data-nav="guide"]').click();
    key("F");
    check(document.querySelectorAll(".grid-row").length === 2, "wrong favourite count");
    key("f");
    check($(".grid-row").dataset.channel === second.id, "old favourite still visible");
    latv.tune(second.id);
    check($("#favBtn").getAttribute("aria-pressed") === "true", "tuned favourite missing");
    latv.setSearch("no such channel here");
    key("f");
    check($(".grid-empty") && !star(second.id), "search filter lost");
    latv.setSearch("");
    check($(".grid-empty") && star(second.id).textContent === "☆", "empty filter or directory stale");
    check(localStorage.getItem("neonstartv:favourites") === "[]", "storage stale");
  });
  await page.close();
  return result.reused;
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    const results = [];
    for (const [copies, rate] of [[1, 6], [10, 1], [1, 1]]) results.push(await run(browser, copies, rate));
    assert(results.every(Boolean), "unfiltered toggle replaced guide rows");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
