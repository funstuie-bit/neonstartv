# NeonStarTV

**Self-hosted linear TV built from Internet Archive video — 40 channels, 2,869 programmes, ~1,347 hours, running off one shared clock with zero dependencies.**

NeonStarTV turns Internet Archive collections and uploads into a classic cable-box TV guide. Every screen showing the guide agrees on what is on right now and starts playback at the exact live offset instead of at the beginning. There is no stream server, no accounts system, no database and nothing to install beyond Python 3.9+ — just a static directory of HTML, CSS, JavaScript, fonts and generated JSON that any web server or CDN can host.

![NeonStarTV live demo](docs/screenshots/demo.gif)

<details>
<summary>Static screenshots (program guide &amp; channel directory)</summary>

![NeonStarTV program guide and live player](docs/screenshots/guide.png)

![NeonStarTV channel directory](docs/screenshots/directory.png)

</details>

---

## Two ways to use this repo

This repository ships as a **complete, ready-to-run network**: `channels/` and the baked `data/` tree are committed, so you can either deploy the 40-channel lineup as-is or use it as a starting point for your own channels and branding.

### 1. Deploy as-is (same 40 channels & links)

```sh
git clone https://github.com/funstuie-bit/neonstartv.git
cd neonstartv
make dist && make serve     # open http://127.0.0.1:8899/
```

`data/` is already baked, so `make dist` only assembles the static site into `dist/` — nothing is fetched during build and `archive.org` is only contacted when a viewer tunes in. To host it permanently, copy `dist/` to any static web host (nginx, Caddy, Cloudflare Pages, S3/R2, Netlify, etc.). See [`docs/deploy.md`](docs/deploy.md).

### 2. Use it as a starting point (rebrand, edit, or build your own)

Everything is configuration — you never need to touch `client/` or `publish/`.

* **Rebrand the network (keep the lineup)** — copy the example config, change the name, tagline, colours or skin, and re-bake:

  ```sh
  cp examples/site.example.yaml site.yaml
  # edit site.yaml (name, tagline, accent, accent2, skin, reactions)
  make publish && make dist && make serve
  ```

* **Keep what you like, rename channels, or add your own** — each channel is one YAML file in `channels/`. Edit `name:`, `number:`, `color:` or `source:` in any file, delete channels you don't want, or generate new ones straight from archive.org:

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

* **Start from a blank slate** — export a clean starter into a fresh sibling directory (keeps your current checkout intact) and scaffold from there:

  ```sh
  make template TEMPLATE_OUT=../my-tv TEMPLATE_NAME="My TV"
  cd ../my-tv
  make init NAME="My TV"
  make new-channel FROM="https://archive.org/details/<identifier>"
  make publish && make dist && make serve
  ```

* **Export a clean starter for someone else** — `make template TEMPLATE_OUT=../my-tv-template` copies the engine and docs with no channels or baked data.

`make init` never overwrites an existing file. See [`docs/quickstart.md`](docs/quickstart.md) for the walkthrough, [`docs/authoring-channels.md`](docs/authoring-channels.md) for the full channel schema, and [`docs/finding-content.md`](docs/finding-content.md) for searching archive.org and picking the best uploaded version.

---

## Included 40-channel lineup

Dial numbers are clustered by genre (`01`–`40`) with genre-matched station-ID music beds:

| Dial | Cluster | Channels |
| :--- | :--- | :--- |
| **01–04** | Era & Late Night | `01 3AM` (infomercials), `02 80S`, `03 90S`, `04 Y2K` |
| **05–07** | Classic & British TV | `05 BRITISH`, `06 GOLDEN HOUR`, `07 SOAP` (611 episodes) |
| **08–12** | Kids, Comedy & Games | `08 SATURDAY MORNING`, `09 TOON`, `10 GAMESMASTER` (209 clips from one upload), `11 COMEDY CLUB`, `12 GAME` |
| **13–16** | Drama & Cinema | `13 DTEC`, `14 FILMS`, `15 KUNG`, `16 WEST` |
| **17–21** | Docs, Science & Nature | `17 COMPUTER CHRONICLES`, `18 EPHEMERA THEATRE`, `19 SCI`, `20 WILD`, `21 TRAIN` |
| **22–26** | Sci-Fi & Horror | `22 SCIFI`, `23 XFILE`, `24 AMB`, `25 SCRM`, `26 SHOK` |
| **27–29** | Fitness & Sport | `27 FIT`, `28 SK8`, `29 SPRT` |
| **30–33** | Music & Live Concerts | `30 MUSC`, `31 MTV 80S`, `32 MTV 90S`, `33 STAGE` (43 full concerts) |
| **34–40** | News, Public Access & Ads | `34 NEWS` (560 newsreels), `35 NIGHT SHIFT`, `36 NITE`, `37 PBA`, `38 RRUN`, `39 ADS`, `40 TOYS` |

---

## Build or deploy with an AI agent

Point any coding agent (Claude Code, Codex, Gemini CLI, …) at this repository and pick a prompt:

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
> configuration only — do not edit the client or build source. Tell me what you
> chose and why.

[`AGENT.md`](AGENT.md) is the command-first reference written for agents: bake rules, field tables, renaming rules and common failure modes.

---

## Watching & remote controls

The guide is the interface, and the player behaves like a cable box rather than a file player. Press **TUNE IN** (or any key), then:

| Input | Effect |
| ----- | ------ |
| digits (keyboard or on-screen keypad) | dial a channel number directly |
| `↑` / `↓`, `◄ CH` / `CH ►` | step through the line-up |
| `Q`, `LAST` | jump back to the previous channel watched |
| `X`, `SURF` | tune to a random channel |
| `Space`, `PAUSE` | freeze the picture; resuming continues from the held frame |
| `M`, `VOL` / slider | mute or adjust volume across video and station-ID beds |
| `R`, `↺ 30` | rewind thirty seconds within the programme that is on air |
| `L`, `LIVE` | jump back to the live edge of the shared clock |
| `I` | on-screen display: channel, now, next, position |
| `S`, `STATIC` | CRT snow and scanlines over the picture |
| `V`, `⛶ FULL` | fullscreen the player; controls fade after three minutes of playback and return on pointer or key input, `Esc` (or `⛶ EXIT`) leaves |
| `F`, `☆` | favourite the channel; `Shift+F` / `★ FAVS` filters the guide to favourites |
| `/` | search channels, genres and currently airing programme titles |
| `G` / `Esc` | open the guide overlay |

Pause and rewind are client-side time-shift, not server-side DVR: the schedule keeps running on the shared clock, and the badge next to `LIVE` reports how far behind it you are. Favourites, volume, mute and the snow toggle are saved in `localStorage`, hardware media keys integrate via the browser Media Session API, and the bundled `manifest.webmanifest` lets you install NeonStarTV as a standalone app. If a baked archive.org filename moves or disappears after a bake, the player checks `archive.org/metadata/<id>` once to recover a playable file before showing the retune slate with a quick `NEXT CHANNEL` button.

---

## How the schedule works

Each channel has an anchor time and a `startIndex` into its ordered item list. That pair defines the entire schedule: the item at `startIndex` begins at the anchor, playback advances using each item's own duration, and the list wraps seamlessly back to the start.

Between items the engine interleaves **station IDs** — short cards drawn from the channel's `bumpers.copy` and the platform pool in `channels/_platform.yaml` — plus optional `UP NEXT` block breaks. Breaks are seeded deterministically from the clock and channel ID, so every viewer sees the same card at the same instant. Station IDs play bundled copyright-free music beds from `assets/bumpers/music/` (genre-matched per channel, with the full five-track pool on the platform half).

The client syncs its clock to the host's HTTP `Date` response header, so browsers with skewed local clocks still line up with the schedule.

---

## Refreshing & checking media

```sh
# Re-resolve channels against archive.org (using cache TTLs so query channels refresh)
make publish PUBLISH_FLAGS="--query-ttl 86400 --cache-ttl 1209600"
make dist

# Probe baked archive.org media URLs with lightweight HTTP Range requests
make check-media PROBE_FLAGS="--sample 5"

# Run the offline unit test suite (167 tests)
make check
```

---

## Repo layout

| Path | Contents |
| ---- | -------- |
| `channels/` | Channel definition files (`<id>.yaml`) and platform bumpers (`_platform.yaml`). |
| `publish/` | Stdlib publisher (`build.py`, `archiveorg.py`, `channel_tool.py`, `probe_media.py`, `init.py`, `export_template.py`, `yamlish.py`). |
| `data/` | Pre-baked lineup, manifests, episode details, site config and platform bumps. |
| `client/` | Static front end (`index.html`, `app.js`, `style.css`, `manifest.webmanifest`). |
| `assets/` | Vendored OFL fonts, SVG brand mark and copyright-free station-ID music beds. |
| `examples/` | `site.example.yaml` plus sample query and multi-file upload channels. |
| `serve.py` | Stdlib static server with accurate `Date`, chunked `Range` streaming, `ETag`/304 and `gzip`. |
| `tests/` | Offline unittest suite (167 tests). |
| `docs/` | Quickstart, content discovery, channel authoring, deployment and licensing guides. |
| `Makefile` | `publish`, `dist`, `serve`, `check`, `check-channels`, `check-media`, `init`, `new-channel`, `template`. |

---

## Licence

Source code is MIT licensed (see [`LICENSE`](LICENSE)). The bundled Orbitron and Rajdhani fonts are under the SIL Open Font License 1.1. The station-ID music tracks in `assets/bumpers/music/` are copyright-free original generations. Streamed video remains the property of its rights-holders; per-item licence URLs are recorded under `data/details/`. See [`docs/licensing.md`](docs/licensing.md) and [`NOTICE`](NOTICE).
