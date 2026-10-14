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
| `color`               | yes      | Accent colour as a hex string, e.g. `"#00E5FF"`.                         |
| `family`              | no       | Free-form grouping label for related channels (e.g. `tv-series`).        |
| `description`         | no       | Own-words blurb for the channel.                                         |
| `logomark`            | no       | Mark passed straight through to the client — either a short text mark, or a pixel map (see below).  |
| `source.query`        | one of   | archive.org advanced-search query selecting the items.                   |
| `source.identifiers`  | one of   | Explicit list of archive.org identifiers instead of a query.             |
| `source.limit`        | no       | Maximum number of items to request (defaults are applied by the baker).  |
| `source.sort`         | no       | archive.org sort expression, e.g. `'title asc'`.                         |
| `source.exclude`      | no       | List of identifiers to skip even if the search returns them.             |
| `skim.outS`           | no       | Whole-second outro point used to trim an item's tail (see bake rules).   |
| `bumpers.copy`        | no       | Own-words bumper captions shown between items.                           |
| `bumpers.music`       | no       | Glob for locally served bumper music, e.g. `assets/bumpers/music/*.mp3`. |
| `schedule.anchor`     | yes      | ISO 8601 UTC instant marking the start of the channel's schedule.        |
| `schedule.start_index`| yes      | Index into the ordered item list at which the anchor begins.             |

Every channel must supply exactly one of `source.query` or
`source.identifiers`.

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
```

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

The baker assigns each channel a version number `v`, starting at `1` and
incrementing when a previous output directory already exists for that channel.
Old versions are kept so the guide can roll forward without invalidating what
clients have already cached: the lineup lists every version with its epoch and
effective time, newest last.

## Before and after

```sh
python3 publish/build.py --channels channels --out data --cache .cache --only computer-chronicles
```

`--only` bakes just the named channel (repeatable). Omitting it bakes every
channel in `channels/`. The baker caches every archive.org response under
`--cache`, so re-runs are cheap; add `--offline` to refuse network access
entirely and work from the cache alone.
