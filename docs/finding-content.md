# Finding content

NeonStarTV plays whatever archive.org hosts, so the real work is picking decent uploads. This guide covers searching, reading item metadata and choosing between multiple versions of the same show.

You don't need an archive.org account to browse or bake.

## Start from a programme you already want

If you know the title, search the web UI:

```
https://archive.org/search?query=<words>&and[]=mediatype%3A%22movies%22
```

Open a result and look at the URL. Everything after `/details/` is the **identifier**, for example:

```
https://archive.org/details/GamesmasterS4E18GamesmasterGoreSpecialRetailVersion
                                └──────────────── identifier ─────────────────┘
```

That identifier is all `channel_tool.py --from` needs. Pasting the whole URL works too; query strings and fragments are ignored.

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
| `metadata.description` | Sanity-check that the upload is actually what you think it is. |
| `metadata.licenseurl` | Where the uploader says the item is licensed. |
| `files[]` | The actual files. Each has `name`, `format`, `length` (seconds) and usually `size`. |

A playable programme is a file ending in `.mp4` or `.m4v` **and** carrying a positive `length`. Everything else (`.ogv`, `.mpg`, `.avi`, PDFs, thumbnails, metadata files) gets ignored during baking even though archive.org lists it.

Quick check from a terminal:

```sh
curl -s https://archive.org/metadata/<identifier> |
  python3 -c 'import json,sys; d=json.load(sys.stdin); [print(f.get("format"), f.get("length"), f.get("name")) for f in d["files"] if f.get("name","").lower().endswith((".mp4",".m4v"))]'
```

Look for a row with a sensible runtime and a normal format (`h.264`, `MPEG4`). A file with no `length` gets skipped; a file with a `length` of a few seconds is usually a sample.

## Search by collection, not just by keyword

Collection browsing finds far more than title search, because uploads are named inconsistently. Start here:

```
https://archive.org/details/<collection>
```

Then turn the collection name into an advanced-search query. A query channel pulls new items whenever you bake with a TTL, so it suits collections you want to keep growing:

```sh
python3 publish/channel_tool.py --from-query \
  'mediatype:movies AND collection:prelinger AND format:MPEG4' \
  --name "PRELINGER" --limit 60
```

Advanced-search syntax matches the web UI. Useful clauses:

| Clause | Effect |
| --- | --- |
| `mediatype:movies` | Only moving images (excludes audio, texts, software). |
| `collection:<name>` | Restrict to one collection. |
| `format:MPEG4` or `format:"h.264"` | Require a playable derivative; without this, lots of results have no video. |
| `year:1980` / `year:[1980 TO 1989]` | Narrow by year. |
| `subject:"game show"` | Narrow by subject tag. |
| `-title:trailer` | Exclude by title. |
| `sort:downloads desc` | Order; `source.sort` uses the same expression. |

Check the raw JSON before baking so you can see what a query actually returns:

```
https://archive.org/advancedsearch.php?q=<url-encoded query>&fl[]=identifier&fl[]=title&rows=50&output=json
```

Skimming twenty identifiers and titles is usually enough to tell if the query is hitting the right stuff.

## One upload or one programme?

archive.org has two common shapes, and your channel file needs to match:

* **One item = one recording.** Most films and single episodes. Use `source.identifiers: [<id>]` or `--from <id>`. The guide shows one programme, titled from the item.
* **One item = many recordings.** A whole series, a tape dump, a folder of adverts. `--from` spots multiple playable files and sets `expand_files: true`; each file becomes a programme titled from its filename. That's usually what you want, though it also pulls in promos and adverts. Use `source.file_match` to keep only episodes, or `source.exclude` on the single-item form.

Check which shape you're looking at before writing the channel:

```sh
curl -s https://archive.org/metadata/<identifier> |
  python3 -c 'import json,sys; d=json.load(sys.stdin); print(len([f for f in d["files"] if f.get("name","").lower().endswith((".mp4",".m4v")) and f.get("length")]))'
```

`1` means a single programme; anything higher means an upload worth expanding.

## Picking the best version

The same film often turns up in several uploads and encodings. The baker follows a fixed preference order:

1. `.mp4` whose format is `h.264` or `MPEG4`
2. `.m4v` whose format is `h.264` or `MPEG4`
3. any other `.mp4`
4. anything else playable

That way, an `.mp4` browser derivative beats a massive `.m4v` original (faster start, smaller stream, same video). archive.org also lists some files twice (`film.mp4` and `film.ia.mp4`); those count once.

When two separate **uploads** of the same programme exist, the baker can't rank them for you. Pick deliberately:

* Go with the upload whose description names the right broadcast, episode or cut.
* Compare runtimes (a 12-minute version of a 90-minute film is a clip).
* Check file sizes and formats in the metadata; a 10 GB interlaced capture won't stream better than the 700 MB h.264 derivative beside it.
* Drop the loser with `source.exclude: [<identifier>]` in a query channel, or just leave it out of an identifier list.
* For expanded uploads, pick the one with clean per-episode filenames over a dump that mixes episodes, promos and adverts.

There's no "quality" field to trust. The files list (format, length and whether a playable derivative exists) is all you can rely on.

## Verify before you bake

```sh
python3 publish/channel_tool.py --check     # or: make check-channels
make publish
```

During a bake, the baker prints one line per channel with requested/resolved counts and total seconds, and warns on any item it had to skip:

* `no usable video file`: the item has no `.mp4`/`.m4v` with a duration.
* duration missing or zero: the upload's `length` is unusable; drop the item.

Then actually open the guide. If a channel validates cleanly but is full of wrong episodes, duplicated adverts or 30-second clips, go back to the metadata, tighten the query or identifier list, and rebake.

## Licences

archive.org hosts material under all sorts of terms. NeonStarTV records the uploader's `licenseurl` (when present) in `data/details/`, but it can't verify rights for you. Check what you're republishing in [`licensing.md`](licensing.md).
