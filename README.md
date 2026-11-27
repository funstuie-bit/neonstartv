# NeonStarTV

NeonStarTV is a self-hosted channel guide for archive TV. It bakes Internet
Archive collections into channels that all run off a single shared clock, so every
screen showing the guide agrees on what is on right now. The result is a static
site: a classic TV-guide grid of channels and time slots, where picking a channel
starts the currently-airing item at the correct playback offset instead of at the
beginning. There is no accounts system, no server-side database and no feed to
poll — just a directory of generated JSON and a set of channel definition files
you own.

This repository is a **complete instance**, not a starter: `channels/` and the
baked `data/` are committed, so a fresh clone serves this network’s 40-channel
lineup without baking anything. Branding falls back to the built-in NeonStarTV
defaults; add a `site.yaml` only when you want to change them. A starter export
(no channels, no data) is produced by `make template`; the instructions below
cover both.

## Run it as-is

```sh
make dist && make serve     # http://127.0.0.1:8899/
```

`data/` is already baked, so `make dist` only assembles the static tree from it;
nothing is fetched and archive.org is only contacted when a programme plays.
If `channels/` and `data/` are missing, this is a starter export — scaffold first
(see [Make it your own](#make-it-your-own)).

## Refresh the lineup

```sh
make publish    # re-resolve every channel against archive.org, rewrite data/
make dist       # assemble the new tree
```

Query channels can gain or lose items between bakes, so re-run `make publish`
with `--query-ttl` / `--cache-ttl` when you want the guide to pick up archive.org
changes (e.g. `make publish PUBLISH_FLAGS="--query-ttl 86400 --cache-ttl 1209600"`).
Run `make check-media` (or `make check-media PROBE_FLAGS="--sample 5"`) to probe
baked archive.org URLs with lightweight HTTP Range requests.

## Make it your own

Branding and channels are configuration, not source edits.

* **Keep the lineup, rebrand it** — add a `site.yaml` (`name`, straplines,
  colours, skin), then `make publish`. Without one, the built-in NeonStarTV
  defaults apply.
* **Keep only what you like** — delete unwanted `channels/<id>.yaml` files, then
  `make publish`.
* **Start clean** — remove the instance and scaffold:

  ```sh
  rm -rf channels data dist
  make init NAME="My TV"
  make new-channel FROM=https://archive.org/details/<id>
  make publish && make dist && make serve
  ```

* **Hand someone a starter** — `make template TEMPLATE_OUT=../my-tv-template`
  exports this tree without `channels/` or `data/`.

`make init` writes `site.yaml` and a starter channel; it never overwrites an
existing file. See [`docs/quickstart.md`](docs/quickstart.md) for the walkthrough
and [`AGENT.md`](AGENT.md) for the command reference an AI agent can follow.

## Build or deploy with an agent

Point an AI agent (Claude Code, Codex, omp, …) at this repository and say which
job you want.

**Deploy this network as-is:**

> Read `AGENT.md` in this repository. Deploy the committed NeonStarTV network
> exactly as it is: assemble `dist/`, serve it, and prove the guide and a channel
> play in a browser. Do not run `init`, rebake, or edit channels unless I ask.

**Build your own:**

> Read `AGENT.md` and `docs/finding-content.md` in this repository. Build me my
> own NeonStarTV network: choose a name and branding in `site.yaml`, replace the
> channels with six to ten coherent themes from archive.org, verify every item by
> reading its metadata (playable `.mp4`/`.m4v`, sensible duration), bake, serve
> it, and prove the guide and at least one channel play in a browser. Change
> configuration only — do not edit the client or build source. Tell me what you
> chose and why.

`AGENT.md` is written for the agent: commands, the channel field reference, bake
rules and the failure modes to check first. [`docs/finding-content.md`](docs/finding-content.md)
covers searching archive.org, reading item metadata, and choosing between several
uploaded versions of the same programme. [`docs/authoring-channels.md`](docs/authoring-channels.md)
is the full schema.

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
Breaks can carry music from `assets/bumpers/music/`; the platform pool beds both
halves of a station ID, and a channel can point at its own tracks with
`bumpers.music`.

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
| `/` | search channels, genres, and currently airing programme titles |
| `G` / `Esc` | open the guide overlay |

Pause and rewind are client-side time-shift, not server-side DVR: the schedule
keeps running on the shared clock, and the badge next to `LIVE` reports how far
behind it you are. Favourites, volume, mute and the snow toggle are stored in
`localStorage`, hardware media keys integrate via the browser Media Session API,
and the bundled `manifest.webmanifest` allows installing NeonStarTV as a
standalone app. If a baked archive.org filename disappears after a bake, the
player checks `archive.org/metadata/<id>` once to re-resolve a playable file
before showing the retune slate with a quick `NEXT CHANNEL` button.

## Repo layout

| Path                 | Contents                                                        |
| -------------------- | --------------------------------------------------------------- |
| `channels/`          | Channel definition files (`<id>.yaml`) — the schedule source.    |
| `publish/build.py`   | Bakes channels into `data/`; fetches archive.org metadata.       |
| `data/`              | Generated lineup, manifests, details and platform bumps.         |
| `client/`            | The static front end (guide UI, player).                         |
| `assets/`            | Fonts and brand assets.                                          |
| `serve.py`           | Stdlib static server with accurate `Date`, chunked range requests, `ETag`/304 and gzip. |
| `tests/`             | Test suite.                                                      |
| `docs/`              | Quickstart, content discovery, channel authoring, deployment and licensing. |
| `Makefile`           | `publish`, `dist`, `serve`, `check`, `check-media`, `template`.  |

## Authoring your own channel

Add a `<id>.yaml` file under `channels/`, run `make publish`, and the channel
appears in the guide. The channel file names the archive.org query or
identifiers, the display name and colour, the dial `number`, and the schedule
anchor. Dial numbers are grouped by genre rather than filename, so place a new
channel inside its cluster and renumber that block. See
[`docs/authoring-channels.md`](docs/authoring-channels.md) for the full field
reference and the bake rules, and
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
