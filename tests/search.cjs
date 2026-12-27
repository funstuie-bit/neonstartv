// Optional offline client check. From a baked checkout with Playwright available,
// run node tests/search.cjs. Set CHROMIUM to use a system browser.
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
  await page.addInitScript(ms => { window.now = ms; Date.now = () => window.now; }, now);
  await page.goto("http://guide.test/?debug");
  await page.waitForFunction(() => window.latv);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate });
  const stats = await page.evaluate(() => {
    const input = document.querySelector("#channelSearch");
    const type = value => {
      input.value = value;
      input.dispatchEvent(new Event("input"));
      void document.body.offsetHeight;
    };
    const measure = () => {
      const times = [];
      for (const word of ["archive", "cartoon", "classic", "horror", "movie", "show", "the", "tv", "games"]) {
        type("");
        for (let i = 1; i <= word.length; i++) {
          const start = performance.now();
          type(word.slice(0, i));
          times.push(performance.now() - start);
        }
      }
      return times.reduce((a, b) => a + b) / times.length;
    };
    const guide = measure();
    document.querySelector('[data-nav="directory"]').click();
    return { guide, directory: measure() };
  });
  console.log({ channels: lineup.channels.length, rate, ...stats });
  if (copies === 1 && rate === 1) await page.evaluate(() => {
    const grid = document.querySelector("#tvGrid");
    const snapshot = () => [grid.innerHTML, document.querySelector(".directory-grid").innerHTML].join("");
    const compare = query => {
      latv.setSearch(query);
      const actual = snapshot();
      latv.setSearch("no matching channel whatsoever");
      latv.setSearch(query);
      if (actual !== snapshot()) throw Error("Mismatch on " + query);
    };
    latv.setSearch("");
    compare("a");
    for (const query of ["ar", "arc", "a", "", "2", "24", "zzz", ""]) compare(query);
    latv.toggleFav(latv.tuned.id);
    latv.toggleFavFilter();
    compare("a");
    latv.toggleFavFilter();
    document.querySelectorAll(".dir-pill")[1].click();
    compare("ar");
    document.querySelector(".dir-pill").click();
    latv.setSearch("");
    const next = latv.positionAt(latv.tuned.version, window.now);
    window.now = next.startMs + next.seg.durationMs - 1;
    latv.setSearch("");
    window.now++;
    compare(latv.tuned.name);
    latv.setSearch("");
    const current = grid.firstChild;
    latv.setSearch("a");
    if (!current.isConnected) throw Error("Guide rebuilt on narrow search");
  });
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    for (const [copies, rate] of [[1, 6], [10, 1], [1, 1]]) await run(browser, copies, rate);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
