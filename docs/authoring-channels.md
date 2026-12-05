# Authoring channels

A channel is one file: `channels/<id>.yaml`. The filename stem is the channel `id` and has to match the `id:` field inside the file. `make publish` reads every `*.yaml` in `channels/` and bakes one channel version per file.

## File format

Channel files use a small YAML subset so the baker can parse them with stdlib Python and zero external dependencies. Supported syntax:

* `key: value` scalars;
* nested maps by indentation (two spaces);
* list items introduced by `- `;
* inline lists like `[a, b]`;
* `#` comments;
* single- or double-quoted strings.

Anything outside that subset (anchors, multi-line block scalars, flow maps) isn't supported.

## Field reference

| Field                 | Required | Meaning                                                                 |
| --------------------- | -------- | ----------------------------------------------------------------------- |
| `id`                  | yes      | Channel identifier; must match the filename stem. Used in output paths. |
| `name`                | yes      | Display name shown in the guide and dial.                               |
| `number`              | no       | Fixed dial position, e.g. `4`. Channels without one fill the lowest free numbers in filename order. |
| `color`               | yes      | Accent colour as a hex string, e.g. `"#00E5FF"`.                        |
| `family`              | no       | Free-form grouping label for related channels (e.g. `tv-series`).       |
| `description`         | no       | Short blurb for the channel.                                            |
| `logomark`            | no       | Passed straight to the client: either short text or a pixel map (see below). |
| `source.query`        | one of   | archive.org advanced-search query selecting the items.                  |
| `source.identifiers`  | one of   | Explicit list of archive.org identifiers instead of a query.            |
| `source.expand_files` | no       | `true` turns every playable video file in each item into its own programme. |
| `source.file_match`   | no       | Regex; when expanding, only matching filenames become programmes.       |
| `source.limit`        | no       | Maximum programmes the channel emits (also caps items requested from a query). |
| `source.sort`         | no       | archive.org sort expression, e.g. `'title asc'`.                        |
| `source.exclude`      | no       | List of identifiers to skip even if the search returns them.            |
| `source.overrides`    | no       | Per-identifier display fixes: `title` and/or four-digit `year`.         |
| `skim.outS`           | no       | Whole-second outro point used to trim an item's tail (see bake rules).  |
| `bumpers.copy`        | no       | Bumper captions shown between items.                                    |
| `bumpers.music`       | no       | Glob for locally served bumper music, e.g. `assets/bumpers/music/*.mp3`. |
| `schedule.anchor`     | yes      | ISO 8601 UTC instant marking the start of the channel's schedule.       |
| `schedule.start_index`| yes      | Index into the ordered item list where the anchor begins.               |

Every channel must supply exactly one of `source.query` or `source.identifiers`.

`number` is optional, though every channel in this instance sets one. Channels with an explicit number keep it; unnumbered channels fill the lowest free numbers in filename order. The final lineup sorts by number so the dial follows genre clusters instead of filenames:

```yaml
id: y2k
name: Y2K
number: 4
```

Numbers have to be positive integers and unique. Two channels claiming the same number abort the bake with both IDs named. A channel's number doesn't affect its schedule, only its dial position.

The current dial is grouped: era/access 01-04, British/TV 05-08, kids/quiz 09-12, drama/cinema 13-16, documentary/education 17-18, science/nature/horror 19-26, sport/fitness 27-29, music 30-33, news/access 34-40. Put a new channel inside its cluster and renumber the rest of that block; sticking it on 41 breaks the grouping.

Archive.org items often miss a real release year, and upload titles leak rip metadata into the guide. `source.overrides` fixes the displayed title and year without changing the source or media URL:

```yaml
source:
  identifiers:
    - saved-by-the-bell-s-1e-4-network-version-ltv-2-ntsc
  overrides:
    saved-by-the-bell-s-1e-4-network-version-ltv-2-ntsc:
      title: "Saved by the Bell"
      year: 1989
```

Keys must appear in `source.identifiers`; unknown identifiers abort the bake. Each override only accepts `title` and/or `year` (non-blank title, four-digit year). Omitted fields keep the archive values.

## Pixel logomarks

The guide draws a small mark next to each channel name. Give a channel a pixel map and the client renders it cell by cell, tinted from the channel's `color`:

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

`rows` must be a square grid (every row a string of the same length). Each cell is one of: `.` (empty), `c` (channel colour), `d` (dark shade), `l` (light shade), `k` (dark ink), `g` (accent). Anything else counts as empty. If `logomark` is omitted or malformed, the channel just shows its name.

## Platform bumpers

`channels/_platform.yaml` isn't a channel. When present, its `bumps.copy` list gets baked into `data/platform/<platform-id>.json` and used for the network-level station IDs between programmes. Any file starting with `_` is skipped by the channel loop.

```yaml
bumps:
  copy:
    - "you are watching NEONSTAR TV."
    - "keep the tape rolling."
  music: assets/bumpers/music/*.mp3
```

`bumps.music` takes one glob or a list of globs, resolved relative to the checkout root. Every file must live under `assets/bumpers/music/` (the client prefixes that directory automatically). Paths outside it get ignored with a warning, and so does a glob matching nothing. Matches sort alphabetically, and each track's title comes from its filename with any leading `01 - ` track number stripped.

Platform music beds both halves of a break when a channel doesn't set its own pool. A channel with its own `bumpers.music` uses that on the channel half and the platform pool on the platform half. Music files copy into `dist/assets/` during `make dist` and serve with Range support like everything else.

## One item, many recordings

Plenty of archive.org uploads pack many video files into one item (a whole series, plus promos, adverts and extras). By default a channel takes one video file per item (the preferred `.mp4`, or `.m4v` when there's no `.mp4`), which on a multi-file upload just gives you whichever file comes first.

Set `expand_files: true` and every playable video file in the item becomes its own programme:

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

That single identifier bakes **209 programmes / ~47 hours**: 37 Channel 4 promos, 118 Gamesmaster recordings (S1-S7 in order), an ITV Knightmare promo and 53 TV adverts.

Rules:

* **Title:** taken from the filename minus extension, so `Gamesmaster (S1 - E01) John Fashanu.mp4` reads as `Gamesmaster (S1 - E01) John Fashanu`. Usually much better than the item title, which tends to just be the series name.
* **Episode-code-only files:** files like `S01E07 - Episode 07 [dummy].mp4` get the item's title put in front with any trailing season range stripped (`Celebrity DeathMatch Season 1-6` becomes `Celebrity DeathMatch - S01E07`). A redundant `Episode 07` gets dropped; a real episode title after the code (`S1E3 - EMERGENCY ONLY`) stays as uploaded, and a series name that's just a bare identifier (`OutofThi1954`) isn't prefixed.
* **Order:** coded episodes sort numerically (`S01E02`, `1x02`), followed by uncoded filenames alphabetically. Deterministic, so every viewer sees the same running order.
* **Duration:** each file's own `length`, rounded to whole seconds.
* **`file_match`:** narrows the set with a regex matched against filenames. For an episodes-only channel from the same upload:

  ```yaml
  source:
    identifiers: [GamesmasterS4E18GamesmasterGoreSpecialRetailVersion]
    expand_files: true
    file_match: 'Gamesmaster \(S\d+ - E\d+\)'
    limit: 100
  ```

* **`limit`:** caps the total number of programmes emitted. Expansion produces far more programmes than items, so raise it (`limit: 250` above) or the channel gets cut short.
* `skim.outS` only applies to single-file channels; with `expand_files` it's ignored.
* Duplicate derivatives (`film.mp4` and `film.ia.mp4`, or `_512kb` transcodes beside a base MP4) count once.
* Because titles come from filenames, a sloppy upload shows up in the guide as `IMG_2116`. Check the filenames of a candidate item (or filter them with `file_match`) before trusting it.

## Getting usable items out of a search

Most archive.org collections mix video with images, audio and documents, and items without a playable video file get skipped. Adding a format filter to the query raises the hit rate massively (on the collections shipped here it takes it from roughly half to nearly all of them):

```yaml
source:
  query: 'mediatype:movies AND collection:prelinger AND format:MPEG4'
```

`format:MPEG4` matches the h.264 derivative most items carry; `format:"h.264"` is equivalent.

Search syntax, collection browsing and metadata checks are in [`finding-content.md`](finding-content.md). Always check `files[]` before trusting an item; the baker only uses files with a playable extension and positive `length`.

## Picking the best version

For a single-programme channel the baker takes **one video file per item**, in this order:

1. `.mp4` whose archive.org format is `h.264` or `MPEG4`;
2. `.m4v` whose format is `h.264` or `MPEG4`;
3. any other `.mp4`;
4. anything else playable.

`.mp4` wins because archive.org's browser-sized derivative is the `.mp4`, whereas the `.m4v` beside it is often the huge uploaded original. `film.mp4` and `film.ia.mp4` count once.

When the same programme exists as **two separate uploads**, the baker can't rank them. Pick the better one yourself:

* keep the upload whose description matches the right broadcast, episode or cut;
* compare `length` (a short file is a clip, not the full programme);
* prefer a normal-sized h.264 derivative over a multi-gigabyte interlaced capture;
* drop the loser with `source.exclude` on a query channel, or omit it from an identifier list;
* for expanded uploads, prefer clean per-episode filenames, or filter with `source.file_match`.

## Renaming

* **Network:** edit `site.yaml` (`name`, `logo_sub`, `tagline`, `standby_lede`, `source_label`, `accent`, `accent2`, `skin`, `reactions`) and re-bake.
* **Channel:** edit `name:` and `number:` inside `channels/<id>.yaml`. Renaming the file/`id` creates a new channel identity with a fresh version history, so just change `name` when only the label is wrong.
* **Programme:** derived from the upload by default (item title for single-file channels; filename for expanded channels). Use `source.overrides` to fix the displayed `title` and/or four-digit `year` per archive.org identifier. For expanded multi-file uploads, `overrides` sets the series prefix and year while individual episode titles come from the filenames (use `source.file_match` to filter out messy files). See "Item titles and descriptions" below for the automatic cleanup.

## Bake rules

Invariants the baker enforces and the client depends on:

* **Duration:** taken from archive.org metadata (`files[].length`, float seconds) and rounded to an integer. Must be an `int > 0`; items without a resolvable duration get skipped with a warning on stderr.
* **`outS`:** when present, must be an `int` with `0 < outS < duration`. Marks where playback stops inside the item rather than running to the end.
* **`epochMs`:** integer milliseconds parsed from `schedule.anchor`, an ISO 8601 instant ending in `Z` (UTC), e.g. `2026-01-01T00:00:00Z`.
* **`startIndex`:** `schedule.start_index`, which must fall inside the channel's baked item list.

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

Each channel has a version number `v`, starting at `1`. Re-baking with identical content reuses the current version so `make publish` doesn't churn the tree. When items, bumpers or descriptions change, the version bumps and old files are cleaned up.

`lineup.json` lists versions newest-first and the client reads `versions[0]`. Only the current version stays on disk by default; pass `--keep-versions N` to keep history if you ever want to roll a channel back.

## Item titles and descriptions

Uploader metadata gets cleaned before hitting the guide:

* **Descriptions:** archive.org descriptions often contain HTML (`font`, `span`, inline styles, YouTube boilerplate). Tags are stripped, entities decoded twice (for double-escaped uploads), whitespace collapsed and length capped so the UI only ever gets plain text.
* **Titles:** markup and trailing media extensions (`.mp4`, `.wmv`, etc.) are dropped, so `JSC-509 Apollo 9-Three To Make Ready.wmv` becomes `JSC-509 Apollo 9-Three To Make Ready`.
* **Unlabelled reels:** some archive.org items have nothing but a reel number in their metadata. Those get labelled `Untitled 0006251` instead of showing bare digits.

## Baking one channel at a time

```sh
python3 publish/build.py --channels channels --out data --cache .cache --only computer-chronicles
```

`--only` bakes just the named channel (repeatable). Omitting it bakes every channel in `channels/`. The baker caches archive.org responses under `--cache`, so re-runs are fast; add `--offline` to refuse network access and work strictly from cache.
