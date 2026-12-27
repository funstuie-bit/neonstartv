// node --test tests/schedule.cjs
// node --expose-gc tests/schedule.cjs --bench [copies]   (requires baked data/)
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");

// Run the client's pure schedule code without a browser, media or network.
const source = fs.readFileSync("client/app.js", "utf8");
const start = source.indexOf('"use strict"');
const end = source.indexOf("  /* ===", source.indexOf("function segmentsInWindow"));
assert(start > 0 && end > start);
const app = new Function("fetch", "location", "applySite", source.slice(start, end) + `
  return { expand, cycleOf, positionAt, segmentsInWindow, loadData, get channels() { return channels; } };
`)(async path => ({ ok: true, json: async () => JSON.parse(fs.readFileSync(path)) }),
   { search: "" }, () => {});

const bumps = [
  { id: "short", slides: [{ text: "hello" }] },
  { id: "off", active: false, slides: [] },
  { id: "long", slides: [{ text: "longer message for a different duration" }, { text: "bye" }] },
];
const version = () => ({
  v: 12, channelId: "test", epochMs: Date.parse("2026-12-31T23:59:00Z"), startIndex: 1,
  items: [20, 30, 40].map((seconds, id) => ({ id, seconds })), cycles: new Map(),
  bumps, platformBumps: bumps, audio: [{ id: "a" }], platformAudio: [{ id: "p" }],
});

// Compare the indexed lookup with walking every full expansion from the anchor.
function verify(v) {
  let startMs = v.epochMs;
  for (const lap of [...Array.from({length: 33}, (_, i) => i), -1, -2, -3, -4]) {
    if (lap === -1) startMs = v.epochMs;
    const firstIndex = lap === 0 ? v.startIndex : 0;
    const segs = app.expand(v.items.slice(firstIndex), {
      channelBumps: v.bumps, platformBumps: v.platformBumps,
      channelAudio: v.audio, platformAudio: v.platformAudio, block: v.block,
      channelId: v.channelId, seed: `${v.v}.${lap}`, firstIndex,
      cycleStartMs: lap < 0 ? 0 : startMs, seasonAtMs: lap < 0 ? v.epochMs : null,
    });
    const lengthMs = segs.reduce((a, s) => a + s.durationMs, 0);
    if (lap < 0) startMs -= lengthMs;
    assert.deepEqual(app.positionAt(v, startMs).cycle, { lap, startMs, segs, lengthMs });
    assert.equal(app.positionAt(v, startMs + lengthMs - 1).index, segs.length - 1);
    if (lap >= 0) startMs += lengthMs;
  }
  const window = app.segmentsInWindow(v, v.epochMs - 1, v.epochMs + 1);
  assert.equal(window[0].endMs, v.epochMs);
  assert.equal(window[1].seg.item.id, v.startIndex);
  assert.ok(v.cycles.size <= 8);
}

async function bench(copies) {
  const heap = () => { global.gc(); global.gc(); return process.memoryUsage().heapUsed; };
  await app.loadData();
  const versions = Array.from({length: copies}, (_, i) => app.channels.map(({version: v}) => ({
    ...v, channelId: i ? v.channelId + i : v.channelId, cycles: new Map(),
  }))).flat();
  const now = Date.parse("2026-12-26T12:00:00Z");
  const heapBefore = heap(), start = performance.now();
  for (const v of versions) app.positionAt(v, now);
  const coldMs = performance.now() - start;
  const cells = versions.reduce((n, v) =>
    n + app.segmentsInWindow(v, now - 600000, now + 10200000).length, 0);
  const retainedMiB = (heap() - heapBefore) / 2 ** 20;
  console.log({ channels: versions.length, coldMs, cells, retainedMiB,
    cycles: versions.reduce((n, v) => n + v.cycles.size, 0) });
}

if (process.argv[2] === "--bench") {
  bench(Number(process.argv[3] || 1));
} else {
  // Captured from 1a30782 before indexing. These fixed expectations also
  // catch errors in the timing and seed helpers shared by both paths.
  test("original schedule across thousands of laps and differing bumper pools", () => {
    const v = { ...version(), channelId: "test-✓",
      platformBumps: [...bumps, { id: "third", slides: [{ text: "x".repeat(80) }] }] };
    for (const [sec, ...expected] of [
      // seconds from anchor, lap, start delta ms, length ms, segment, offset s,
      // first channel/platform bumper IDs and audio offsets
      [864000, 6134, 863891240, 139090, 4, 26.115, "short", "third", 51, 59],
      [-864000, -6132, -864068710, 142245, 3, 2.51, "short", "third", 48, 38],
      [29.999, 0, 0, 99245, 0, 29.999, "short", "short", 24, 24],
      [30, 0, 0, 99245, 1, 0, "short", "short", 24, 24],
      [1454, 10, 1359080, 139090, 4, 8.63, "long", "third", 23, 18],
      [40000, 283, 39893665, 142490, 4, 20.045, "short", "long", 24, 27],
      [-600, -5, -712695, 146380, 4, 26.16, "long", "long", 49, 49],
    ]) {
      const { cycle, index, offsetSec } = app.positionAt(v, v.epochMs + sec * 1000);
      const b = cycle.segs.find(s => s.type === "bump");
      assert.deepEqual([cycle.lap, cycle.startMs - v.epochMs, cycle.lengthMs, index, offsetSec,
        b.channelBump.id, b.platformBump.id, b.channelAudio.startOffset, b.platformAudio.startOffset],
        expected, `seek to ${sec}s`);
    }
  });
  test("seeded breaks, partial first lap, rewind and cache eviction", () => verify(version()));
  test("no active bumpers", () => verify({ ...version(), bumps: [bumps[1]] }));
  test("seasonal breaks across midnight", () => verify({ ...version(),
    platformBumps: [{ ...bumps[2], date_range: ["12-30", "12-31"] }] }));
  test("blocks with stings", () => verify({ ...version(),
    block: { lengthMs: 60000, stings: [{ lengthMs: 1100 }, { lengthMs: 2500 }] } }));
  test("far seeks retain the absolute lap guard", () => {
    const v = { ...version(), bumps: [], startIndex: 0 };
    assert.equal(app.positionAt(v, v.epochMs + 1e12).cycle.lap, 100000);
    assert.equal(app.positionAt(v, v.epochMs - 1e12).cycle.lap, -100000);
    assert.equal(app.positionAt(v, v.epochMs).cycle.lap, 0);
    assert.ok(v.cycles.size <= 8);
  });
}
