# NeonStarTV

Self-hosted linear TV built from Internet Archive video. 40 channels, 2,869 programmes and roughly 1,347 hours, all running off one shared clock with zero third-party dependencies.

NeonStarTV takes Internet Archive collections and uploads and turns them into a retro TV guide. Open it on two different screens and both agree on what's playing right now, jumping straight into the middle of the programme at the right offset instead of starting from the beginning. There's no stream server, no accounts, no database and nothing to install beyond Python 3.9+. The build outputs a plain folder of HTML, CSS, JavaScript, fonts and JSON that any static host can serve.

![NeonStarTV live demo](docs/screenshots/demo.gif)

<details>
<summary>Static screenshots (program guide &amp; channel directory)</summary>

![NeonStarTV program guide and live player](docs/screenshots/guide.png)

![NeonStarTV channel directory](docs/screenshots/directory.png)

</details>

---

## Two ways to use this repo

The full 40-channel setup is committed here (`channels/` and the baked `data/` folder). You can deploy it straight as-is, or use it as a starting point and swap in your own name, colours and channels.

### 1. Deploy it as-is (same 40 channels and links)

```sh
git clone https://github.com/funstuie-bit/neonstartv.git
cd neonstartv
make dist && make serve     # open http://127.0.0.1:8899/
```

`data/` is already baked, so `make dist` copies the static files into `dist/` and packs the guide into one JSON response. Nothing gets fetched during the build and `archive.org` is only hit when you actually tune into a channel. To host it permanently, copy `dist/` onto any static server (nginx, Caddy, Cloudflare Pages, S3/R2, Netlify, whatever you already run). See [`docs/deploy.md`](docs/deploy.md).

### 2. Use it as a starting point (rebrand, edit, or build your own)

Branding and channels live in config files, so you shouldn't need to touch `client/` or `publish/`.

* **Rebrand it and keep the lineup:** copy the example config, change the name, tagline, colours or default skin, and re-bake:

  ```sh
  cp examples/site.example.yaml site.yaml
  # edit site.yaml (name, tagline, accent, accent2, skin, reactions)
  make publish && make dist && make serve
  ```

* **Keep what you want, rename channels, or add your own:** each channel is a single YAML file in `channels/`. Change `name:`, `number:`, `color:` or `source:` in any file, delete the ones you don't want, or generate new channels straight from archive.org:

  ```sh
  # Add a channel from any archive.org item (single film or multi-episode upload)
  make new-channel FROM="https://archive.org/details/<identifier>"

  # Or build a query channel from an archive.org collection
  python3 publish/channel_tool.py \
    --from-query 'mediatype:movies AND collection:prelinger AND format:MPEG4' \
    --name "PRELINGER" --limit 60

  make check-channels
  make publish && make dist && make serve
  ```

* **Start from scratch:** export a clean starter into a sibling directory (leaving this checkout alone) and build from there:

  ```sh
  make template TEMPLATE_OUT=../my-tv TEMPLATE_NAME="My TV"
  cd ../my-tv
  make init NAME="My TV"
  make new-channel FROM="https://archive.org/details/<identifier>"
  make publish && make dist && make serve
  ```

* **Hand someone a blank starter:** `make template TEMPLATE_OUT=../my-tv-template` copies the allowlisted engine and docs without any channels or baked data.

`make init` won't overwrite existing files. See [`docs/quickstart.md`](docs/quickstart.md) for the walkthrough, [`docs/authoring-channels.md`](docs/authoring-channels.md) for the channel schema, and [`docs/finding-content.md`](docs/finding-content.md) for digging through archive.org and picking decent uploads.

---

## Included 40-channel lineup

Channel numbers are grouped by genre (`01` to `40`), with genre-matched station-ID music beds:

| Dial | Cluster | Channels |
| :--- | :--- | :--- |
| **01-04** | Era & Late Night | `01 3AM` (infomercials), `02 80S`, `03 90S`, `04 Y2K` |
| **05-07** | Classic & British TV | `05 BRITISH`, `06 GOLDEN HOUR`, `07 SOAP` (611 episodes) |
| **08-12** | Kids, Comedy & Games | `08 SATURDAY MORNING`, `09 TOON`, `10 GAMESMASTER` (209 clips from one upload), `11 COMEDY CLUB`, `12 GAME` |
| **13-16** | Drama & Cinema | `13 DTEC`, `14 FILMS`, `15 KUNG`, `16 WEST` |
| **17-21** | Docs, Science & Nature | `17 COMPUTER CHRONICLES`, `18 EPHEMERA THEATRE`, `19 SCI`, `20 WILD`, `21 TRAIN` |
| **22-26** | Sci-Fi & Horror | `22 SCIFI`, `23 XFILE`, `24 AMB`, `25 SCRM`, `26 SHOK` |
| **27-29** | Fitness & Sport | `27 FIT`, `28 SK8`, `29 SPRT` |
| **30-33** | Music & Live Concerts | `30 MUSC`, `31 MTV 80S`, `32 MTV 90S`, `33 STAGE` (43 full concerts) |
| **34-40** | News, Public Access & Ads | `34 NEWS` (560 newsreels), `35 NIGHT SHIFT`, `36 NITE`, `37 PBA`, `38 RRUN`, `39 ADS`, `40 TOYS` |

---

## Build or deploy with an AI agent

Point your coding agent (Claude Code, Codex, Gemini CLI, etc.) at this repo and give it one of these prompts. It'll work out the rest from `AGENT.md`.

**Deploy this network as-is:**

> Read `AGENT.md` in this repository. Deploy the committed NeonStarTV network
> exactly as it is: assemble `dist/`, serve it, and prove the guide and a channel
> play in a browser. Do not run `init`, rebake, or edit channels unless I ask.

**Build your own network:**

> Read `AGENT.md` and `docs/finding-content.md` in this repository. Build me my
> own NeonStarTV network: choose a name and branding in `site.yaml`, replace the
> channels with six to ten coherent themes from archive.org, verify every item by
> reading its metadata (playable `.mp4`/`.m4v`, sensible duration), bake, serve
> it, and prove the guide and at least one channel play in a browser. Change
> configuration only (do not edit the client or build source). Tell me what you
> chose and why.

[`AGENT.md`](AGENT.md) has the command reference, channel fields, bake rules and common failure modes.

---

## Watching & remote controls

Hit **TUNE IN** (or any key) on the standby screen, then drive it like a cable box:

| Input | Effect |
| ----- | ------ |
| digits (keyboard or on-screen keypad) | dial a channel number directly |
| `↑` / `↓`, `◄ CH` / `CH ►` | step through the lineup |
| `Q`, `LAST` | jump back to the previous channel |
| `X`, `SURF` | jump to a random channel |
| `Space`, `PAUSE` | freeze the picture; resuming picks up from the held frame |
| `M`, `VOL` / slider | mute or adjust volume across video and station-ID music |
| `R`, `↺ 30` | rewind 30 seconds inside the current programme |
| `L`, `LIVE` | snap back to the live edge of the shared clock |
| `I` | toggle the on-screen display (channel, now, next, progress) |
| `S`, `STATIC` | CRT snow and scanlines over the picture |
| `V`, `⛶ FULL` | fullscreen the player (controls fade after three minutes and come back on pointer or key input; `Esc` or `⛶ EXIT` leaves) |
| `F`, `☆` | favourite the channel; `Shift+F` or `★ FAVS` filters the guide to favourites |
| `/` | search channels, genres and whatever's currently airing |
| `G` / `Esc` | open the guide overlay |

Pause and rewind are client-side time-shift, so the shared schedule keeps moving underneath and the badge beside `LIVE` tells you how far behind you are. Favourites, volume, mute and CRT static are saved in `localStorage`. Hardware media keys hook into the browser Media Session API, and `manifest.webmanifest` lets you pin it as a standalone app. If an archive.org file vanishes or gets renamed after a bake, the player checks `archive.org/metadata/<id>` once to try recovering a playable file before leaving you on the retune slate with a `NEXT CHANNEL` button.

---

## How the schedule works

Every channel has a UTC anchor time and a `startIndex` into its item list. The item at `startIndex` starts at the anchor, playback steps through each item using its duration, and when it hits the end it loops back to the top.

Between programmes, the client inserts station IDs (pulled from the channel's `bumpers.copy` and `channels/_platform.yaml`) and optional `UP NEXT` block breaks. Break selection is seeded from the clock and channel ID, so two viewers watching the same channel see the same card at the same second. Station IDs play copyright-free music beds from `assets/bumpers/music/` (genre-matched on the channel half, rotating across all five tracks on the platform half).

The client syncs to the host's HTTP `Date` response header, so a device with a slightly wrong system clock still stays on schedule.

---

## Refreshing & checking media

```sh
# Re-resolve channels against archive.org (use TTLs so query channels pick up new uploads)
make publish PUBLISH_FLAGS="--query-ttl 86400 --cache-ttl 1209600"
make dist

# Probe baked archive.org media URLs with lightweight HTTP Range requests
make check-media PROBE_FLAGS="--sample 5"

# Run the offline unit test suite (172 tests)
make check
```

---

## Repo layout

| Path | Contents |
| ---- | -------- |
| `channels/` | Channel YAML files (`<id>.yaml`) and platform bumpers (`_platform.yaml`). |
| `publish/` | Stdlib publisher (`build.py`, `archiveorg.py`, `channel_tool.py`, `probe_media.py`, `init.py`, `export_template.py`, `yamlish.py`). |
| `data/` | Pre-baked lineup, manifests, episode details, site config and platform bumps. |
| `client/` | Static front end (`index.html`, `app.js`, `style.css`, `manifest.webmanifest`). |
| `assets/` | Vendored OFL fonts, SVG brand mark and copyright-free station-ID music beds. |
| `examples/` | `site.example.yaml` plus sample query and multi-file upload channels. |
| `serve.py` | Stdlib static server with accurate `Date`, chunked `Range` streaming, `ETag`/304 and `gzip`. |
| `tests/` | Offline unittest suite (172 tests). |
| `docs/` | Quickstart, content discovery, channel authoring, deployment and licensing guides. |
| `Makefile` | `publish`, `dist`, `serve`, `check`, `check-channels`, `check-media`, `init`, `new-channel`, `template`. |

---

## Licence

Source code is MIT licensed (see [`LICENSE`](LICENSE)). The bundled Orbitron and Rajdhani fonts are under the SIL Open Font License 1.1. The station-ID music tracks in `assets/bumpers/music/` are copyright-free original generations. Streamed video remains the property of its rights-holders, and per-item licence URLs are stored under `data/details/` when archive.org provides them. See [`docs/licensing.md`](docs/licensing.md) and [`NOTICE`](NOTICE).
