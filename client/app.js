/* NEONSTAR TV: client engine.
 *
 * No stream server. Position is a pure function of a shared clock; video bytes are
 * streamed and seeked straight from archive.org. Station-ID bumpers and "block"
 * breaks are interleaved by a seeded-deterministic algorithm, so every viewer sees
 * the same thing at the same moment.
 *
 * Everything deployment-specific lives in CONFIG below. Edit it and nothing else.
 */
(() => {
  "use strict";
  const CONFIG = {
    name: "NeonStarTV",
    dataBase: "data",                                  // where lineup.json + manifests live
    audioBase: "assets/bumpers/music/",                // bumper music, relative to the page
    clockPath: "/?_clock=",                            // any host's Date header is the clock
    storagePrefix: "neonstartv:",                      // localStorage namespace
    skin: "neon",                                      // "neon" | "modern"
  };

  const $ = (s) => document.querySelector(s);
  const NS = "http://www.w3.org/2000/svg";

  const DEADBAND_MS = 2000;
  const CLOCK_TIMEOUT_MS = 2500;
  const SYNC_MS = 10_000;
  const DRIFT_MS = 1000;
  const GRID_MS = 15_000;
  const WINDOW_BACK_MS = 10 * 60_000;
  const WINDOW_FWD_MS = 170 * 60_000;

  /* ================================================================ clock */

  let offsetSec = 0, clockSynced = false;
  const nowSec = () => Date.now() / 1000 + offsetSec;
  const nowMs = () => Math.round(nowSec() * 1000);

  async function probe(index, signal, method = "HEAD") {
    try {
      const t0 = Date.now();
      const res = await fetch(`${location.origin}${CONFIG.clockPath}${t0}-${index}`, {
        method, cache: "no-store", signal,
      });
      const t1 = Date.now();
      const ms = Date.parse(res.headers.get("date"));
      if (!res.ok || !Number.isFinite(ms)) return null;
      return { rtt: t1 - t0, skewMs: ms - (t0 + (t1 - t0) / 2) };
    } catch (_) {
      return null;
    }
  }
  async function syncClock() {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), CLOCK_TIMEOUT_MS);
    try {
      const samples = await Promise.all([0, 1, 2].map((i) => probe(i, controller.signal)));
      // Some static hosts only support GET. Keep the fallback on the same deadline.
      let best = samples.filter(Boolean).sort((a, b) => a.rtt - b.rtt)[0];
      if (!best && !controller.signal.aborted) best = await probe(3, controller.signal, "GET");
      if (!best) return false;
      offsetSec = Math.abs(best.skewMs) > DEADBAND_MS ? best.skewMs / 1000 : 0;
      clockSynced = true;
      return true;
    } finally {
      clearTimeout(timer);
    }
  }

  /* ============================================================ logomarks */
  // pixel-logomark renderer: channel art arrives as `rows` (a square grid of chars),
  // coloured from the channel's own hue
  const KG = { k: "#0b0f26", n: "#2a3580", s: "#8899cc", p: "#e8eaf0", g: "#ffd740" };
  const PAL = { shade: { hueToward: 255, hueStep: 14, satMul: 1.1, valueMul: .6 },
                light: { hueToward: 50,  hueStep: 10, satMul: .6,  valueLift: .6 } };
  const FALLBACK = "#666666";

  function rgb2hsv(hex) {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
    let h = 0;
    if (d) {
      if (mx === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
      else if (mx === g) h = ((b - r) / d + 2) / 6;
      else h = ((r - g) / d + 4) / 6;
    }
    return [h * 360, d ? (d / mx) * 100 : 0, mx * 100];
  }
  function hsv2hex(h, s, v) {
    s /= 100; v /= 100;
    const c = (i) => Math.round(255 * (v - v * s * Math.max(0, Math.min((i + h / 60) % 6, 4 - ((i + h / 60) % 6), 1))))
      .toString(16).padStart(2, "0");
    return `#${c(5)}${c(3)}${c(1)}`;
  }
  function hueToward(h, toward, step) {
    const d = (toward - h + 540) % 360 - 180;
    return (h + Math.sign(d) * Math.min(step, Math.abs(d)) + 360) % 360;
  }
  function palette(color) {
    const base = /^#[0-9a-f]{6}$/i.test(color || "") ? color.toLowerCase() : FALLBACK;
    const [h, s, v] = rgb2hsv(base);
    const { shade, light } = PAL;
    return Object.assign({}, KG, {
      c: base,
      d: hsv2hex(hueToward(h, shade.hueToward, shade.hueStep), Math.min(100, s * shade.satMul), v * shade.valueMul),
      l: hsv2hex(hueToward(h, light.hueToward, light.hueStep), s * light.satMul, v + (100 - v) * light.valueLift),
    });
  }
  function pixelRuns(rows) {
    const out = [], open = new Map();
    for (let y = 0; y < rows.length; y++) {
      const line = rows[y], seen = new Set();
      for (let x = 0; x < line.length;) {
        const ch = line[x];
        let end = x + 1;
        while (end < line.length && line[end] === ch) end++;
        if (ch !== ".") {
          const key = `${x}:${end - x}:${ch}`;
          const prev = open.get(key);
          if (prev && prev.y + prev.h === y) prev.h++;
          else { const box = { x, y, w: end - x, h: 1, t: ch }; out.push(box); open.set(key, box); }
          seen.add(key);
        }
        x = end;
      }
      for (const k of [...open.keys()]) if (!seen.has(k)) open.delete(k);
    }
    return out;
  }
  function logomarkSVG(lm, color, size) {
    if (!lm || lm.type !== "pixel" || !Array.isArray(lm.rows) || !lm.rows.length) return null;
    const rows = lm.rows, n = rows.length;
    if (!rows.every((r) => typeof r === "string" && r.length === n)) return null;
    const px = n * Math.max(1, Math.floor(size / n));
    const pal = palette(color);
    const groups = new Map();
    for (const box of pixelRuns(rows)) {
      const fill = pal[box.t] || pal.p;
      if (!groups.has(fill)) groups.set(fill, []);
      groups.get(fill).push(box);
    }
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("width", px); svg.setAttribute("height", px);
    svg.setAttribute("viewBox", `0 0 ${n} ${n}`);
    svg.setAttribute("shape-rendering", "crispEdges");
    svg.setAttribute("class", "grid-channel-logomark");
    for (const [fill, boxes] of groups) {
      const g = document.createElementNS(NS, "g");
      g.setAttribute("fill", fill);
      for (const b of boxes) {
        const r = document.createElementNS(NS, "rect");
        r.setAttribute("x", b.x); r.setAttribute("y", b.y);
        r.setAttribute("width", b.w); r.setAttribute("height", b.h);
        g.appendChild(r);
      }
      svg.appendChild(g);
    }
    return svg;
  }

  /* ==================================================== bump/break algo */
  // seeded, deterministic: same breakIndex + seed => same bumper everywhere
  const hash32 = (str, h = 0) => { for (let i = 0; i < str.length; i++) h = ((h << 5) - h + str.charCodeAt(i)) | 0; return h; };
  const mulberry = (seed) => {
    let t = seed | 0;
    return () => {
      t = (t + 0x6D2B79F5) | 0;
      let n = Math.imul(t ^ (t >>> 15), 1 | t);
      n ^= n + Math.imul(n ^ (n >>> 7), 61 | n);
      return ((n ^ (n >>> 14)) >>> 0) / 4294967296;
    };
  };

  const SLIDE_MIN = 2500, SLIDE_BASE = 1500, SLIDE_PER_CHAR = 55;
  const INTRO_MS = 3500, BLACK_MS = 1000, GAP_MS = 1000, MID_MS = 300, CARD_MS = 10000;
  // A channel loops every cycle, so elapsed time can cover thousands of laps (a
  // three-item channel seeded in January is ~6,300 laps by November). The guard
  // only exists to stop a zero-length schedule looping forever.
  const CYCLE_GUARD = 100_000;
  const slideMs = (text) => Math.max(SLIDE_MIN, SLIDE_BASE + String(text).length * SLIDE_PER_CHAR);
  const slidesMs = (slides) => (slides || []).reduce((a, s) => a + slideMs(s.text), 0);
  const videoMs = (it) => it.seconds * 1000;
  const bumpMs = (channelMs, platformMs) =>
    INTRO_MS + channelMs + BLACK_MS + GAP_MS + MID_MS + platformMs + GAP_MS + BLACK_MS;
  const PLATFORM_ID = "neonstar";
  const lapSeed = (v, lap) => `${v.v}.${lap}`;
  const breakHash = (id, i, prefix = "") => hash32(`${id}-break-${i}-${prefix}`);
  const drawBump = (pool, prefixHash, suffix) =>
    pool[Math.floor(mulberry(hash32(suffix, prefixHash))() * pool.length)];

  function inDateRange(range, t) {
    if (!Array.isArray(range) || range.length !== 2) return false;
    const [a, b] = range;
    if (/^\d{4}-/.test(a)) return t >= Date.parse(`${a}T00:00:00Z`) && t <= Date.parse(`${b}T23:59:59.999Z`);
    const key = (s) => { const [m, d] = s.split("-").map(Number); return m * 100 + d; };
    const dt = new Date(t), day = (dt.getUTCMonth() + 1) * 100 + dt.getUTCDate();
    const lo = key(a), hi = key(b);
    return lo <= hi ? day >= lo && day <= hi : day >= lo || day <= hi;
  }
  function classify(bumps) {
    const live = (bumps || []).filter((b) => b.active !== false);
    return { live, yearRound: live.filter((b) => !b.date_range), seasonal: live.filter((b) => b.date_range) };
  }
  function pickBump(bumps, breakIndex, channelId, seed, seasonMs) {
    if (!bumps || !bumps.length) return null;
    const { live, yearRound, seasonal } = classify(bumps);
    const pool = seasonal.some((b) => inDateRange(b.date_range, seasonMs))
      ? live.filter((b) => !b.date_range || inDateRange(b.date_range, seasonMs))
      : yearRound;
    if (!pool.length) return null;
    return drawBump(pool, breakHash(channelId, breakIndex), String(seed));
  }
  function pickAudio(audio, bumpId, breakIndex, seed) {
    if (!audio || !audio.length) return null;
    const r = mulberry(hash32(`${bumpId}-audio-${breakIndex}-${seed}`));
    return Object.assign({}, audio[Math.floor(r() * audio.length)], { startOffset: Math.floor(r() * 60) });
  }
  function pickSting(stings, breakIndex, channelId, seed) {
    if (!stings || !stings.length) return null;
    const r = mulberry(hash32(`${channelId}-card-${breakIndex}-${seed}`));
    return stings[Math.floor(r() * stings.length)];
  }

  // expand a list of programmes into a timeline of segments (video / bump / up-next)
  function expand(items, ctx) {
    const { channelBumps, platformBumps, channelAudio, platformAudio, channelId, seed, block, firstIndex, cycleStartMs, seasonAtMs } = ctx;
    const plain = () => items.map((it) => ({ type: "video", item: it, durationMs: videoMs(it) }));
    if (!channelBumps || !channelBumps.length || !platformBumps || !platformBumps.length) return plain();

    const out = [];
    let cursor = cycleStartMs || 0, sinceBlock = 0, cardIndex = 0;
    items.forEach((it, g) => {
      const breakIndex = firstIndex + g;
      const videoDuration = videoMs(it);
      out.push({ type: "video", item: it, durationMs: videoDuration });
      cursor += videoDuration;
      sinceBlock += videoDuration;
      if (block && g < items.length - 1 && sinceBlock < block.lengthMs) {
        const sting = pickSting(block.stings, breakIndex, channelId, seed);
        const dur = sting ? sting.lengthMs : block.cardMs;
        out.push({ type: "up-next", breakIndex, cardIndex: cardIndex++, sting, durationMs: dur });
        cursor += dur; sinceBlock += dur;
        return;
      }
      sinceBlock = 0;
      const season = seasonAtMs == null ? cursor : seasonAtMs;
      const cb = pickBump(channelBumps, breakIndex, channelId, seed, season);
      const pb = pickBump(platformBumps, breakIndex, PLATFORM_ID, seed, season);
      if (cb && pb) {
        const dur = bumpMs(slidesMs(cb.slides), slidesMs(pb.slides));
        out.push({
          type: "bump", breakIndex,
          channelBump: cb, platformBump: pb,
          channelAudio: pickAudio(channelAudio || [], cb.id, breakIndex, seed),
          platformAudio: pickAudio(platformAudio || [], pb.id, breakIndex, seed),
          durationMs: dur,
        });
        cursor += dur;
      }
    });
    return out;
  }

  /* ============================================================= schedule */

  let audioBase = CONFIG.audioBase;
  let channels = [];
  let channelTagMap = {};
  let tuned = null;
  let lastChannelId = null;
  let lastPos = null;
  let searchQuery = "";
  let dirFamily = "all";

  const itemSeconds = (it) =>
    Number.isInteger(it.outS) && it.outS > 0 && it.outS < it.duration ? it.outS : it.duration;

  async function fetchDataJson(path, retry = false) {
    try {
      const res = await fetch(`${CONFIG.dataBase}/${path}`, { cache: "no-cache" });
      if (!res.ok) return retry && res.status >= 500 ? fetchDataJson(path) : null;
      return await res.json();
    } catch (_) {
      // A dropped connection or truncated JSON can lose the entire packed guide.
      return retry ? fetchDataJson(path) : null;
    }
  }

  function ensureDetails(ch) {
    if (!ch || !ch.version || ch.version.detailsLoaded || !ch.version.detailsPath) return Promise.resolve();
    if (ch.version.detailsPromise) return ch.version.detailsPromise;
    ch.version.detailsPromise = fetchDataJson(ch.version.detailsPath).then((details) => {
      ch.version.detailsLoaded = true;
      const detailItems = details && Array.isArray(details.items) ? details.items : [];
      ch.version.items.forEach((it, idx) => { it.detail = detailItems[idx] || null; });
      if (tuned && tuned.id === ch.id) renderInfo(positionAt(ch.version, contentMs()));
    });
    return ch.version.detailsPromise;
  }

  async function loadData() {
    const lineup = await fetchDataJson("lineup.json", true);
    if (!lineup || !Array.isArray(lineup.channels)) return;
    if (typeof lineup.audioBase === "string" && lineup.audioBase) audioBase = lineup.audioBase;
    const debug = /(^|&)debug(=|&|$)/.test(location.search.replace(/^\?/, ""));

    // make dist packs active documents by path. Older builds fetch them separately.
    const startup = lineup.startup || {};
    const load = (path) => startup[path] ?? fetchDataJson(path);
    const playable = (manifest) => Array.isArray(manifest?.items) && manifest.items.length > 0;
    const [siteDoc, manifests] = await Promise.all([
      load("site.json"),
      Promise.all(lineup.channels.map((ch) => {
        const ptr = ch.versions && ch.versions[0];
        if (!ptr || !ptr.manifest) return null;
        const packed = startup[ptr.manifest];
        return playable(packed) ? packed : fetchDataJson(ptr.manifest);
      })),
    ]);
    applySite(siteDoc);

    const platformPaths = [...new Set(manifests.map((m) => m && m.platform).filter(Boolean))];
    const platformDocs = await Promise.all(platformPaths.map(load));
    const platformCache = new Map();
    platformPaths.forEach((p, idx) => platformCache.set(p, platformDocs[idx]));

    const out = [];
    for (let i = 0; i < lineup.channels.length; i++) {
      const ch = lineup.channels[i];
      const ptr = ch.versions && ch.versions[0];
      const manifest = manifests[i];
      if (!ptr || !playable(manifest)) continue;
      const items = manifest.items.map((it) => ({
        ...it, seconds: itemSeconds(it), detail: null,
      }));
      const platform = manifest.platform ? platformCache.get(manifest.platform) : null;
      out.push({
        id: ch.id, num: Number.isInteger(ch.number) ? ch.number : i + 1,
        name: ch.name, emoji: ch.emoji || "", color: ch.color || null,
        description: ch.description || "", family: ch.family || null, logomark: ch.logomark || null,
        stats: ch.stats || {}, audioOverlay: !!ch.audioOverlay,
        hidden: !!ch.debugOnly && !debug,
        version: {
          v: ptr.v, items, startIndex: ptr.startIndex || 0, channelId: ch.id,
          epochMs: ptr.epochMs, effectiveAtMs: ptr.effectiveAtMs ?? ptr.epochMs,
          detailsPath: ptr.details || null, detailsLoaded: false, detailsPromise: null,
          bumps: manifest.bumps || [], audio: manifest.audio || [],
          block: manifest.block || null,
          platformBumps: (platform && platform.bumps) || [],
          platformAudio: (platform && platform.audio) || [],
          cycles: new Map(),
        },
      });
    }
    channels = out;
    channelTagMap = {};
    channels.forEach((c, i) => { channelTagMap[c.name.toLowerCase()] = i + 1; channelTagMap[c.id] = i + 1; });
    channelTagMap.rewind = null;
  }

  function expandLap(v, lap, startMs) {
    const firstIndex = lap === 0 ? v.startIndex : 0;
    return expand(firstIndex ? v.items.slice(firstIndex) : v.items, {
      channelBumps: v.bumps, platformBumps: v.platformBumps,
      channelAudio: v.audio, platformAudio: v.platformAudio,
      channelId: v.channelId, seed: lapSeed(v, lap), block: v.block,
      firstIndex, cycleStartMs: startMs, seasonAtMs: lap < 0 ? v.epochMs : null,
    });
  }

  const durationMs = (segs) => segs.reduce((a, s) => a + s.durationMs, 0);

  // Ordinary laps differ only in the slides picked for each break. Hash the
  // fixed part of each seed once, then finish it with the lap number. This
  // gives the same first draw as pickBump without building historical segments.
  function lapTimer(v) {
    const ch = classify(v.bumps), platform = classify(v.platformBumps);
    if (v.block || ch.seasonal.length || platform.seasonal.length) {
      return (lap, start) => durationMs(expandLap(v, lap, start));
    }
    const totalVideoMs = v.items.reduce((sum, it) => sum + videoMs(it), 0);
    if (!ch.live.length || !platform.live.length) return () => totalVideoMs;
    const prefix = lapSeed(v, "");
    const breaks = v.items.map((_, i) => ({
      channel: breakHash(v.channelId, i, prefix),
      platform: breakHash(PLATFORM_ID, i, prefix),
    }));
    const channelMs = ch.live.map((b) => slidesMs(b.slides));
    const platformMs = platform.live.map((b) => slidesMs(b.slides));
    return (lap) => {
      const suffix = String(lap);
      let ms = totalVideoMs;
      for (const b of breaks) {
        ms += bumpMs(drawBump(channelMs, b.channel, suffix), drawBump(platformMs, b.platform, suffix));
      }
      return ms;
    };
  }

  // Only keep timestamps for past laps. Negative laps use the epoch's season,
  // so their duration can be computed before we know their start.
  function startOf(v, lap) {
    const starts = lap < 0 ? (v.backward ||= [v.epochMs]) : (v.forward ||= [v.epochMs]);
    while (starts.length <= Math.abs(lap)) {
      const i = lap < 0 ? -starts.length : starts.length - 1;
      const edge = starts[starts.length - 1];
      v.lapTimer ||= lapTimer(v);
      const ms = i === 0 && v.startIndex
        ? durationMs(expandLap(v, i, edge))
        : v.lapTimer(i, edge);
      starts.push(lap < 0 ? edge - ms : edge + ms);
    }
    return starts[Math.abs(lap)];
  }

  function cycleOf(v, lap) {
    if (v.cycles.has(lap)) return v.cycles.get(lap);
    const startMs = startOf(v, lap);
    const segs = expandLap(v, lap, startMs);
    const c = { lap, startMs, segs, lengthMs: durationMs(segs) };
    // One current lap, six upcoming programmes and a lap for the guide lookback.
    if (v.cycles.size >= 8) v.cycles.delete(v.cycles.keys().next().value);
    v.cycles.set(lap, c);
    return c;
  }

  function cycleAt(v, t) {
    let lap = v.lastLap || 0;
    while (lap < CYCLE_GUARD && t >= startOf(v, lap + 1)) lap++;
    while (lap > -CYCLE_GUARD && t < startOf(v, lap)) lap--;
    v.lastLap = lap;
    return cycleOf(v, lap);
  }

  function positionAt(v, t) {
    const c = cycleAt(v, t);
    let acc = c.startMs;
    for (let i = 0; i < c.segs.length; i++) {
      const s = c.segs[i];
      if (t >= acc && t < acc + s.durationMs) {
        return { seg: s, index: i, cycle: c, startMs: acc,
                 offsetSec: (t - acc) / 1000, remainingSec: (acc + s.durationMs - t) / 1000 };
      }
      acc += s.durationMs;
    }
    return { seg: c.segs[0], index: 0, cycle: c, startMs: c.startMs, offsetSec: 0, remainingSec: c.segs[0].durationMs / 1000 };
  }

  function nextVideoAfter(cycle, index) {
    for (let i = index + 1; i < cycle.segs.length; i++) if (cycle.segs[i].type === "video") return cycle.segs[i].item;
    const nxt = cycleOf(tuned.version, cycle.lap + 1);
    return (nxt.segs.find((s) => s.type === "video") || {}).item || null;
  }

  function upcomingVideos(pos, n = 6) {
    const out = [];
    let cyc = pos.cycle, i = pos.index + 1, start = pos.startMs + pos.seg.durationMs;
    let guard = 0;
    while (out.length < n && guard++ < 500) {
      if (i >= cyc.segs.length) { cyc = cycleOf(tuned.version, cyc.lap + 1); i = 0; start = cyc.startMs; }
      const s = cyc.segs[i];
      if (s.type === "video") out.push({ item: s.item, startMs: start });
      start += s.durationMs; i++;
    }
    return out;
  }

  // every segment intersecting [from, to)
  function segmentsInWindow(v, from, to, max = 120) {
    let cyc = cycleAt(v, from);
    let i = 0, acc = cyc.startMs;
    while (i < cyc.segs.length && acc + cyc.segs[i].durationMs <= from) { acc += cyc.segs[i].durationMs; i++; }
    const out = [];
    let start = acc, guard = 0;
    while (start < to && out.length < max && guard++ < 5000) {
      if (i >= cyc.segs.length) { cyc = cycleOf(v, cyc.lap + 1); i = 0; start = cyc.startMs; }
      const s = cyc.segs[i];
      out.push({ seg: s, startMs: start, endMs: start + s.durationMs });
      start += s.durationMs; i++;
    }
    return out;
  }

  /* =============================================================== format */

  const pad2 = (n) => String(n).padStart(2, "0");
  const mmss = (s) => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${pad2(s % 60)}`; };
  const hms = (s) => {
    s = Math.max(0, Math.floor(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h ? `${h}:${pad2(m)}:${pad2(s % 60)}` : `${m}:${pad2(s % 60)}`;
  };
  const clock12 = (ms) => {
    const d = new Date(ms); let h = d.getHours() % 12; if (!h) h = 12;
    return `${h}:${pad2(d.getMinutes())} ${d.getHours() < 12 ? "AM" : "PM"}`;
  };
  const chLabel = (n) => `CH ${pad2(n)}`;
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // "[channel name]" tags inside bump copy are substituted with the channel name
  function bumpTextHTML(text) {
    const re = /\[([^\]]+)\]/g;
    let out = "", last = 0, m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) out += esc(text.slice(last, m.index));
      const label = m[1], num = channelTagMap[label.toLowerCase()];
      if (num !== undefined) {
        out += `<span class="bump-channel-tag">${num != null ? `<span class="bump-channel-tag-num">CH ${num}</span>` : ""}${esc(label.toLowerCase())}</span>`;
      } else {
        out += esc(`[${label}]`);
      }
      last = re.lastIndex;
    }
    if (last < text.length) out += esc(text.slice(last));
    return out;
  }

  /* ================================================================ audio */

  const audioA = new Audio(), audioB = new Audio();
  audioA.preload = audioB.preload = "none";
  let audioToken = 0;
  let activeAudioKey = null;
  let audioMuted = false;
  let audioVolume = 1;
  try {
    const savedVol = parseFloat(localStorage.getItem(CONFIG.storagePrefix + "volume"));
    if (Number.isFinite(savedVol) && savedVol >= 0 && savedVol <= 1) audioVolume = savedVol;
    audioMuted = localStorage.getItem(CONFIG.storagePrefix + "muted") === "1";
  } catch (_) {}

  function audioUrl(track) {
    const file = track && (track.filename || track.track);
    return file ? audioBase + encodeURIComponent(file) : null;
  }
  function stopAudio() { audioToken++; activeAudioKey = null; audioA.pause(); audioB.pause(); }

  function syncAudioLevels() {
    const v = $("#video");
    for (const el of [v, audioA, audioB]) {
      if (!el) continue;
      el.muted = audioMuted;
      el.volume = audioVolume;
    }
    const muteBtn = $("#muteBtn");
    if (muteBtn) {
      const silent = audioMuted || audioVolume === 0;
      muteBtn.setAttribute("aria-pressed", String(silent));
      muteBtn.classList.toggle("on", silent);
      muteBtn.textContent = silent ? "MUTE" : "VOL";
    }
    const range = $("#volRange");
    if (range) range.value = String(audioMuted ? 0 : audioVolume);
  }

  function setVolume(level) {
    const clamped = Math.max(0, Math.min(1, Number(level)));
    if (!Number.isFinite(clamped)) return;
    audioVolume = clamped;
    audioMuted = clamped === 0;
    try {
      localStorage.setItem(CONFIG.storagePrefix + "volume", String(audioVolume));
      localStorage.setItem(CONFIG.storagePrefix + "muted", audioMuted ? "1" : "0");
    } catch (_) {}
    syncAudioLevels();
  }

  function setMuted(muted) {
    audioMuted = !!muted;
    if (!audioMuted && audioVolume === 0) audioVolume = 0.7;
    try {
      localStorage.setItem(CONFIG.storagePrefix + "muted", audioMuted ? "1" : "0");
      localStorage.setItem(CONFIG.storagePrefix + "volume", String(audioVolume));
    } catch (_) {}
    syncAudioLevels();
  }

  function playTrack(el, track, fromSec, forMs) {
    const url = audioUrl(track);
    if (!url) return;
    const token = audioToken;
    el.src = url;
    el.muted = audioMuted;
    el.volume = audioVolume;
    el.loop = true;
    const onMeta = () => {
      if (token !== audioToken) return;
      try { el.currentTime = Math.max(0, fromSec || 0); } catch (_) {}
      el.play().catch(() => {});
      const d = el.duration;
      if (Number.isFinite(d) && d > 0 && forMs > d * 1000) el.loop = true;
      setTimeout(() => { if (token === audioToken) el.pause(); }, Math.max(250, forMs));
    };
    el.addEventListener("loadedmetadata", onMeta, { once: true });
    el.load();
  }

  // phase model of a bump break (hold + slide time + sting + pad)
  function bumpPhase(seg, tMs) {
    const chDur = slidesMs(seg.channelBump.slides);
    const gapStart = INTRO_MS + chDur;
    const platStart = gapStart + BLACK_MS + GAP_MS + MID_MS;
    if (tMs < INTRO_MS) return { phase: "intro", endMs: INTRO_MS };
    if (tMs < gapStart) {
      let a = INTRO_MS;
      for (const s of seg.channelBump.slides) {
        const d = slideMs(s.text);
        if (tMs < a + d) return { phase: "channel", text: s.text, endMs: a + d, progress: (tMs - a) / d };
        a += d;
      }
    }
    if (tMs < platStart) return { phase: "black", endMs: platStart };
    let a = platStart;
    for (const s of seg.platformBump.slides) {
      const d = slideMs(s.text);
      if (tMs < a + d) return { phase: "platform", text: s.text, endMs: a + d, progress: (tMs - a) / d };
      a += d;
    }
    return { phase: "tail", endMs: seg.durationMs };
  }

  function renderBreak(seg, pos, ph) {
    const card = $("#bumpCard"), upCard = $("#upNextCard");
    if (!seg) { card.hidden = true; upCard.hidden = true; return; }
    if (seg.type === "bump") {
      upCard.hidden = true; card.hidden = false;
      const text = $("#bumpText"), credit = $("#bumpCredit");
      if (ph.phase === "intro" || ph.phase === "black" || ph.phase === "tail") {
        text.innerHTML = "PLEASE STAND BY";
        text.classList.toggle("bump-text--standby", true);
        credit.hidden = true;
      } else {
        text.innerHTML = bumpTextHTML(ph.text);
        text.classList.toggle("bump-text--standby", false);
        const track = ph.phase === "channel"
          ? (seg.channelAudio || seg.platformAudio)
          : (ph.phase === "platform" ? seg.platformAudio : null);
        credit.hidden = !track;
        if (track) credit.textContent = `♫ "${track.title || track.filename || "untitled"}"${track.artist ? ` - ${track.artist}` : ""}${track.license ? ` · CC ${String(track.license).toUpperCase()} 4.0 · clip used` : ""}`;
      }
      card.style.background = ph.phase === "channel" || ph.phase === "platform" ? "#000" : "";
      card.style.color = ph.phase === "channel" || ph.phase === "platform" ? (tuned.color || "") : "";
    } else {
      card.hidden = true; upCard.hidden = false;
      const nx = nextVideoAfter(pos.cycle, pos.index);
      $("#upNextTitle").textContent = nx ? nx.title + (nx.year ? ` (${nx.year})` : "") : "";
      $("#upNextChannel").textContent = tuned ? `${chLabel(tuned.num)} · ${tuned.name}` : "";
    }
  }

  function audioForSegment(seg, ph) {
    if (seg.type === "up-next" && seg.sting) {
      const key = `${tuned ? tuned.id : ""}:up:${seg.breakIndex}`;
      if (activeAudioKey === key) return;
      activeAudioKey = key;
      playTrack(audioA, seg.sting, (seg.sting.startMs || 0) / 1000, seg.sting.lengthMs || 4000);
      return;
    }
    if (seg.type !== "bump") return stopAudio();
    const channelTrack = seg.channelAudio || seg.platformAudio;
    const key = `${tuned ? tuned.id : ""}:bump:${seg.breakIndex}:${ph.phase}`;
    if (activeAudioKey === key) return;
    if (activeAudioKey) stopAudio();
    if (ph.phase === "channel" && channelTrack) {
      activeAudioKey = key;
      playTrack(audioA, channelTrack, channelTrack.startOffset || 0, seg.durationMs);
    } else if (ph.phase === "platform" && seg.platformAudio) {
      activeAudioKey = key;
      playTrack(audioB, seg.platformAudio, seg.platformAudio.startOffset || 0, seg.durationMs);
    }
  }

  /* =============================================================== player */

  const video = $("#video");
  let mode = "standby";             // standby | playing | paused
  let currentLoad = null;
  let tuningTimer = null;
  // DVR: everything renders from the content clock, which is the shared clock plus
  // an offset. Rewinding makes the offset negative; LIVE sets it back to zero.
  let shiftMs = 0;
  let heldAtMs = null;              // content time frozen while paused
  const contentMs = () => (mode === "paused" && heldAtMs != null ? heldAtMs : nowMs() + shiftMs);

  const fileUrl = (it) => {
    const name = it.mp4 || it.file;
    return name ? `https://archive.org/download/${encodeURIComponent(it.id)}/${encodeURIComponent(name)}` : null;
  };

  function showTuning(on) {
    const slate = $("#tuning");
    if (!slate) return;
    if (on) { slate.hidden = false; $("#tuningCh").textContent = tuned ? chLabel(tuned.num) : "CH 00"; }
    else slate.hidden = true;
  }

  // A baked file can vanish or rename on archive.org after a bake. On error we
  // try one live metadata lookup to re-resolve a playable MP4/M4V; if the item
  // is genuinely gone, the tuning slate stays up with a quick NEXT CHANNEL button.
  const recoveryTried = new Set();

  function pickArchiveVideo(files) {
    const list = [];
    for (const f of files || []) {
      if (!f || typeof f !== "object") continue;
      const name = String(f.name || "");
      const lower = name.toLowerCase();
      if (!lower.endsWith(".mp4") && !lower.endsWith(".m4v")) continue;
      const len = parseFloat(f.length);
      if (!Number.isFinite(len) || len <= 0) continue;
      const fmt = String(f.format || "").toLowerCase();
      const isMp4 = lower.endsWith(".mp4");
      const preferred = fmt.includes("h.264") || fmt.includes("mpeg4");
      const tier = isMp4 && preferred ? 0 : !isMp4 && preferred ? 1 : isMp4 ? 2 : 3;
      list.push({ name, tier });
    }
    list.sort((a, b) => a.tier - b.tier);
    return list.length ? list[0].name : null;
  }

  function slateNote(text, showNext = false) {
    const note = $("#tuningNote");
    if (note) {
      note.textContent = text || "";
      note.hidden = !text;
    }
    const nextBtn = $("#tuningNext");
    if (nextBtn) nextBtn.hidden = !showNext;
  }

  function clearLoad() {
    if (!currentLoad) return;
    currentLoad.controller.abort();
    currentLoad = null;
    clearTimeout(tuningTimer);
    showTuning(false);
  }

  function loadVideo(item) {
    clearLoad();
    currentLoad = { item, controller: new AbortController() };
    video.dataset.item = item.id;
    video.src = fileUrl(item);
    video.load();
    showTuning(true);
  }

  // Failed and superseded loads may never fire either event. Listen once for
  // the lifetime of the player, and read the current position when it arrives.
  video.addEventListener("loadedmetadata", () => {
    if (!currentLoad || video.readyState < 1) return;
    const pos = positionAt(tuned.version, contentMs());
    if (pos.seg.item !== currentLoad.item) return;
    try { video.currentTime = pos.offsetSec; } catch (_) {}
    if (mode === "playing") video.play().catch(() => {});
    else showTuning(false);
  });
  video.addEventListener("playing", () => {
    if (!currentLoad || mode !== "playing" || video.paused) return;
    clearTimeout(tuningTimer);
    slateNote("");
    showTuning(false);
  });

  async function tryRecoverMedia(ch, { item: it, controller }) {
    const { signal } = controller;
    const attemptKey = `${ch.id}/${it.id}/${it.mp4 || it.file || ""}`;
    if (recoveryTried.has(attemptKey)) {
      slateNote("media unavailable · the tape is missing", true);
      return;
    }
    slateNote("retuning · checking archive.org…", false);
    let candidate;
    try {
      const res = await fetch(`https://archive.org/metadata/${encodeURIComponent(it.id)}`, { signal });
      if (!res.ok) throw new Error("metadata status " + res.status);
      const meta = await res.json();
      candidate = pickArchiveVideo(meta && meta.files);
    } catch (_) {}
    // A retune can cancel a lookup before it gets an answer. Only completed
    // attempts count against the one-lookup limit for this file.
    if (signal.aborted) return;
    recoveryTried.add(attemptKey);
    if (candidate && candidate !== (it.mp4 || it.file)) {
      if (positionAt(ch.version, contentMs()).seg.item !== it) return;
      it.mp4 = candidate;
      loadVideo(it);
    } else {
      slateNote("media unavailable · the tape is missing", true);
    }
  }

  video.addEventListener("error", () => {
    if (!currentLoad || !video.error || video.error.code === MediaError.MEDIA_ERR_ABORTED) return;
    // A failed source cannot resume. Wait for Play before loading it again.
    if (mode === "paused") { clearLoad(); return; }
    clearTimeout(tuningTimer);
    showTuning(true);
    tryRecoverMedia(tuned, currentLoad);
  });

  let transitionTimer;

  function setMode(next) {
    clearTimeout(transitionTimer);
    mode = next;
    $("#standby").classList.toggle("open", mode === "standby");
    $("#playBtn").textContent = mode === "paused" ? "PLAY" : "PAUSE";
    if (mode === "standby") {
      shiftMs = 0; heldAtMs = null;
      stopAudio(); video.pause(); video.removeAttribute("src"); video.load();
      clearLoad(); renderBreak(null);
      slateNote("");
      showTuning(false);
      hideOsd();
      updateLiveUI();
    }
    if (mode === "paused") { video.pause(); stopAudio(); }
    syncFsIdle();
  }

  function applyPosition() {
    if (!tuned) return;
    const t = contentMs();
    const pos = positionAt(tuned.version, t);
    lastPos = pos;

    if (mode === "standby") { renderBreak(null); renderInfo(pos); return; }

    if (mode === "paused") {
      renderBreak(null);
      // a frozen picture still follows the held content position (rewind while paused)
      const paused = pos.seg;
      if (paused.type === "video" && currentLoad && currentLoad.item === paused.item && video.readyState >= 1
          && Math.abs(video.currentTime - pos.offsetSec) * 1000 > DRIFT_MS) {
        try { video.currentTime = pos.offsetSec; } catch (_) {}
      }
      renderInfo(pos);
      return;
    }

    const seg = pos.seg;
    const phase = seg.type === "bump" ? bumpPhase(seg, t - pos.startMs) : null;
    // The regular sync handles drift. Wake once for a boundary it would miss,
    // then read the content clock again in case playback or the tab was held up.
    clearTimeout(transitionTimer);
    const end = pos.startMs + (phase ? phase.endMs : seg.durationMs);
    if (end > t && end - t < SYNC_MS) {
      transitionTimer = setTimeout(applyPosition, Math.max(1, end - contentMs()));
    }

    if (seg.type === "video") {
      if (activeAudioKey) stopAudio();
      renderBreak(null);
      const it = seg.item;
      if (!currentLoad || currentLoad.item !== it) {
        slateNote("");
        loadVideo(it);
        tuningTimer = setTimeout(() => showTuning(false), 6000);
      } else if (video.readyState >= 1) {
        if (Math.abs(video.currentTime - pos.offsetSec) * 1000 > DRIFT_MS) { try { video.currentTime = pos.offsetSec; } catch (_) {} }
        if (video.paused) video.play().catch(() => {});
      }
    } else {
      clearLoad();
      video.pause();
      renderBreak(seg, pos, phase);
      audioForSegment(seg, phase);
    }
    renderInfo(pos);
  }

  function tune(id) {
    const ch = channels.find((c) => c.id === id);
    if (!ch) return;
    if (tuned && tuned.id !== ch.id) {
      lastChannelId = tuned.id;
      const lb = $("#lastBtn");
      if (lb) lb.disabled = false;
    }
    tuned = ch;
    clearLoad();
    shiftMs = 0; heldAtMs = null;
    stopAudio();
    ensureDetails(ch);
    try { localStorage.setItem(CONFIG.storagePrefix + "channel", ch.id); } catch (_) {}
    history.replaceState(null, "", `#${ch.id}`);
    document.title = `${chLabel(ch.num)} ${ch.name} | ${SITE.name.toUpperCase()}`;
    $("#standbyNote").textContent = `selected channel: ${chLabel(ch.num)} ${ch.name}`;
    selectGridChannel(ch.id);
    if (mode === "playing") applyPosition(); else renderInfo(positionAt(ch.version, contentMs()));
    updateFavUI();
    if (mode !== "standby") showOsd();
  }

  function tuneLast() {
    if (!lastChannelId || (tuned && lastChannelId === tuned.id)) return;
    tune(lastChannelId);
  }

  function surfRandom() {
    const pool = channels.filter((c) => !c.hidden && (!tuned || c.id !== tuned.id));
    if (!pool.length) return;
    const pick = pool[Math.floor(Math.random() * pool.length)];
    openOverlay("guide");
    tune(pick.id);
    if (mode === "standby") tuneIn();
  }

  function step(delta) {
    const visible = channels.filter((c) => !c.hidden);
    if (!visible.length) return;
    const i = Math.max(0, visible.findIndex((c) => tuned && c.id === tuned.id));
    tune(visible[(i + delta + visible.length) % visible.length].id);
  }

  function channelMatchesSearch(ch, query, now) {
    if (!query) return true;
    const q = query.trim().toLowerCase();
    if (!q) return true;
    if (ch.name.toLowerCase().includes(q) || ch.id.toLowerCase().includes(q)) return true;
    if (String(ch.num) === q || pad2(ch.num) === q) return true;
    if ((ch.family || "").toLowerCase().includes(q)) return true;
    if ((ch.description || "").toLowerCase().includes(q)) return true;
    const pos = positionAt(ch.version, now);
    if (pos && pos.seg.type === "video" && (pos.seg.item.title || "").toLowerCase().includes(q)) return true;
    return false;
  }

  /* =========================================================== guides/grid */

  let gridRefreshAt = 0;

  function selectGridChannel(id) {
    // Search can match a programme on a channel outside the visible results.
    // Refresh those results, and any guide whose current segment has changed.
    if (searchQuery.trim() || nowMs() >= gridRefreshAt) renderGrid();

    const grid = $("#tvGrid");
    const previous = grid.querySelector(".grid-row.active");
    const row = grid.querySelector(`.grid-row[data-channel="${CSS.escape(id)}"]`);
    if (previous !== row) {
      if (previous) previous.classList.remove("active");
      if (row) row.classList.add("active");
    }
    if (!row) return; // channel hidden by a filter

    const headH = grid.querySelector(".grid-time-header").offsetHeight;
    const rect = row.getBoundingClientRect();
    const top = rect.top - grid.getBoundingClientRect().top;
    if (top < headH || top + rect.height > grid.clientHeight) {
      grid.scrollTop = Math.max(0, grid.scrollTop + top - headH);
    }
  }

  function renderGrid() {
    const grid = $("#tvGrid");
    const stage = document.querySelector(".stage");
    // Replacing the rows briefly empties the scroller, which clamps scrollTop to
    // zero. Keep the reader's place across the periodic rebuild.
    const keepTop = grid.scrollTop;
    // drop any snapped sizing from the previous pass so we measure the live layout
    grid.style.flex = "";
    grid.style.height = "";
    if (stage) stage.style.height = "";
    const now = nowMs();
    gridRefreshAt = now + GRID_MS;
    const from = now - WINDOW_BACK_MS, to = now + WINDOW_FWD_MS;
    const span = to - from;

    const header = document.createElement("div");
    header.className = "grid-time-header";
    header.innerHTML = `<div class="grid-time-label-cell"><span class="grid-time-channel-label">CHANNEL</span></div>
      <div class="grid-time-axis" id="timeAxis"></div>`;
    grid.replaceChildren(header);

    const axis = header.querySelector(".grid-time-axis");
    const firstHour = Math.ceil(from / 3_600_000) * 3_600_000;
    for (let h = firstHour; h <= to; h += 3_600_000) {
      const l = document.createElement("span");
      l.className = "grid-time-label";
      l.style.left = `${((h - from) / span) * 100}%`;
      l.textContent = clock12(h);
      axis.appendChild(l);
    }
    const nowMark = document.createElement("span");
    nowMark.className = "grid-time-now";
    nowMark.style.left = `${((now - from) / span) * 100}%`;
    axis.appendChild(nowMark);

    // the programmes column shares the axis geometry, measured once (forced reflow)
    // and reused so cells narrower than their own padding collapse to hairlines
    const progsPx = axis.getBoundingClientRect().width || axis.clientWidth || 1000;
    // graded thresholds, so a cell only shows the text it can actually fit:
    //   < PAD_FLOOR -> hairline (no padding, no text)
    //   < MICRO     -> no text at all
    //   < TIGHT     -> title only (the time line would clip to a fragment)
    const PAD_FLOOR = 21; // 10px padding each side + 1px border, box-sizing:border-box
    const MICRO = 44;
    const TIGHT = 84;

    guideTime = now;
    const rows = channels.filter((c) => !c.hidden && (!favOnly || favs.has(c.id)) && channelMatchesSearch(c, searchQuery, now));
    for (const ch of rows) {
      const row = document.createElement("div");
      row.className = "grid-row" + (tuned && tuned.id === ch.id ? " active" : "");
      row.dataset.channel = ch.id;
      row.style.setProperty("--ch-color", ch.color || "#888");

      const info = document.createElement("div");
      info.className = "grid-channel-info";
      const num = document.createElement("span");
      num.className = "grid-channel-num";
      num.textContent = pad2(ch.num);
      info.appendChild(num);
      const lm = logomarkSVG(ch.logomark, ch.color, 32);
      if (lm) info.appendChild(lm);
      const wrap = document.createElement("span");
      wrap.className = "grid-channel-name-wrap";
      wrap.innerHTML = `<span class="grid-channel-name">${esc(ch.name)}</span>`;
      info.appendChild(wrap);
      row.appendChild(info);

      const progs = document.createElement("div");
      progs.className = "grid-programs";
      for (const b of segmentsInWindow(ch.version, from, to)) {
        const s = Math.max(b.startMs, from), e = Math.min(b.endMs, to);
        if (e <= s) continue;
        const cell = document.createElement("div");
        const kind = b.seg.type;
        const pctW = ((e - s) / span) * 100;
        const px = (pctW / 100) * progsPx;
        let cls = "grid-program" + (kind === "video" ? "" : ` grid-program--${kind}`);
        if (px < PAD_FLOOR) cls += " grid-program--sliver";
        else if (px < MICRO) cls += " grid-program--micro";
        else if (px < TIGHT) cls += " grid-program--tight";
        if (now >= b.startMs && now < b.endMs) {
          gridRefreshAt = Math.min(gridRefreshAt, b.endMs);
          if (kind === "video") cls += " current";
        }
        cell.className = cls;
        cell.style.left = `${((s - from) / span) * 100}%`;
        cell.style.width = `${pctW}%`;
        if (kind === "video") {
          const it = b.seg.item;
          cell.title = `${it.title} (${clock12(b.startMs)})`;
          cell.innerHTML = `<span class="grid-program-title">${esc(it.title)}${it.year ? ` (${esc(it.year)})` : ""}</span>
            <span class="grid-program-time">${clock12(b.startMs)}</span>`;
        } else if (kind === "bump") {
          const words = (b.seg.channelBump.slides[0] || {}).text || "station ID";
          cell.title = `station ID: ${words}`;
          cell.innerHTML = `<span class="grid-program-title">▓</span>`;
        } else {
          cell.title = b.seg.sting ? `up next: ${b.seg.sting.title || ""}` : "up next";
          cell.innerHTML = `<span class="grid-program-title">UP NEXT</span>`;
        }
        progs.appendChild(cell);
      }
      row.appendChild(progs);
      row.addEventListener("click", () => tune(ch.id));
      grid.appendChild(row);
    }

    if (!rows.length) {
      const empty = document.createElement("div");
      empty.className = "grid-empty";
      if (searchQuery.trim()) {
        empty.textContent = `NO CHANNELS MATCH “${searchQuery.trim().toUpperCase()}”.`;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "grid-empty-btn";
        btn.textContent = "CLEAR";
        btn.addEventListener("click", () => setSearch(""));
        empty.appendChild(btn);
      } else {
        empty.textContent = "NO FAVOURITES YET. STAR A CHANNEL WITH F, OR FROM THE DIRECTORY.";
      }
      grid.appendChild(empty);
    }

    // Show whole rows: the guide is a scroller, so without this a half-row sits
    // against the status bar. Snap the height to a multiple of the real rendered
    // row height (minus the sticky time header) and let the stage above take the
    // leftover, since it grows from a fixed flex-basis.
    if (rows.length && window.innerWidth > 1100) {
      const firstRow = grid.querySelector(".grid-row");
      // Offset of the first row inside the scroller, i.e. what the sticky
      // time header actually occupies in flow (its rect can overhang).
      const headH = firstRow
        ? Math.round(firstRow.getBoundingClientRect().top - grid.getBoundingClientRect().top + grid.scrollTop)
        : 0;
      const ROW_H = firstRow ? Math.round(firstRow.getBoundingClientRect().height) : 56;
      const avail = grid.clientHeight - headH;
      const fits = Math.max(2, Math.floor(avail / ROW_H));
      const remainder = avail - fits * ROW_H;
      grid.style.flex = "0 0 auto";
      grid.style.height = `${Math.round(headH + fits * ROW_H)}px`;
      if (remainder > 0 && stage) {
        stage.style.height = `${Math.round(stage.getBoundingClientRect().height + remainder)}px`;
      }
    }

    grid.scrollTop = keepTop;
  }

  let shownInfo = {};

  function renderInfo(pos) {
    if (!tuned) return;
    if (!pos) pos = positionAt(tuned.version, nowMs());
    const seg = pos.seg;
    const it = seg.type === "video" ? seg.item : null;

    $("#vcrElapsed").textContent = mmss(pos.offsetSec);
    $("#vcrRemaining").textContent = hms(pos.remainingSec);
    const frac = Math.min(1, pos.offsetSec * 1000 / (seg.durationMs || 1));
    $("#vcrFill").style.width = `${frac * 100}%`;
    $("#vcrThumb").style.left = `${frac * 100}%`;
    $("#osdFill").style.width = `${(frac * 100).toFixed(1)}%`;
    updateLiveUI();

    // Each airing has its own segment. Details can arrive after its first render.
    const detail = it && it.detail;
    if (shownInfo.seg === seg && shownInfo.detail === detail && shownInfo.mode === mode) return;
    shownInfo = { seg, detail, mode };

    $("#infoName").textContent = tuned.name;
    $("#infoChNum").textContent = chLabel(tuned.num);
    $("#ctrlCh").textContent = chLabel(tuned.num);
    $("#brandName").textContent = `${chLabel(tuned.num)} · ${tuned.name}`;
    $("#infoDesc").textContent = tuned.description;

    const logomark = $("#infoLogomark");
    logomark.replaceChildren();
    const lm = logomarkSVG(tuned.logomark, tuned.color, 32);
    if (lm) logomark.appendChild(lm);

    if (seg.type === "bump") {
      $("#infoTitle").textContent = "STATION ID";
      $("#infoYear").style.display = "none";
      $("#infoCredits").replaceChildren();
      $("#infoNowDesc").textContent = (seg.channelBump.slides[0] || {}).text || "";
    } else if (seg.type === "up-next") {
      $("#infoTitle").textContent = "UP NEXT";
      $("#infoYear").style.display = "none";
      $("#infoCredits").replaceChildren();
      const nx = nextVideoAfter(pos.cycle, pos.index);
      $("#infoNowDesc").textContent = nx ? nx.title : "";
    } else {
      $("#infoTitle").textContent = it.title;
      $("#infoYear").textContent = it.year || "";
      $("#infoYear").style.display = it.year ? "" : "none";
      const d = it.detail || {};
      const credits = $("#infoCredits");
      credits.replaceChildren();
      if (Array.isArray(d.stars) && d.stars.length) {
        const b = document.createElement("span");
        b.className = "btag btag-ghost guide-info-credit-item";
        b.textContent = d.stars.slice(0, 3).join(", ");
        credits.appendChild(b);
      }
      if (d.imdbId) {
        const a = document.createElement("a");
        a.className = "btag btag-cyan guide-info-credit-item";
        a.href = `https://www.imdb.com/title/${encodeURIComponent(d.imdbId)}`;
        a.target = "_blank"; a.rel = "noopener";
        a.textContent = d.imdbId;
        credits.appendChild(a);
      }
      // provenance: every programme is a real archive.org item, so link it (and its
      // declared licence, when there is one) rather than leave a bare descriptor
      const src = document.createElement("a");
      src.className = "btag btag-cyan guide-info-credit-item";
      src.href = `https://archive.org/details/${encodeURIComponent(it.id)}`;
      src.target = "_blank"; src.rel = "noopener";
      src.textContent = `via ${SITE.sourceLabel.toLowerCase()} ↗`;
      credits.appendChild(src);
      if (typeof d.licenseurl === "string" && /^https?:\/\//.test(d.licenseurl)) {
        const lic = document.createElement("a");
        lic.className = "btag btag-ghost guide-info-credit-item";
        lic.href = d.licenseurl; lic.target = "_blank"; lic.rel = "noopener";
        lic.textContent = "LICENCE ↗";
        credits.appendChild(lic);
      }
      $("#infoNowDesc").textContent = d.description || "No description on the archive record.";
    }

    const box = $("#upNext");
    box.replaceChildren();
    for (const n of upcomingVideos(pos, 6)) {
      const row = document.createElement("div");
      row.className = "guide-info-upcoming-item";
      row.innerHTML = `<span class="guide-info-upcoming-time">${clock12(n.startMs)}</span>
        <span class="guide-info-upcoming-title">${esc(n.item.title)}${n.item.year ? ` (${esc(n.item.year)})` : ""}</span>`;
      box.appendChild(row);
    }
    renderSocial(socialKey(it));
    renderOsd(pos);
    updateMediaSession(pos);
  }

  function updateMediaSession(pos) {
    if (!("mediaSession" in navigator) || !tuned || !pos) return;
    const title = pos.seg.type === "video" ? pos.seg.item.title
      : pos.seg.type === "bump" ? "Station Identification" : "Up Next";
    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title,
        artist: `${chLabel(tuned.num)} · ${tuned.name}`,
        album: SITE.name,
        artwork: [{ src: new URL("assets/brand/mark.svg", location.href).href, sizes: "any", type: "image/svg+xml" }],
      });
      navigator.mediaSession.playbackState = mode === "playing" ? "playing" : mode === "paused" ? "paused" : "none";
    } catch (_) {}
  }

  /* =============================================================== social */
  // deliberately local-only: no backend, everything in this browser
  let REACTIONS = [["laugh", "😂"], ["skull", "💀"], ["shocked", "😱"], ["fire", "🔥"],
                   ["question", "❓"], ["poo", "💩"], ["heart", "❤️"]];
  const LS_REACT = CONFIG.storagePrefix + "reactions";

  const socialKey = (item) => `${tuned.id}/${item ? item.id : "break"}`;
  const readStore = (key) => {
    try { return JSON.parse(localStorage.getItem(key) || "{}"); }
    catch (_) { return {}; }
  };
  const writeStore = (key, val) => { try { localStorage.setItem(key, JSON.stringify(val)); } catch (_) {} };

  window.addEventListener("storage", (event) => {
    if (shownInfo.seg && (event.key === LS_REACT || event.key === null)) {
      renderSocial(socialKey(shownInfo.seg.item));
    }
  });

  function renderSocial(key) {
    const reacts = readStore(LS_REACT)[key] || {};
    const bar = $("#reactions");
    bar.replaceChildren();
    for (const [name, emoji] of REACTIONS) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "reaction-btn";
      b.dataset.reaction = name;
      b.title = `${name} (${reacts[name] || 0})`;
      b.textContent = emoji;
      const count = document.createElement("span");
      count.className = "reaction-count";
      count.textContent = String(reacts[name] || 0);
      b.appendChild(count);
      b.addEventListener("click", () => react(name, emoji, key));
      bar.appendChild(b);
    }
  }

  function react(name, emoji, key) {
    const store = readStore(LS_REACT);
    store[key] = store[key] || {};
    store[key][name] = (store[key][name] || 0) + 1;
    writeStore(LS_REACT, store);
    renderSocial(key);
    floatEmoji(emoji);
  }

  function floatEmoji(emoji) {
    const el = document.createElement("span");
    el.className = "reaction-float";
    el.textContent = emoji;
    el.style.left = `${20 + Math.random() * 60}%`;
    el.style.setProperty("--drift", `${(Math.random() * 40 - 20).toFixed(0)}px`);
    $("#videoWrap").appendChild(el);
    setTimeout(() => el.remove(), 2200);
  }

  /* ============================================================= directory */

  function buildDirectoryPills() {
    const bar = $("#dirPills");
    if (!bar) return;
    const families = [...new Set(channels.filter((c) => !c.hidden && c.family).map((c) => c.family))].sort();
    bar.replaceChildren();
    for (const fam of ["all", ...families]) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "dir-pill" + (dirFamily === fam ? " on" : "");
      b.dataset.family = fam;
      b.textContent = fam === "all" ? `ALL (${channels.filter((c) => !c.hidden).length})` : fam;
      b.addEventListener("click", () => { dirFamily = fam; buildDirectory(); });
      bar.appendChild(b);
    }
  }

  function buildDirectory() {
    buildDirectoryPills();
    const grid = $("#ov-directory .directory-grid");
    grid.replaceChildren();
    const now = nowMs();
    directoryTime = now;
    let count = 0;
    for (const ch of channels) {
      if (ch.hidden) continue;
      if (dirFamily !== "all" && ch.family !== dirFamily) continue;
      if (!channelMatchesSearch(ch, searchQuery, now)) continue;
      count++;
      const pos = positionAt(ch.version, now);
      const it = pos.seg.type === "video" ? pos.seg.item : null;
      const card = document.createElement("div");
      card.className = "directory-card";
      card.dataset.channel = ch.id;
      const head = document.createElement("div");
      head.className = "directory-card-head";
      head.innerHTML = `<span class="directory-card-num">${pad2(ch.num)}</span>`;
      const lm = logomarkSVG(ch.logomark, ch.color, 32);
      if (lm) head.appendChild(lm);
      head.insertAdjacentHTML("beforeend", `<span class="directory-card-name">${esc(ch.name)}</span>`);
      const star = document.createElement("button");
      star.type = "button";
      star.className = "directory-card-fav";
      star.dataset.channel = ch.id;
      updateDirectoryStar(star);
      star.addEventListener("click", (e) => { e.stopPropagation(); toggleFav(ch.id); });
      head.appendChild(star);
      card.appendChild(head);
      card.insertAdjacentHTML("beforeend",
        `<span class="directory-card-family">${esc(ch.family || "")}</span>` +
        `<span class="directory-card-desc">${esc(ch.description)}</span>` +
        `<span class="directory-card-now-label">NOW</span>` +
        `<span class="directory-card-now-title">${esc(it ? it.title : "STATION ID")}</span>` +
        `<span class="directory-card-holds">${ch.stats.items || 0} titles · ${Math.round((ch.stats.videoSeconds || 0) / 3600)}h · ${chLabel(ch.num)}</span>`);
      card.addEventListener("click", () => { openOverlay("guide"); tune(ch.id); });
      grid.appendChild(card);
    }
    if (!count) {
      const empty = document.createElement("div");
      empty.className = "grid-empty";
      empty.textContent = "NO CHANNELS MATCH THIS FILTER.";
      grid.appendChild(empty);
    }
  }

  let guideTime = 0, directoryTime = 0;

  // A narrower text query can only remove results. Channel numbers match
  // exactly and a new programme can add matches, so check both cases first.
  function narrowSearch(previous) {
    const q = searchQuery.trim().toLowerCase();
    if (favOnly || dirFamily !== "all" || !q || /^\d+$/.test(q) || !q.includes(previous)) return false;
    const now = nowMs(), since = Math.min(guideTime, directoryTime);
    if (now < Math.max(guideTime, directoryTime) || now - since >= GRID_MS) return false;
    const matches = new Set();
    for (const ch of channels) {
      if (ch.hidden || !channelMatchesSearch(ch, q, now)) continue;
      if (positionAt(ch.version, now).startMs > since) return false;
      matches.add(ch.id);
    }
    if (!matches.size) return false;
    const grid = $("#tvGrid"), top = grid.scrollTop;
    for (const el of document.querySelectorAll(".grid-row, .directory-card")) {
      if (!matches.has(el.dataset.channel)) el.remove();
    }
    grid.scrollTop = top;
    return true;
  }

  function setSearch(text) {
    const previous = searchQuery.trim().toLowerCase();
    searchQuery = String(text || "");
    const input = $("#channelSearch");
    if (input && input.value !== searchQuery) input.value = searchQuery;
    const clearBtn = $("#searchClear");
    if (clearBtn) clearBtn.hidden = !searchQuery;
    if (narrowSearch(previous)) return;
    renderGrid();
    buildDirectory();
  }

  /* ================================================================== site */

  // Instance branding from data/site.json (see site.yaml). Anything absent keeps
  // the built-in default, so a build with no site.json behaves exactly as before.
  const SITE = { name: CONFIG.name, sourceLabel: "ARCHIVE.ORG" };

  function applySite(site) {
    if (!site || typeof site !== "object") return;
    const str = (value, fallback) => (typeof value === "string" && value.trim() ? value.trim() : fallback);

    const name = str(site.name, CONFIG.name);
    SITE.name = name;
    SITE.sourceLabel = str(site.source_label, "ARCHIVE.ORG");

    const setText = (selector, text) => {
      if (!text) return;
      const el = document.querySelector(selector);
      if (el) el.textContent = text;
    };
    setText(".epg-header-logo", name);
    setText(".guide-ctrl-url", name);
    setText("#brandName", name);
    setText("#sbRight", name);
    setText("#ov-about h1", name);

    const standby = document.querySelector(".standby-logo");
    if (standby && standby.firstChild && standby.firstChild.nodeType === 3) standby.firstChild.nodeValue = name;

    setText(".standby-lede", str(site.standby_lede, null));
    setText(".sb-center", str(site.tagline, null));

    const sub = str(site.logo_sub, null);
    if (sub) {
      const el = document.querySelector(".standby-logo small");
      if (el) el.textContent = sub;
      document.documentElement.style.setProperty("--site-logo-sub", JSON.stringify(sub));
    }

    const accent = str(site.accent, null);
    if (accent) document.documentElement.style.setProperty("--epg-yellow", accent);
    const accent2 = str(site.accent2, null);
    if (accent2) document.documentElement.style.setProperty("--epg-accent", accent2);

    if (Array.isArray(site.reactions) && site.reactions.length) {
      const pairs = site.reactions.filter(
        (r) => Array.isArray(r) && r.length === 2 && typeof r[0] === "string" && typeof r[1] === "string"
      );
      if (pairs.length) REACTIONS = pairs;
    }

    const skin = str(site.skin, null);
    if (skin === "neon" || skin === "modern") {
      let stored = null, explicit = false;
      try { stored = localStorage.getItem(CONFIG.storagePrefix + "skin"); } catch (_) {}
      explicit = /(^|&)skin(=|&|$)/.test(location.search.replace(/^\?/, ""));
      if (!stored && !explicit) setSkin(skin, false);
    }

    document.title = name.toUpperCase();
  }

  /* ================================================================= skin */

  function applySkinUI() {
    const skin = document.documentElement.getAttribute("data-skin") || "neon";
    for (const b of document.querySelectorAll(".skin-switch-opt")) b.classList.toggle("on", b.dataset.skin === skin);
  }
  function setSkin(skin, persist = true) {
    const root = document.documentElement;
    guideTime = 0;
    root.setAttribute("data-skin", skin);
    root.classList.toggle("theme-neon", skin === "neon");
    if (persist) { try { localStorage.setItem(CONFIG.storagePrefix + "skin", skin); } catch (_) {} }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", skin === "neon" ? "#1C0A57" : "#0a1628");
    applySkinUI();
    gridRefreshAt = 0;
  }

  function openOverlay(name) {
    const target = document.getElementById(`ov-${name}`);
    const isGuide = name === "guide" || !target;
    if (isGuide) {
      for (const el of document.querySelectorAll(".overlay")) el.classList.remove("open");
      $("#app").style.visibility = "";
      resumeGrid();
    } else {
      for (const el of document.querySelectorAll(".overlay")) el.classList.toggle("open", el === target);
      target.scrollTop = 0;
      $("#app").style.visibility = "hidden";
    }
    for (const b of document.querySelectorAll(".header-nav-item")) b.classList.toggle("active", b.dataset.nav === name);
  }

  // Collapse missed guide ticks into one refresh. Tuning and filtering can
  // still rebuild the grid while hidden, replacing the old header themselves.
  const gridHidden = () => document.hidden || isFullscreen() || $("#app").style.visibility === "hidden";
  let deferredHeader = null;
  function refreshGrid() {
    if (gridHidden()) {
      deferredHeader = $("#tvGrid").firstElementChild;
      return;
    }
    deferredHeader = null;
    renderGrid();
  }

  function resumeGrid() {
    if (deferredHeader && !gridHidden()) {
      if (deferredHeader.isConnected) renderGrid();
      deferredHeader = null;
    }
  }

  /* ========================================================= auto-scroll */

  let autoScroll = true;
  function startAutoScroll() {
    const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) return;
    const grid = $("#tvGrid");
    grid.classList.add("tv-grid--scroll");
    // Hovering is not an interaction: the guide should keep drifting while the
    // pointer rests on it. Only a deliberate scroll or key press pauses it, and
    // then only briefly.
    let holdUntil = 0;
    const hold = () => { holdUntil = performance.now() + 15_000; };
    for (const ev of ["pointerdown", "touchstart", "wheel", "keydown"]) {
      grid.addEventListener(ev, hold, { passive: true });
    }
    // Step a whole row at a time: a pixel drift hides the top row under the
    // sticky time header and leaves a sliver of the next row at the bottom.
    setInterval(() => {
      if (!autoScroll || gridHidden() || searchQuery.trim() || favOnly || performance.now() < holdUntil) return;
      const row = grid.querySelector(".grid-row");
      const step = row ? row.offsetHeight : 56;
      const max = grid.scrollHeight - grid.clientHeight;
      // Stop at the end instead of snapping back to the top.
      if (grid.scrollTop >= max - 2) return;
      grid.scrollTo({ top: Math.min(max, grid.scrollTop + step), behavior: "smooth" });
    }, 5000);
  }

  /* =========================================================== DVR + OSD */

  // How far the picture sits behind the shared clock. While paused that is the gap
  // between "now" and the frame being held, which is what the badge should report.
  const behindNow = () => Math.max(0, mode === "paused" && heldAtMs != null ? nowMs() - heldAtMs : -shiftMs);

  function updateLiveUI() {
    const secs = Math.round(behindNow() / 1000);
    const badge = $("#behind");
    badge.hidden = secs <= 0;
    if (secs > 0) badge.textContent = `−${hms(secs)}`;
    $("#liveBtn").classList.toggle("behind", secs > 0);
    const live = $("#osdLive");
    if (live) {
      live.textContent = secs > 0 ? `◂ ${hms(secs)}` : "● LIVE";
      live.classList.toggle("behind", secs > 0);
    }
  }

  // Seek backwards within the programme that is on air. The schedule itself never
  // moves: only the content clock does, so the guide keeps showing live positions.
  function rewind(sec = 30) {
    if (mode === "standby") return;
    if (mode === "paused") heldAtMs = (heldAtMs != null ? heldAtMs : nowMs() + shiftMs) - sec * 1000;
    else shiftMs -= sec * 1000;
    applyPosition();
    showOsd();
  }

  function goLive() {
    if (mode === "standby") return;
    if (mode === "paused") { heldAtMs = null; setMode("playing"); }
    shiftMs = 0;
    applyPosition();
    showOsd();
  }

  let osdTimer = null;
  let osdSticky = false;

  function showOsd(sticky = false) {
    if (!tuned) return;
    const osd = $("#osd");
    osdSticky = sticky;
    osd.hidden = false;
    requestAnimationFrame(() => osd.classList.add("on"));
    clearTimeout(osdTimer);
    if (!sticky) osdTimer = setTimeout(hideOsd, 6000);
  }

  function hideOsd() {
    clearTimeout(osdTimer);
    osdSticky = false;
    const osd = $("#osd");
    osd.classList.remove("on");
    setTimeout(() => { if (osdSticky || osd.classList.contains("on")) return; osd.hidden = true; }, 200);
  }

  function toggleOsd() {
    const osd = $("#osd");
    if (osd.hidden || !osd.classList.contains("on")) showOsd(true);
    else hideOsd();
  }

  function renderOsd(pos) {
    if (!tuned || !pos) return;
    $("#osdCh").textContent = chLabel(tuned.num);
    $("#osdName").textContent = tuned.name;
    const title = pos.seg.type === "video" ? pos.seg.item.title
      : pos.seg.type === "bump" ? "STATION IDENT" : "COMING UP";
    $("#osdTitle").textContent = title;
    const up = upcomingVideos(pos, 1)[0];
    $("#osdNext").textContent = up ? `NEXT ${clock12(up.startMs)} · ${up.item.title}` : "";
  }

  /* ========================================================= direct dial */

  let dialBuf = "";
  let dialTimer = null;

  function showDial() {
    const box = $("#dialOsd");
    box.hidden = false;
    $("#dialNum").textContent = dialBuf || "_";
    const n = parseInt(dialBuf || "", 10);
    const ch = dialBuf ? channels.find((c) => c.num === n) : null;
    const nameEl = $("#dialName");
    nameEl.textContent = ch ? ch.name : dialBuf.length >= 2 ? "NO CHANNEL" : "";
    nameEl.classList.toggle("bad", !ch && dialBuf.length >= 2);
    clearTimeout(dialTimer);
    dialTimer = setTimeout(closeDial, 4000);
  }

  function closeDial() {
    clearTimeout(dialTimer);
    dialBuf = "";
    $("#dialOsd").hidden = true;
  }

  function dialCommit() {
    const n = parseInt(dialBuf || "", 10);
    const ch = dialBuf ? channels.find((c) => c.num === n) : null;
    if (ch) {
      closeDial();
      if (!$("#dialPad").hidden) toggleDialPad(false);
      tune(ch.id);
      return;
    }
    const nameEl = $("#dialName");
    nameEl.textContent = "NO CHANNEL";
    nameEl.classList.add("bad");
    clearTimeout(dialTimer);
    dialTimer = setTimeout(closeDial, 1200);
  }

  function dialPush(key) {
    if (key === "del") dialBuf = dialBuf.slice(0, -1);
    else if (key === "go") return dialCommit();
    else if (dialBuf.length < 3) dialBuf += key;
    showDial();
    if (dialBuf.length >= 1) {
      // once the digits match a channel, give the user a beat to type a longer one
      clearTimeout(dialTimer);
      dialTimer = setTimeout(() => {
        if (channels.some((c) => c.num === parseInt(dialBuf || "", 10))) dialCommit();
        else closeDial();
      }, 1200);
    }
  }

  function toggleDialPad(force) {
    const pad = $("#dialPad");
    const open = typeof force === "boolean" ? force : pad.hidden;
    pad.hidden = !open;
    $("#ctrlCh").setAttribute("aria-expanded", String(open));
    if (open) { dialBuf = ""; hideOsd(); showDial(); } else closeDial();
  }

  /* ========================================================= CRT flavour */

  let staticOn = false;
  let staticTimer = null;

  function paintStatic() {
    const cv = $("#crtStatic");
    const ctx = cv.getContext("2d");
    const img = ctx.createImageData(cv.width, cv.height);
    const d = img.data;
    for (let i = 0; i < d.length; i += 4) {
      const v = 110 + Math.random() * 145;
      d[i] = d[i + 1] = d[i + 2] = v;
      d[i + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  }

  function setStatic(on) {
    staticOn = on;
    $("#crtStatic").hidden = !on;
    $("#crtLines").hidden = !on;
    const b = $("#staticBtn");
    b.setAttribute("aria-pressed", String(on));
    b.classList.toggle("on", on);
    b.textContent = on ? "STATIC ON" : "STATIC OFF";
    clearInterval(staticTimer);
    if (on) { paintStatic(); staticTimer = setInterval(paintStatic, 90); }
  }

  /* ========================================================== favourites */

  const FAVS_KEY = CONFIG.storagePrefix + "favourites";
  const favs = new Set();
  let favOnly = false;
  try {
    const raw = JSON.parse(localStorage.getItem(FAVS_KEY) || "[]");
    if (Array.isArray(raw)) for (const id of raw) if (typeof id === "string") favs.add(id);
  } catch (_) {}

  function saveFavs() {
    try { localStorage.setItem(FAVS_KEY, JSON.stringify([...favs])); } catch (_) {}
  }

  function updateFavUI() {
    const on = !!tuned && favs.has(tuned.id);
    const b = $("#favBtn");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
    b.title = on ? "remove from favourites (F)" : "add to favourites (F)";
    b.querySelector(".fav-mark").textContent = on ? "★" : "☆";
    const f = $("#favFilter");
    f.classList.toggle("on", favOnly);
    f.setAttribute("aria-pressed", String(favOnly));
  }

  function updateDirectoryStar(star) {
    const on = favs.has(star.dataset.channel);
    star.textContent = on ? "★" : "☆";
    star.classList.toggle("on", on);
    star.setAttribute("aria-pressed", String(on));
    star.title = on ? "remove from favourites" : "add to favourites";
  }

  function toggleFav(id) {
    if (!id) return;
    if (favs.has(id)) favs.delete(id); else favs.add(id);
    saveFavs();
    if (tuned && tuned.id === id) updateFavUI();
    const star = $(`.directory-card-fav[data-channel="${CSS.escape(id)}"]`);
    if (star) updateDirectoryStar(star);
    // Only the favourites filter makes row membership depend on a star.
    if (favOnly) renderGrid();
  }

  function toggleFavFilter() {
    favOnly = !favOnly;
    updateFavUI();
    renderGrid();
  }

  /* ================================================================= boot */

  function tuneIn() {
    if (!tuned) return;
    shiftMs = 0; heldAtMs = null;
    setMode("playing");
    applyPosition();
    showOsd();
  }

  // Pause holds the frame. Resuming continues from the held point (now behind live),
  // which is what a cable box does; LIVE jumps back to the shared clock.
  function togglePlay() {
    if (mode === "playing") {
      heldAtMs = nowMs() + shiftMs;
      setMode("paused");
      applyPosition();
      showOsd();
    } else if (mode === "paused") {
      const resumeAt = heldAtMs;
      heldAtMs = null;
      shiftMs = resumeAt != null ? resumeAt - nowMs() : shiftMs;
      setMode("playing");
      applyPosition();
    } else tuneIn();
  }

  // Fullscreen takes the whole video column, not just the picture: the transport row
  // is inside it, so the controls stay on screen and Esc (the browser's own) leaves.
  // Browsers that refuse element fullscreen (iOS Safari) fall back to the native player.
  const isFullscreen = () => !!(document.fullscreenElement || document.webkitFullscreenElement);
  const FS_IDLE_MS = 3 * 60 * 1000;
  let fsIdleTimer = null;

  function clearFsIdle() {
    clearTimeout(fsIdleTimer);
    fsIdleTimer = null;
  }

  function setFsChrome(hidden) {
    const col = $("#videoCol");
    const hide = hidden && isFullscreen() && mode === "playing";
    col.classList.toggle("fs-chrome-hidden", hide);
    const controls = col.querySelector(".stage-guide-controls");
    if (controls) {
      controls.inert = hide;
      controls.setAttribute("aria-hidden", String(hide));
    }
  }

  function showFsChrome() {
    setFsChrome(false);
    clearFsIdle();
    if (isFullscreen() && mode === "playing") {
      fsIdleTimer = setTimeout(() => setFsChrome(true), FS_IDLE_MS);
    }
  }

  function syncFsIdle() {
    if (!isFullscreen()) {
      clearFsIdle();
      setFsChrome(false);
      return;
    }
    showFsChrome();
  }

  function syncFullscreenUi() {
    const on = isFullscreen();
    const b = $("#fsBtn");
    b.setAttribute("aria-pressed", String(on));
    b.textContent = on ? "⛶ EXIT" : "⛶ FULL";
    document.body.classList.toggle("is-fullscreen", on);
    if (!on) resumeGrid();
    syncFsIdle();
  }
  function enterNativeVideoFullscreen() {
    const v = $("#video");
    if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();
  }
  function toggleFullscreen() {
    if (isFullscreen()) {
      const exit = document.exitFullscreen || document.webkitExitFullscreen || document.msExitFullscreen;
      if (exit) exit.call(document);
      return;
    }
    const col = $("#videoCol");
    const req = col.requestFullscreen || col.webkitRequestFullscreen;
    if (!req) { enterNativeVideoFullscreen(); return; }
    Promise.resolve(req.call(col)).catch(() => enterNativeVideoFullscreen());
  }
  $("#fsBtn").addEventListener("click", toggleFullscreen);
  for (const ev of ["fullscreenchange", "webkitfullscreenchange"]) document.addEventListener(ev, syncFullscreenUi);

  $("#chUp").addEventListener("click", () => step(1));
  $("#chDown").addEventListener("click", () => step(-1));
  $("#lastBtn").addEventListener("click", tuneLast);
  $("#surfBtn").addEventListener("click", surfRandom);
  $("#tuningNext").addEventListener("click", () => step(1));
  $("#muteBtn").addEventListener("click", () => setMuted(!audioMuted));
  $("#volRange").addEventListener("input", (e) => setVolume(e.target.value));
  $("#channelSearch").addEventListener("input", (e) => setSearch(e.target.value));
  $("#channelSearch").addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      if (searchQuery) setSearch("");
      else e.target.blur();
    }
  });
  $("#searchClear").addEventListener("click", () => { setSearch(""); $("#channelSearch").focus(); });
  $("#stopBtn").addEventListener("click", () => setMode("standby"));
  $("#playBtn").addEventListener("click", togglePlay);
  $("#rewBtn").addEventListener("click", () => rewind(30));
  $("#liveBtn").addEventListener("click", goLive);
  $("#staticBtn").addEventListener("click", () => setStatic(!staticOn));
  $("#favFilter").addEventListener("click", toggleFavFilter);
  $("#favBtn").addEventListener("click", () => { if (tuned) toggleFav(tuned.id); });
  $("#ctrlCh").addEventListener("click", () => toggleDialPad());
  $("#dialPad").addEventListener("click", (e) => {
    const b = e.target.closest("[data-dial]");
    if (b) dialPush(b.dataset.dial);
  });
  document.addEventListener("click", (e) => {
    const pad = $("#dialPad");
    if (pad.hidden || pad.contains(e.target) || e.target.closest("#ctrlCh")) return;
    toggleDialPad(false);
  });
  $("#tuneBtn").addEventListener("click", tuneIn);
  $("#videoWrap").addEventListener("click", () => { if (mode === "standby") tuneIn(); });
  document.addEventListener("keydown", (e) => {
    if (e.target && /INPUT|TEXTAREA/.test(e.target.tagName)) return;
    if (isFullscreen()) showFsChrome();
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    if (/^[0-9]$/.test(k)) { e.preventDefault(); dialPush(k); return; }
    if ((k === "Backspace" || k === "Delete") && dialBuf) { e.preventDefault(); dialPush("del"); return; }
    if (k === "Enter" && dialBuf) { e.preventDefault(); dialCommit(); return; }
    if (k === "Escape") { if (isFullscreen()) return; if (dialBuf) closeDial(); else openOverlay("guide"); return; }
    if (k === "/") { e.preventDefault(); const inp = $("#channelSearch"); if (inp) { inp.focus(); inp.select(); } return; }
    if (k === "i" || k === "I") { toggleOsd(); return; }
    if (k === "s" || k === "S") { setStatic(!staticOn); return; }
    if (k === "m" || k === "M") { setMuted(!audioMuted); return; }
    if (k === "q" || k === "Q") { tuneLast(); return; }
    if (k === "x" || k === "X") { surfRandom(); return; }
    if (k === "F") { toggleFavFilter(); return; }
    if (k === "f") { if (tuned) toggleFav(tuned.id); return; }
    if (k === "g" || k === "G") { openOverlay("guide"); return; }
    if (k === "r" || k === "R") { rewind(30); return; }
    if (k === "l" || k === "L") { goLive(); return; }
    if (k === "v" || k === "V") { toggleFullscreen(); return; }
    if (mode === "standby") { tuneIn(); return; }
    if (k === "ArrowUp" || k === "ArrowDown") { e.preventDefault(); step(k === "ArrowUp" ? 1 : -1); }
    if (k === " ") { e.preventDefault(); togglePlay(); }
  });
  $("#videoWrap").addEventListener("dblclick", toggleFullscreen);
  for (const ev of ["pointermove", "pointerdown", "touchstart", "wheel"]) {
    document.addEventListener(ev, () => { if (isFullscreen()) showFsChrome(); }, { passive: true });
  }
  for (const b of document.querySelectorAll(".header-nav-item")) {
    b.addEventListener("click", () => {
      if (b.dataset.nav === "directory") buildDirectory();
      openOverlay(b.dataset.nav);
    });
  }
  for (const b of document.querySelectorAll(".skin-switch-opt")) b.addEventListener("click", () => setSkin(b.dataset.skin));
  window.addEventListener("hashchange", () => { const id = location.hash.slice(1); if (id) tune(id); });

  if ("mediaSession" in navigator) {
    try {
      navigator.mediaSession.setActionHandler("play", () => { if (mode !== "playing") togglePlay(); });
      navigator.mediaSession.setActionHandler("pause", () => { if (mode === "playing") togglePlay(); });
      navigator.mediaSession.setActionHandler("previoustrack", () => step(-1));
      navigator.mediaSession.setActionHandler("nexttrack", () => step(1));
      navigator.mediaSession.setActionHandler("seekbackward", () => rewind(30));
    } catch (_) {}
  }

  setInterval(() => {
    $("#clock").textContent = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
  }, 250);
  setInterval(() => { applyPosition(); }, SYNC_MS);
  setInterval(refreshGrid, GRID_MS);
  document.addEventListener("visibilitychange", resumeGrid);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") applyPosition(); });

  (async () => {
    await Promise.all([loadData(), syncClock()]);
    const visible = channels.filter((c) => !c.hidden);
    $("#sbLeft").textContent = `${visible.length} CHANNELS · ${SITE.sourceLabel}`;
    $("#stChannels").textContent = String(visible.length);
    $("#stHours").textContent = Math.round(visible.reduce((a, c) => a + (c.stats.videoSeconds || 0), 0) / 3600).toLocaleString();
    if (!visible.length) {
      setMode("standby");
      $("#tuneBtn").disabled = true;
      $(".standby-hint").firstChild.textContent = "";
      $("#standbyNote").textContent = "No channels available. Reload to try again.";
      return;
    }
    buildDirectory();
    renderGrid();
    applySkinUI();
    updateFavUI();
    syncAudioLevels();
    setStatic(false);
    startAutoScroll();

    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(renderGrid, 150);
    });

    let id = location.hash.slice(1);
    if (!id) { try { id = localStorage.getItem(CONFIG.storagePrefix + "channel") || ""; } catch (_) {} }
    tune(id && channels.some((c) => c.id === id) ? id : visible[0].id);
    setMode("standby");
    renderInfo(lastPos || positionAt(tuned.version, nowMs()));

    // test seam: ?debug exposes the schedule internals for verification
    if (/(^|&)debug(=|&|$)/.test(location.search.replace(/^\?/, ""))) {
      window.latv = {
        get channels() { return channels; },
        get tuned() { return tuned; },
        get lastChannelId() { return lastChannelId; },
        get muted() { return audioMuted; },
        get volume() { return audioVolume; },
        get searchQuery() { return searchQuery; },
        nowMs, positionAt, cycleOf, segmentsInWindow, bumpPhase, pickBump, expand, pickArchiveVideo,
        get mode() { return mode; },
        setMode, tune, tuneLast, surfRandom, setMuted, setVolume, setSearch,
        get shiftMs() { return shiftMs; },
        get contentMs() { return contentMs(); },
        get behindMs() { return behindNow(); },
        get staticOn() { return staticOn; },
        get favs() { return [...favs]; },
        get favOnly() { return favOnly; },
        get osd() { const o = $("#osd"); return { shown: !o.hidden, sticky: osdSticky, live: $("#osdLive").textContent, title: $("#osdTitle").textContent, next: $("#osdNext").textContent }; },
        get dial() { return { buf: dialBuf, shown: !$("#dialOsd").hidden, pad: !$("#dialPad").hidden, name: $("#dialName").textContent }; },
        rewind, goLive, togglePlay, dialPush, dialCommit, setStatic, toggleFav, toggleFavFilter, showOsd, hideOsd,
        setOffset(sec) { offsetSec = sec; applyPosition(); renderGrid(); },
        setNow(targetMs) { offsetSec = targetMs / 1000 - Date.now() / 1000; applyPosition(); renderGrid(); },
        nextBreakMs(chId, type) {
          const ch = channels.find((c) => c.id === chId);
          let t = nowMs();
          for (let k = 0; k < 60_000; k++) {
            const p = positionAt(ch.version, t);
            if (!type || p.seg.type === type) return p.startMs;
            t += 500;
          }
          return null;
        },
      };
    }
  })();
})();
