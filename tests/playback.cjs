// Optional offline Chromium check. Run from a baked checkout with Playwright
// available: node tests/playback.cjs. Set CHROMIUM for a system browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

// A short silent WAV exercises the real media element without a video download.
function silence() {
  const bytes = 8000 * 15;
  const wav = Buffer.alloc(44 + bytes, 128);
  wav.write("RIFF");
  wav.writeUInt32LE(bytes + 36, 4);
  wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(8000, 24);
  wav.writeUInt32LE(8000, 28);
  wav.writeUInt16LE(1, 32);
  wav.writeUInt16LE(8, 34);
  wav.write("data", 36);
  wav.writeUInt32LE(bytes, 40);
  return wav;
}

async function check(browser) {
  const page = await browser.newPage({ reducedMotion: "reduce" });
  const lineup = JSON.parse(fs.readFileSync("data/lineup.json"));
  lineup.channels = lineup.channels.slice(0, 3);
  const now = Date.parse("2026-12-26T12:00:00Z");
  for (const ch of lineup.channels) ch.versions[0].epochMs = now - 1000;
  let drop = true, recover = false, release, stalled;
  const delayed = new Promise(resolve => { release = resolve; });
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.hostname === "archive.org" && url.pathname.startsWith("/download/")) {
      const success = () => {
        // Range support makes Chromium perform real seeks.
        const wav = silence();
        const offset = Number(/^bytes=(\d+)/.exec(route.request().headers().range)?.[1] || 0);
        return route.fulfill({
          status: 206, body: wav.subarray(offset), contentType: "audio/wav",
          headers: { "Accept-Ranges": "bytes", "Content-Range": `bytes ${offset}-${wav.length - 1}/${wav.length}` },
        });
      };
      if (url.pathname.endsWith("/replacement.mp4")) return delayed.then(success);
      return drop ? route.abort("connectionreset") : success();
    }
    if (recover && url.hostname === "archive.org" && url.pathname.startsWith("/metadata/")) {
      if (stalled) await stalled;
      return route.fulfill({ json: { files: [{ name: "replacement.mp4", length: 15 }] } });
    }
    if (url.hostname !== "playback.test") return route.abort();
    if (url.pathname === "/data/lineup.json") return route.fulfill({ json: lineup });
    if (url.searchParams.has("_clock")) return route.fulfill({ status: 204 });
    const path = /^\/(assets|data)\//.test(url.pathname) ? "." + url.pathname
      : "client" + (url.pathname === "/" ? "/index.html" : url.pathname);
    return fs.existsSync(path) ? route.fulfill({ path }) : route.abort();
  });
  await page.addInitScript(time => {
    window.wall = time;
    Date.now = () => window.wall;
    const play = HTMLMediaElement.prototype.play;
    window.plays = 0;
    HTMLMediaElement.prototype.play = function () {
      if (this.id === "video") window.plays++;
      return play.call(this);
    };
  }, now);
  await page.goto("http://playback.test/?debug");
  await page.waitForFunction(() => window.latv);
  for (let i = 0; i < 30; i++) {
    await page.evaluate(i => i ? latv.tune(latv.tuned.id) : latv.togglePlay(), i);
    await page.waitForFunction(() => document.querySelector("#video").error);
  }
  const cdp = await page.context().newCDPSession(page);
  const { result } = await cdp.send("Runtime.evaluate", { expression: 'document.querySelector("#video")' });
  const { listeners } = await cdp.send("DOMDebugger.getEventListeners", { objectId: result.objectId });
  const pending = listeners.filter(e => ["loadedmetadata", "playing"].includes(e.type)).length;
  drop = false;
  await page.evaluate(() => latv.tune(latv.tuned.id));
  await page.waitForFunction(() => !video.paused && video.readyState >= 2);
  const plays = await page.evaluate(() => window.plays);
  console.log({ drops: 30, pending, plays });
  assert.equal(plays, 1);
  assert.ok(pending <= 2);

  // Pause while a replacement file is still in flight, then resume once.
  drop = recover = true;
  const request = page.waitForRequest("**/replacement.mp4");
  await page.evaluate(() => latv.tune(latv.channels[1].id));
  await request;
  await page.evaluate(() => latv.togglePlay());
  release();
  await page.waitForFunction(() => video.readyState >= 1);
  assert.deepEqual(await page.evaluate(() => [video.paused, window.plays]), [true, 1]);
  await page.evaluate(() => latv.togglePlay());
  await page.waitForFunction(() => !video.paused && video.readyState >= 2 && tuning.hidden);
  assert.equal(await page.evaluate(() => window.plays), 2);

  // Cancel a pending lookup by changing channels while paused. Coming back
  // should still allow the replacement lookup for that file.
  let unblock;
  stalled = new Promise(resolve => { unblock = resolve; });
  const lookup = page.waitForRequest("**/metadata/*");
  await page.evaluate(() => latv.tune(latv.channels[2].id));
  await lookup;
  await page.evaluate(() => { latv.togglePlay(); latv.tune(latv.channels[0].id); });
  assert.equal(await page.evaluate(() => tuning.hidden), true);
  unblock();
  await page.evaluate(() => { latv.tune(latv.channels[2].id); latv.togglePlay(); });
  await page.waitForFunction(() => !video.paused && video.readyState >= 2 && tuning.hidden);
  assert.equal(await page.evaluate(() => window.plays), 3);

  // Fail an in-flight download while paused. Resume must start a fresh load.
  drop = false;
  let disconnect;
  const pendingDrop = new Promise(resolve => { disconnect = resolve; });
  await page.route("**/download/**", async route => {
    await pendingDrop;
    await route.abort("connectionreset");
  }, { times: 1 });
  const download = page.waitForRequest("**/download/**");
  await page.evaluate(() => { window.wall += 6000; latv.tune(latv.channels[0].id); });
  await download;
  await page.evaluate(() => latv.togglePlay());
  disconnect();
  await page.waitForFunction(() => video.error);
  assert.equal(await page.evaluate(() => latv.mode), "paused");
  await page.evaluate(() => latv.togglePlay());
  await page.waitForFunction(() => !video.paused && video.readyState >= 2 && tuning.hidden, null, { timeout: 3000 });
  assert.equal(await page.evaluate(() => window.plays), 4);

  // Seek the actual media element, holding the clock fixed across the pause.
  await page.evaluate(() => { latv.togglePlay(); latv.rewind(3); });
  await page.waitForFunction(() => !video.seeking && video.readyState >= 2);
  assert.deepEqual(await page.evaluate(() => [video.paused, video.currentTime]), [true, 4]);
  await page.evaluate(() => latv.goLive());
  await page.waitForFunction(() => !video.paused && !video.seeking && video.readyState >= 2);
  assert.ok(await page.evaluate(() => Math.abs(video.currentTime - 7) < 0.5));
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM,
    args: ["--autoplay-policy=no-user-gesture-required"] });
  try { await check(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
