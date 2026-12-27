// Offline Playwright check. Run node tests/transitions.cjs from a checkout.
// Set CHROMIUM for a system browser. Pass a local video lasting over 10 s
// as the first argument for a separate wall-clock playback measurement.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function fixture(browser, media, rate = 1) {
  const page = await browser.newPage({ reducedMotion: "reduce" });
  if (rate > 1) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Emulation.setCPUThrottlingRate", { rate });
  }
  const epochMs = media ? Date.now() : Date.parse("2026-12-26T12:00:00Z");
  if (!media) {
    await page.clock.install({ time: new Date(epochMs - 10000) });
    await page.clock.pauseAt(new Date(epochMs));
  }
  const channels = ["plain", "breaks"].map((id, i) => ({
    id, name: id, number: i + 1, versions: [{ v: 1, epochMs, manifest: id + ".json" }],
  }));
  const items = Array.from({ length: 25 }, (_, n) => ({
    title: "Test " + n, duration: media ? (n ? 90 : 2) : 11, id: String(n), mp4: "test.mp4",
  }));
  const bump = text => ({ id: text, slides: [{ text }] });
  const data = {
    "lineup.json": { channels },
    "plain.json": { items },
    "breaks.json": { items, platform: "platform.json", bumps: [bump("Channel")] },
    "platform.json": { bumps: [bump("Platform")] },
  };
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (media && url.hostname === "archive.org" && url.pathname.startsWith("/download/"))
      return route.fulfill({ path: media });
    if (url.hostname !== "guide.test") return route.abort();
    if (url.searchParams.has("_clock")) return route.fulfill({ status: 204 });
    if (url.pathname.startsWith("/data/")) {
      const json = data[url.pathname.slice(6)];
      return json ? route.fulfill({ json }) : route.abort();
    }
    if (["/", "/app.js", "/style.css"].includes(url.pathname))
      return route.fulfill({ path: url.pathname === "/" ? "client/index.html" : "client" + url.pathname });
    return route.abort();
  });
  await page.goto("http://guide.test/?debug");
  await page.waitForFunction(() => window.latv);
  await page.evaluate(epoch => {
    const player = document.querySelector("#video");
    window.switches = [];
    new MutationObserver(() => switches.push([player.dataset.item, Date.now() - epoch]))
      .observe(player, { attributes: true, attributeFilter: ["src"] });
    player.addEventListener("playing", () => {
      if (player.dataset.item === "1") window.lateMs = Date.now() - epoch - 2000;
    });
    latv.togglePlay();
  }, epochMs);
  return page;
}

async function check(browser) {
  const page = await fixture(browser);
  await page.clock.runFor(221000);
  const delays = await page.evaluate(() => switches.slice(1).map(([id, t]) => t - Number(id) * 11000));
  console.log("Source change delays (ms)", delays);
  assert.deepEqual(delays, Array(20).fill(0));

  await page.evaluate(() => latv.togglePlay());
  await page.clock.runFor(12000);
  assert.equal(await page.textContent("#infoTitle"), "Test 20");
  await page.evaluate(() => { latv.togglePlay(); latv.rewind(3); });
  await page.clock.runFor(1999);
  assert.equal(await page.textContent("#infoTitle"), "Test 19");
  await page.clock.runFor(1);
  assert.equal(await page.textContent("#infoTitle"), "Test 20");

  // The first segment ends exactly 10 s from this off-cadence retune.
  await page.evaluate(() => {
    latv.tune("breaks");
    latv.setNow(latv.tuned.version.epochMs + 1000);
  });
  await page.clock.runFor(9999);
  assert.equal(await page.textContent("#infoTitle"), "Test 0");
  await page.clock.runFor(1);
  assert.equal(await page.textContent("#infoTitle"), "STATION ID");
  for (const [delay, text] of [[3500, "Channel"], [2500, "PLEASE STAND BY"],
    [2300, "Platform"], [2500, "PLEASE STAND BY"]]) {
    await page.clock.runFor(delay);
    assert.equal(await page.textContent("#bumpText"), text);
  }
  await page.clock.runFor(2000);
  assert.equal(await page.textContent("#infoTitle"), "Test 1");
  // A late timer should jump to the current programme without replaying missed slots.
  await page.clock.runFor(2000);
  const count = await page.evaluate(() => switches.length);
  await page.clock.fastForward(47600);
  assert.equal(await page.textContent("#infoTitle"), "Test 3");
  assert.equal(await page.evaluate(() => switches.length), count + 1);
  await page.evaluate(() => latv.setMode("standby"));
  await page.clock.runFor(12000);
  assert.equal(await page.getAttribute("#video", "src"), null);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM,
    args: ["--autoplay-policy=no-user-gesture-required"] });
  try {
    if (!process.argv[2]) return await check(browser);
    await Promise.all([1, 1, 1, 6].map(async rate => {
      const page = await fixture(browser, process.argv[2], rate);
      await page.waitForFunction(() => window.lateMs !== undefined);
      console.log({ rate, playingDelayMs: await page.evaluate(() => window.lateMs) });
    }));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
