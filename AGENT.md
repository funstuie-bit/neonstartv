# AGENT.md — set up your own NeonStarTV

You have been handed a NeonStarTV checkout and asked to stand up your own TV
network. Two things to do: **make it yours** (branding lives in `site.yaml`) and
**fill it with channels** (one YAML file each). Nothing here needs a source edit.

Every command below is stdlib Python 3.9+. Nothing has to be installed.

## Fast path

```sh
python3 publish/init.py --dir . --name "My TV"      # or: make init NAME="My TV"
python3 publish/channel_tool.py --from https://archive.org/details/<identifier>
python3 publish/channel_tool.py --check             # or: make check-channels
make publish        # bake channels into data/
make dist           # assemble dist/
make serve          # open http://127.0.0.1:8899/
```

`publish/init.py` writes `site.yaml` (branding) and `channels/first-channel.yaml`
(a ready-to-watch query channel). It never overwrites an existing file, so it is
safe to re-run.

## Make it yours

Edit `site.yaml` at the repo root. Every field is optional; a missing or invalid
value falls back to the built-in default with a warning on stderr.

| Key            | Meaning                                                       |
| -------------- | ------------------------------------------------------------- |
| `name`         | Network name shown in the guide.                              |
| `logo_sub`     | Small caption under the logo, e.g. `PROGRAM GUIDE`.           |
| `tagline`      | One-line strapline.                                           |
| `standby_lede` | Sentence shown on the standby card.                           |
| `source_label` | Where the content comes from, e.g. `ARCHIVE.ORG`.             |
| `accent`       | Primary colour, `"#RRGGBB"`.                                  |
| `accent2`      | Secondary colour, `"#RRGGBB"`.                                |
| `skin`         | `neon` or `modern`.                                           |
| `reactions`    | List of `[name, emoji]` pairs for the player's reaction bar.  |

## Add a channel

A channel is one file, `channels/<id>.yaml`, where `<id>` matches the file's
`id:` field. Two ways to create one.

### From an archive.org URL or identifier

```sh
python3 publish/channel_tool.py --from https://archive.org/details/GamesmasterS4E18GamesmasterGoreSpecialRetailVersion
python3 publish/channel_tool.py --from GamesmasterS4E18GamesmasterGoreSpecialRetailVersion
```

`--from` accepts a full `https://archive.org/details/<id>` URL (query strings and
fragments are fine) or a bare identifier. It fetches the item's metadata and writes
one channel file.

**Auto-expand:** if the item holds more than one playable video file, the tool sets
`expand_files: true` and defaults `limit` to the number of playable files, so every
recording becomes its own programme. A single-file item gets one programme per item
and no `expand_files`.

### From a search query

```sh
python3 publish/channel_tool.py --from-query 'mediatype:movies AND collection:prelinger AND format:MPEG4'
```

Query channels pull items live at bake time and are the right choice for a whole
collection. Add `format:MPEG4` (or `format:"h.264"`) — without a format filter many
archive.org items have no playable video and are skipped.

### Useful flags

| Flag                       | Effect                                                        |
| -------------------------- | ------------------------------------------------------------- |
| `--name NAME`              | Display name (default: prettified identifier, upper-cased).    |
| `--id SLUG`                | File/id slug (default: slugified name).                        |
| `--color '#RRGGBB'`        | Accent colour (default: cycles a built-in palette).            |
| `--limit N`                | Maximum programmes.                                            |
| `--match REGEX`            | Only file names matching this become programmes.               |
| `--anchor 'ISO8601Z'`      | Schedule anchor (default: today 00:00:00Z).                    |
| `--channels DIR`           | Where to write (default `channels`).                           |
| `--dry-run`                | Print the YAML and write nothing.                              |
| `--force`                  | Overwrite an existing channel file.                            |
| `--list`                   | Print channels (id, name, source form, limit).                 |
| `--check`                  | Validate every channel offline; non-zero exit on any error.    |

The tool also writes a pixel logomark (a deterministic 8×8 grid) and a default
`bumpers.copy` pool in the repo's house style.

## Channel YAML field reference

| Field                  | Required | Meaning                                                    |
| ---------------------- | -------- | ---------------------------------------------------------- |
| `id`                   | yes      | Must match the filename stem.                              |
| `name`                 | yes      | Display name in the guide and dial.                        |
| `color`                | yes      | Accent colour, `"#RRGGBB"`.                                |
| `family`               | no       | Free-form grouping label.                                  |
| `description`          | no       | Own-words blurb.                                           |
| `logomark`             | no       | Text mark or `{type: pixel, rows: [...]}` 8×8 grid.        |
| `source.query`         | one of   | archive.org advanced-search query.                         |
| `source.identifiers`   | one of   | Explicit identifier list instead of a query.               |
| `source.expand_files`  | no       | `true`: every playable file in an item becomes a programme. |
| `source.file_match`    | no       | Regex; only matching file names expand.                    |
| `source.limit`         | no       | Max programmes (and max items requested for a query).       |
| `source.sort`          | no       | archive.org sort, e.g. `'title asc'`.                      |
| `source.exclude`       | no       | Identifiers to skip.                                       |
| `skim.outS`            | no       | Whole-second outro point for single-file channels.         |
| `bumpers.copy`         | no       | Station-ID captions between items.                         |
| `bumpers.music`        | no       | Glob for locally served bumper music.                      |
| `schedule.anchor`      | yes      | ISO 8601 UTC instant ending in `Z`.                        |
| `schedule.start_index` | yes      | Index into the item list where the anchor begins.          |

Provide **exactly one** of `source.query` or `source.identifiers`.
Sample files live in `examples/channels/`: `example-query.yaml` (a search channel)
and `example-upload.yaml` (a multi-file upload). Copy either into `channels/` and
edit it. Full schema detail: [`docs/authoring-channels.md`](docs/authoring-channels.md).

## Bake rules

* **Duration** comes from the item's `files[].length` (float seconds, rounded to
  int). It must be an `int > 0`; items without a resolvable duration are skipped
  with a warning.
* **`outS`** marks where playback stops inside an item; must satisfy
  `0 < outS < duration`. Ignored when `expand_files` is set.
* **`anchor`** must parse as an ISO 8601 instant ending in `Z` (UTC); `start_index`
  must fall inside the baked item list.
* **Expansion** (a multi-file item): the title is the file name minus extension,
  order is by file name case-insensitively, duration is each file's own `length`.
* Files published twice by archive.org (`film.mp4` and `film.ia.mp4`) count once.
* **Versions:** a first bake writes `v1`; an identical re-bake keeps the version,
  changed content bumps it.

## Common failure modes

* **Channel comes out empty.** Its items have no playable `.mp4`. Add
  `format:MPEG4` to the query, or pick an identifier that actually carries an mp4.
  The baker skips video-less items and warns on stderr.
* **A multi-file item yields only one programme.** Set `source.expand_files: true`
  — otherwise the channel takes just the preferred `.mp4` from the item.
* **A channel is truncated.** `limit` caps the programme count. Expansion produces
  many programmes per item, so raise it (e.g. `limit: 250`).
* **Bake refuses the file.** `id` must equal the filename stem, and you need
  exactly one of `query`/`identifiers`; `limit` must be a positive int.
* **`--offline` fails.** The cache (`--cache`, default `.cache`) has no entry yet;
  bake once online, or point `--cache` at a warmed cache.

## Worked example: one upload, many recordings

The Gamesmaster upload `GamesmasterS4E18GamesmasterGoreSpecialRetailVersion` holds
**209 playable files** (37 promos, 118 episodes, adverts and extras). `--from` sees
more than one video file, so it writes an *expanded* channel:

```sh
python3 publish/channel_tool.py \
  --from https://archive.org/details/GamesmasterS4E18GamesmasterGoreSpecialRetailVersion \
  --name "GAMESMASTER" --color "#B6FF3C" --limit 250
```

The file it writes looks like this:

```yaml
id: gamesmaster
name: GAMESMASTER
color: "#B6FF3C"
source:
  identifiers: [GamesmasterS4E18GamesmasterGoreSpecialRetailVersion]
  expand_files: true      # every playable video file becomes a programme
  limit: 250              # the upload holds 209 playable files
schedule:
  anchor: 2026-01-01T00:00:00Z
  start_index: 0
```

Confirm it loads, then bake:

```sh
python3 publish/channel_tool.py --check
make publish
```
