# Authoring channels

A channel is one file: `channels/<id>.yaml`. The filename stem is the channel
`id` and must match the `id:` field inside the file. `make publish` reads every
`*.yaml` in `channels/` and bakes one channel version per file.

## File format

Channel files use a small YAML subset, so the baker can parse them without a
third-party library. Supported syntax:

* `key: value` scalars;
* nested maps by indentation (two spaces);
* list items introduced by `- `;
* inline lists like `[a, b]`;
* `#` comments;
* single- or double-quoted strings.

Anything outside that subset (anchors, multi-line block scalars, flow maps) is
not supported.

## Field reference

| Field                 | Required | Meaning                                                                 |
| --------------------- | -------- | ----------------------------------------------------------------------- |
| `id`                  | yes      | Channel identifier; must match the filename stem. Used in output paths.  |
| `name`                | yes      | Display name shown in the guide and the channel dial.                    |
| `number`              | no       | Fixed dial position, e.g. `4`. Channels without one fill the lowest free numbers in filename order. |
| `color`               | yes      | Accent colour as a hex string, e.g. `"#00E5FF"`.                         |
| `family`              | no       | Free-form grouping label for related channels (e.g. `tv-series`).        |
| `description`         | no       | Own-words blurb for the channel.                                         |
| `logomark`            | no       | Mark passed straight through to the client — either a short text mark, or a pixel map (see below).  |
| `source.query`        | one of   | archive.org advanced-search query selecting the items.                   |
| `source.identifiers`  | one of   | Explicit list of archive.org identifiers instead of a query.             |
| `source.expand_files` | no       | `true` turns every playable video file in each item into its own programme (see below). |
| `source.file_match`   | no       | Regex; when expanding, only matching file names become programmes.        |
| `source.limit`        | no       | Maximum programmes the channel emits (also caps items requested from a query). |
| `source.sort`         | no       | archive.org sort expression, e.g. `'title asc'`.                         |
| `source.exclude`      | no       | List of identifiers to skip even if the search returns them.             |
| `source.overrides`    | no       | Per-identifier display fixes: `title` and/or four-digit `year`.          |
| `skim.outS`           | no       | Whole-second outro point used to trim an item's tail (see bake rules).   |
| `bumpers.copy`        | no       | Own-words bumper captions shown between items.                           |
| `bumpers.music`       | no       | Glob for locally served bumper music, e.g. `assets/bumpers/music/*.mp3`. |
| `schedule.anchor`     | yes      | ISO 8601 UTC instant marking the start of the channel's schedule.        |
| `schedule.start_index`| yes      | Index into the ordered item list at which the anchor begins.             |

Every channel must supply exactly one of `source.query` or `source.identifiers`.

`number` is optional, but every channel in this instance sets one. Channels with an
explicit number keep it; channels without one fill the lowest free numbers in
filename order. The final lineup is sorted by number, so the dial can follow genre
clusters instead of filenames:

```yaml
id: y2k
name: Y2K
number: 4
```

Numbers must be positive integers and unique — two channels claiming the same
number abort the bake with both ids named. A channel's number does not affect its
schedule; it only decides the dial position.

The current dial is grouped: era/access 01–04, British/TV 05–08, kids/quiz 09–12,
drama/cinema 13–16, documentary/education 17–18, science/nature/horror 19–26,
sport/fitness 27–29, music 30–33, news/access 34–40. Put a new channel inside its cluster and renumber
the rest of that block; appending it to 41 breaks the grouping.

Archive.org items often lack a real release year, and upload titles leak rip
metadata into the guide. `source.overrides` fixes the displayed title and year
without changing the source or the media URL:

```yaml
source:
  identifiers:
    - saved-by-the-bell-s-1e-4-network-version-ltv-2-ntsc
  overrides:
    saved-by-the-bell-s-1e-4-network-version-ltv-2-ntsc:
      title: "Saved by the Bell"
      year: 1989
```

Keys must appear in `source.identifiers`; unknown identifiers abort the bake.
Each override accepts only `title` and/or `year`; a title must be non-blank and a
year must be four digits. Omitted fields keep the archive values.

## Pixel logomarks

The guide draws a small monochrome mark next to each channel name. Give a channel
a pixel map and the client renders it cell by cell, tinted from the channel's
`color`:

```yaml
logomark:
  type: pixel
  rows:
    - "..cccc.."
    - ".cccccc."
    - "cc.cc.cc"
    - "cccccccc"
    - ".cccccc."
    - "..cccc.."
```

`rows` must be a square grid (all rows the same length, all rows a string). Each
cell is one of: `.` (empty), `c` (channel colour), `d` (dark shade), `l` (light
shade), `k` (dark ink), `g` (accent). Anything else is treated as empty. If
`logomark` is omitted or malformed, the channel simply shows its name.

## Platform bumpers

`channels/_platform.yaml` is not a channel. If present, its `bumps.copy` list is
baked into `data/platform/<platform-id>.json` and used as the network-level station
IDs that appear between channels. Any file whose name starts with `_` is skipped by
the channel loop.

```yaml
bumps:
  copy:
    - "you are watching NEONSTAR TV."
    - "keep the tape rolling."
  music: assets/bumpers/music/*.mp3
```

`bumps.music` is one glob or a list of globs, resolved relative to the checkout
root. Every file must live under `assets/bumpers/music/` (the client prefixes that
directory automatically); paths outside it are ignored with a warning, as is a
glob that matches nothing. Matches are sorted, and each track's title comes from
its filename with a leading `01 - ` track number removed.

Platform music plays under both halves of a break: it beds the channel-side
station ID as well as the platform ID. A channel that sets its own
`bumpers.music` uses that pool on the channel side and the platform pool on the
platform side. Music files are copied into `dist/assets/` by `make dist` and
served with Range support, like every other asset.

## One item, many recordings

A lot of archive.org uploads are **one item containing many video files** — a whole
series in a single item, plus promos, adverts and extras. By default a channel takes
one video file per item (the preferred `.mp4`, or `.m4v` when the upload has no
`.mp4`), which for such an upload means you get whichever file happens to come first.

Set `expand_files: true` and every playable video file in the item becomes its own
programme:

```yaml
id: gamesmaster
name: GAMESMASTER
color: "#B6FF3C"
source:
  identifiers: [GamesmasterS4E18GamesmasterGoreSpecialRetailVersion]
  expand_files: true
  limit: 250        # 209 playable files live in that upload
schedule:
  anchor: 2026-01-01T00:00:00Z
  start_index: 0
```

That single identifier bakes **209 programmes / ~47 hours**: 37 Channel 4 promos,
118 Gamesmaster recordings (S1–S7 in order), an ITV Knightmare promo and 53 TV
adverts.

Rules:

* **Title** comes from the file name with the extension removed, so
  `Gamesmaster (S1 - E01) John Fashanu.mp4` reads as
  `Gamesmaster (S1 - E01) John Fashanu`. That is usually better than the item's own
  title, which tends to be just the series name.
* **Episode-code-only files** such as `S01E07 - Episode 07 [dummy].mp4` get the
  item's own title in front, with any trailing season range removed:
  `Celebrity DeathMatch Season 1-6` yields `Celebrity DeathMatch - S01E07`. A
  redundant `Episode 07` is dropped because the code says it; a real title after
  the code (`S1E3 - EMERGENCY ONLY`) is left exactly as uploaded, and so is a
  series name that is really the identifier (`OutofThi1954`).
* **Order** is by file name, case-insensitively — which for this upload gives
  promos, then episodes in series order, then adverts. It is deterministic, so every
  viewer sees the same running order.
* **Duration** comes from each file's own `length`, rounded to whole seconds.
* **`file_match`** narrows the set with a regex, applied to file names. For an
  episodes-only channel from the same upload:

  ```yaml
  source:
    identifiers: [GamesmasterS4E18GamesmasterGoreSpecialRetailVersion]
    expand_files: true
    file_match: 'Gamesmaster \(S\d+ - E\d+\)'
    limit: 100
  ```

* **`limit`** caps the total number of programmes the channel emits. Expansion can
  produce far more programmes than items, so raise it (`limit: 250` above) or the
  channel will be truncated.
* `skim.outS` applies to single-file channels; with `expand_files` it is ignored,
  since each recording would need its own trim point.
* Files published twice by archive.org (`film.mp4` and `film.ia.mp4`) are counted
  once.
* Because the title is the file name, a sloppily uploaded item shows up in the
  guide exactly as it was named — `IMG_2116.mp4` becomes `IMG_2116`. Check the
  file names of a candidate item (or give it a `file_match` that excludes the
  junk) before trusting the upload.

## Getting usable items out of a search

Most archive.org collections mix video with images, audio and documents, and items
without a playable video file are skipped by the baker. Adding a format filter to
the query raises the yield substantially — on the collections shipped here it goes
from roughly half the sampled items to every one of them:

```yaml
source:
  query: 'mediatype:movies AND collection:prelinger AND format:MPEG4'
```

`format:MPEG4` matches the h.264 derivative most items carry; `format:"h.264"` is
an equivalent spelling.

Search syntax, collection browsing and metadata inspection are covered in
[`finding-content.md`](finding-content.md). Check the candidate item's `files[]`
list before trusting it; the baker can only use a file with a playable extension
and a positive `length`.

## Picking the best version

For a single-programme channel the baker takes **one video file per item**, by
this preference order:

1. `.mp4` whose archive.org format is `h.264` or `MPEG4`;
2. `.m4v` whose format is `h.264` or `MPEG4`;
3. any other `.mp4`;
4. anything else playable.

The `.mp4` wins because archive.org's browser-sized derivative is the `.mp4`, while
the `.m4v` beside it is usually the much larger uploaded original. `film.mp4` and
`film.ia.mp4` are the same file and count once.

When the same programme exists as **two separate uploads**, the baker has no way to
rank them. Choose deliberately:

* keep the upload whose description identifies the right broadcast, episode or cut;
* compare `length` — a short version is a clip, not the programme;
* prefer a normal-sized h.264 derivative over a multi-gigabyte interlaced capture;
* drop the other with `source.exclude` on a query channel, or omit it from an
  identifier list;
* for expanded uploads, prefer clean per-episode file names, or filter with
  `source.file_match`.

## Renaming

* **Network** — `site.yaml` fields (`name`, `logo_sub`, `tagline`, `standby_lede`,
  `source_label`, `accent`, `accent2`, `skin`, `reactions`). Re-bake to apply.
* **Channel** — `name:` and `number:` inside `channels/<id>.yaml`. Renaming the
  file/`id` creates a new channel identity with a fresh version history; if only
  the label is wrong, change `name`.
* **Programme** — derived from the upload by default (item title for single-file
  channels; file name for expanded channels). Use `source.overrides` to fix the
  displayed `title` and/or four-digit `year` per archive.org identifier; for
  expanded multi-file uploads, `overrides` sets the series prefix and year while
  individual file titles come from the filenames (use `source.file_match` to
  filter out messy files). See “Item titles and descriptions” below for the
  automatic cleanup applied.

## Bake rules

These are the invariants the baker enforces and the client relies on:

* **Duration** — taken from archive.org item metadata (`files[].length`, in
  float seconds) and rounded to an integer. It MUST be an `int` greater than
  `0`; items whose duration cannot be resolved are skipped, with a warning on
  stderr.
* **`outS`** — when present it MUST be an `int` with `0 < outS < duration`. It
  marks where playback should stop inside the item rather than running to the
  end.
* **`epochMs`** — integer milliseconds parsed from `schedule.anchor`, an
  ISO 8601 instant ending in `Z` (UTC). Example:
  `2026-01-01T00:00:00Z`.
* **`startIndex`** — the `schedule.start_index` value. It MUST fall within the
  range of the channel's baked item list.

## Example

```yaml
id: computer-chronicles
name: COMPUTER CHRONICLES
color: "#00E5FF"
family: tv-series
description: "A tour of computing's early years, one episode at a time."
logomark: "CC"
source:
  query: 'mediatype:movies AND collection:computerchronicles'
  limit: 120
  sort: 'title asc'
  exclude: [some-known-bad-item]
skim:
  outS: null
bumpers:
  copy: ["Stay tuned.", "Up next."]
  music: assets/bumpers/music/*.mp3
schedule:
  anchor: 2026-01-01T00:00:00Z
  start_index: 0
```

## Versions

Each channel carries a version number `v`. A fresh channel starts at `1`. A
re-bake that produces **identical** content reuses the current version, so running
`make publish` twice does not churn the data tree; a re-bake whose items, bumpers
or descriptions actually changed bumps to the next version and the superseded files
are removed.

The lineup lists the versions newest-first, and the client reads `versions[0]` as
the active pointer. Only the current version is kept on disk by default — pass
`--keep-versions N` to retain the last N, which is what you want if you plan to
re-point a channel at an earlier version.

## Item titles and descriptions

Uploader-supplied metadata is cleaned before it reaches the guide:

* **Descriptions** — archive.org descriptions frequently contain HTML (`font`,
  `span`, inline styles, YouTube boilerplate). Tags are stripped, entities are
  decoded (twice, since some uploaders double-escape), whitespace is collapsed and
  the result is capped. The UI therefore only ever shows plain prose.
* **Titles** — markup is stripped and a trailing media extension (`.mp4`, `.wmv`,
  …) is dropped, so `JSC-509 Apollo 9-Three To Make Ready.wmv` reads as
  `JSC-509 Apollo 9-Three To Make Ready`.
* **Unlabelled reels** — some archive.org items carry no human metadata at all: the
  title, description and subject are all just the reel number. Those are labelled
  `Untitled 0006251` rather than being emitted in the guide as bare digits.

## Before and after

```sh
python3 publish/build.py --channels channels --out data --cache .cache --only computer-chronicles
```

`--only` bakes just the named channel (repeatable). Omitting it bakes every
channel in `channels/`. The baker caches every archive.org response under
`--cache`, so re-runs are cheap; add `--offline` to refuse network access
entirely and work from the cache alone.
