# Finding content

NeonStarTV plays whatever archive.org holds, so the real work is picking good
uploads. This guide covers how to search, how to read an item's metadata, and how
to choose between several versions of the same thing.

You do not need an archive.org account to browse or to bake.

## Start from a programme you already want

If you know the title, search the web UI:

```
https://archive.org/search?query=<words>&and[]=mediatype%3A%22movies%22
```

Open a result and look at the URL. Everything after `/details/` is the
**identifier** — for example:

```
https://archive.org/details/GamesmasterS4E18GamesmasterGoreSpecialRetailVersion
                                └──────────────── identifier ─────────────────┘
```

That identifier is all `channel_tool.py --from` needs. Pasting the whole URL also
works; query strings and fragments are ignored.

## Read the metadata before you commit

Every item has a JSON record:

```
https://archive.org/metadata/<identifier>
```

The parts that matter for a channel:

| Field | Why it matters |
| --- | --- |
| `metadata.title` | The name the guide shows, unless the channel expands files. |
| `metadata.collection` | Which collections the item belongs to; useful for query channels. |
| `metadata.description` | Sanity-check that the upload is what you think it is. |
| `metadata.licenseurl` | Where the uploader says the item is licensed. |
| `files[]` | The actual files. Each has `name`, `format`, `length` (seconds) and usually `size`. |

A playable programme is a file whose name ends in `.mp4` or `.m4v` **and** whose
`length` is a positive number. Everything else (`.ogv`, `.mpg`, `.avi`, PDFs,
thumbnails, metadata files) is ignored when baking, even though archive.org lists
it.

Quick check from a terminal:

```sh
curl -s https://archive.org/metadata/<identifier> |
  python3 -c 'import json,sys; d=json.load(sys.stdin); [print(f.get("format"), f.get("length"), f.get("name")) for f in d["files"] if f.get("name","").lower().endswith((".mp4",".m4v"))]'
```

Look for a row with a plausible runtime and a normal format (`h.264`, `MPEG4`).
A file with no `length` is skipped by the baker; a file with `length` of a few
seconds is usually a sample.

## Search by collection, not by keyword

Collection browsing finds more than title search, because uploads are named
inconsistently. Start here:

```
https://archive.org/details/<collection>
```

then take the collection name into an advanced-search query. A query channel
pulls new items every bake, so it is the right shape for a collection you want to
keep growing:

```sh
python3 publish/channel_tool.py --from-query \
  'mediatype:movies AND collection:prelinger AND format:MPEG4' \
  --name "PRELLINGER" --limit 60
```

Advanced-search syntax is the same as the web UI. Useful fields:

| Clause | Effect |
| --- | --- |
| `mediatype:movies` | Only moving images (excludes audio, texts, software). |
| `collection:<name>` | Restrict to one collection. |
| `format:MPEG4` or `format:"h.264"` | Require a playable derivative; without this many results have no video. |
| `year:1980` / `year:[1980 TO 1989]` | Narrow by year. |
| `subject:"game show"` | Narrow by subject tag. |
| `-title:trailer` | Exclude by title. |
| `sort:downloads desc` | Order; `source.sort` uses the same expression. |

Browse the JSON so you can see what a query really returns before baking:

```
https://archive.org/advancedsearch.php?q=<url-encoded query>&fl[]=identifier&fl[]=title&rows=50&output=json
```

Reading twenty identifiers and titles is usually enough to decide whether the
query is finding the right material.

## One upload or one programme?

archive.org has two common shapes, and the channel needs to match:

* **One item = one recording.** Most films and single episodes. Use
  `source.identifiers: [<id>]` or `--from <id>`. The guide shows one programme,
  titled from the item.
* **One item = many recordings.** A whole series, a tape dump, a folder of
  adverts. `--from` detects more than one playable file and sets
  `expand_files: true`; each file becomes a programme titled from its file name.
  That is usually right, but it also turns promos and adverts into programmes —
  use `source.file_match` to keep only episodes, or `source.exclude` on the
  single-item form.

Check which shape you have before writing the channel:

```sh
curl -s https://archive.org/metadata/<identifier> |
  python3 -c 'import json,sys; d=json.load(sys.stdin); print(len([f for f in d["files"] if f.get("name","").lower().endswith((".mp4",".m4v")) and f.get("length")]))'
```

`1` means a single programme; a larger number means an upload worth expanding.

## Picking the best version

The same film often exists in several uploads and several encodings. The baker
has a fixed preference order; knowing it tells you what to fix.

For a single-programme channel:

1. `.mp4` whose format is `h.264` or `MPEG4`
2. `.m4v` whose format is `h.264` or `MPEG4`
3. any other `.mp4`
4. anything else playable

So an `.mp4` browser derivative always beats a huge `.m4v` original — which is
what you want: faster start, smaller stream, same content. archive.org also
publishes some files twice (`film.mp4` and `film.ia.mp4`); those count once.

When two **uploads** of the same programme both exist, the baker cannot choose
between them. Decide yourself:

* Prefer the upload whose description names the right broadcast, episode or cut.
* Compare runtimes — a 12-minute version of a 90-minute film is a clip.
* Compare file sizes and formats in the metadata; a 10 GB interlaced capture is
  not better for streaming than the 700 MB h.264 derivative beside it.
* Exclude the loser with `source.exclude: [<identifier>]` in a query channel, or
  simply do not list it in an identifier channel.
* For expanded uploads, prefer the upload with clean per-episode file names over
  a dump that mixes episodes, promos and adverts.

There is no “quality” field to trust. The reliable evidence is the files list:
format, length, and whether the item actually carries a playable derivative.

## Verify before you bake

```sh
python3 publish/channel_tool.py --check     # or: make check-channels
make publish
```

During a bake, the baker prints one line per channel with requested/resolved
counts and total hours, and warns per item it had to skip. Read the warnings:

* `no usable video file` — the item has no `.mp4`/`.m4v` with a duration.
* duration missing or zero — the upload's `length` is unusable; drop the item.

Then look at the guide. A channel that is technically valid but full of the wrong
episodes, duplicated adverts, or 30-second clips is a sourcing problem, not a bug:
return to the metadata, tighten the query or the identifier list, and rebake.

## Licences

archive.org hosts material under many different terms. NeonStarTV records the
uploader's `licenseurl` (when present) in `data/details/`, but it cannot verify
rights. Check what you are republishing — see [`licensing.md`](licensing.md).