# NeonStarTV

NeonStarTV is a self-hosted channel guide for archive TV. It bakes Internet
Archive collections into channels that all run off a single shared clock, so every
screen showing the guide agrees on what is on right now. The result is a static
site: a classic TV-guide grid of channels and time slots, where picking a channel
starts the currently-airing item at the correct playback offset instead of at the
beginning. There is no accounts system, no server-side database and no feed to
poll — just a directory of generated JSON and a set of channel definition files
you own.

## Make it yours

Branding and channels are configuration, not source edits. Stand up your own
network in three commands:

```sh
make init NAME="My TV"                                 # site.yaml + a starter channel
make new-channel FROM=https://archive.org/details/<id> # add a channel from an item
make template TEMPLATE_OUT=../my-tv-template           # export a clean starter tree
```

`make init` writes `site.yaml` (name, straplines, colours, reactions) and one
ready-to-watch channel; `make new-channel` writes a channel file from an
archive.org URL or identifier; `make template` exports this tree without the
instance’s `channels/` and `data/`, ready to release or hand to someone else.

See [`docs/quickstart.md`](docs/quickstart.md) for the newcomer walkthrough and
[`AGENT.md`](AGENT.md) for the command reference an AI agent can follow.

## Build your own with an agent

You can hand the whole job to an AI coding agent (Claude Code, Codex, omp, …).
Point it at this repository and tell it to build its own network:

> Read `AGENT.md` and `docs/finding-content.md` in this repository. Build me my
> own NeonStarTV network: choose a name and branding in `site.yaml`, source six to
> ten coherent channels from archive.org, verify every item by reading its
> metadata (playable `.mp4`/`.m4v`, sensible duration), bake, serve it, and prove
> the guide and at least one channel play in a browser. Change configuration only
> — do not edit the client or build source. Tell me what you chose and why.

`AGENT.md` is written for the agent: commands, the channel field reference, bake
rules and the failure modes to check first. [`docs/finding-content.md`](docs/finding-content.md)
covers searching archive.org, reading item metadata, and choosing between several
uploaded versions of the same programme. [`docs/authoring-channels.md`](docs/authoring-channels.md)
is the full schema.

## Quickstart

```sh
make publish   # bake channels into data/
make dist      # assemble the static tree in dist/
make serve     # serve dist/ at http://127.0.0.1:8899/
make install-agents  # always-on LAN instance: serve at login, rebake nightly
```

`make publish` fetches item metadata from archive.org and writes the manifests,
details and lineup. `make dist` copies the client, assets and generated data
into `dist/`. `make serve` runs a small stdlib web server so you can open the
guide locally.

## How the schedule works

Each channel has an anchor time and a `startIndex` into its ordered item list.
That pair defines the channel's schedule: the item at `startIndex` begins at
the anchor, and playback advances item by item using each item's own duration.
When the list runs out it wraps back to the first item and keeps going.

Between items the engine interleaves **station IDs** — short cards drawn from the
channel's own `bumpers.copy` list, or from the platform pool — and optionally a
**block break** with an `UP NEXT` card. Those are scheduled deterministically from
the same clock and the channel seed, so every viewer sees the same card at the same
moment. Channels that define no `bumpers` block simply play their items back to back.

Because every channel is anchored and advanced from the same wall clock, the
guide is deterministic — given the current time, there is exactly one correct
answer for what every channel is playing and how far into that item it is. The
client syncs its clock to the `Date` header it receives, so a browser with a
wrong local clock still lines up with the schedule.

## Watching

The guide is the interface, and the player behaves like a cable box rather than a
media player. Tune in, then:

| Input | Effect |
| ----- | ------ |
| digits (keyboard or on-screen keypad) | dial a channel number directly |
| `↑` / `↓`, `◄ CH` / `CH ►` | step through the line-up |
| `Space`, `PAUSE` | freeze the picture; resuming continues from the held frame |
| `R`, `↺ 30` | rewind thirty seconds within the programme that is on air |
| `L`, `LIVE` | jump back to the live edge of the shared clock |
| `I` | on-screen display: channel, now, next, position |
| `S`, `STATIC` | CRT snow and scanlines over the picture |
| `V`, `⛶ FULL` | fullscreen the player; the transport row stays on screen, `Esc` (or `⛶ EXIT`) leaves |
| `F`, `☆` | favourite the channel; `★ FAVS` filters the guide to favourites |
| `G` / `Esc` | open the guide overlay |

Pause and rewind are client-side time-shift, not server-side DVR: the schedule
keeps running on the shared clock, and the badge next to `LIVE` reports how far
behind it you are. Favourites and the snow toggle are stored in `localStorage`.

## Repo layout

| Path                 | Contents                                                        |
| -------------------- | --------------------------------------------------------------- |
| `channels/`          | Channel definition files (`<id>.yaml`) — the schedule source.    |
| `publish/build.py`   | Bakes channels into `data/`; fetches archive.org metadata.       |
| `data/`              | Generated lineup, manifests, details and platform bumps.         |
| `client/`            | The static front end (guide UI, player).                         |
| `assets/`            | Fonts and brand assets.                                          |
| `serve.py`           | Stdlib static server with accurate `Date` and range requests.    |
| `publish/nightly.py` | Bakes and swaps in a fresh release without touching `data/`.     |
| `publish/launchd.py` | Installs the serve + nightly-bake LaunchAgents.                 |
| `tests/`             | Test suite.                                                      |
| `docs/`              | Quickstart, content discovery, channel authoring, deployment and licensing. |
| `Makefile`           | `publish`, `dist`, `serve`, `refresh`, `install-agents`, `check`. |
| `brag-output-2026-10-16-221101/` | Launch video, GIF, poster, share copy and its HyperFrames source. |

## Launch video

`brag-output-2026-10-16-221101/brag.mp4` is the 18-second launch film
(1920×1080, 30 fps) built with HyperFrames from the real guide UI and a real
GAMESMASTER frame off archive.org. `brag.jpg` is the poster, baked in as frame
zero so every player grabs the same thumbnail; `brag.gif` is the same film as a
960×540 looping GIF (216 frames, 6.7 MB) for places that will not take a video;
`share-copy.txt` is the caption to post with it. The editable source is
`composition/` — `make` targets do not touch it.

## Authoring your own channel

Add a `<id>.yaml` file under `channels/`, run `make publish`, and the channel
appears in the guide. The channel file names the archive.org query or
identifiers, the display name and colour, the optional dial `number`, and the
schedule anchor. See [`docs/authoring-channels.md`](docs/authoring-channels.md)
for the full field reference and the bake rules, and
[`docs/finding-content.md`](docs/finding-content.md) for finding items and picking
the best uploaded version.

## Deploy

`dist/` is a plain static tree: copy it to any static host (a CDN, object
storage, a web server, or a local directory) and point the host at it. Nothing
runs server-side. The host's own `Date` response header becomes the clock the
client syncs to, so make sure it is accurate. See
[`docs/deploy.md`](docs/deploy.md).

## Licence

Source code is MIT licensed (see `LICENSE`). The bundled Orbitron and Rajdhani
fonts are under the SIL Open Font License 1.1. Streamed media remains the
property of its rights-holders; per-item licence URLs are recorded under
`data/details/`. See [`docs/licensing.md`](docs/licensing.md) and `NOTICE`.
