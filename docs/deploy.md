# Deploy

NeonStarTV deploys as a plain static site. There's no application server, database or background process to manage: `dist/` is just a folder of HTML, CSS, JavaScript, fonts and JSON that any static host can serve as-is.

## Build the tree

```sh
make publish   # bake data/
make dist      # assemble dist/
```

`dist/` contains the client at its root, plus `assets/` and `data/`.

`make dist` packs the current manifests, shared platform data and site settings into the
`startup` field of `dist/data/lineup.json`. The browser loads the guide in one request
and fetches programme details when a channel is selected. The original files remain
available for older clients. If a lineup lacks packed documents, the client loads
them individually. Packing uses a temporary file. If a document cannot be read or
the packed file cannot be written, the build warns and keeps the original lineup.
The browser retries the lineup once on a broken transfer, invalid JSON or a server
error. Run `make dist` after changing any baked data so the copies agree.

Use `make dist PACK_GUIDE=0` to keep the original lineup byte-for-byte if your host
limits file size or you want to cache channel updates independently. The browser
will fetch each manifest separately. Packing is enabled by default.

## Copy it anywhere

Upload or sync `dist/` to your host. Common options:

* **Object storage / CDN:** sync `dist/` to a bucket and map a domain to it, with `index.html` as the default document.
* **Web server (nginx, Apache, Caddy):** point a document root at `dist/`.
* **Local directory:** for testing or LAN use, run the bundled server with `python3 serve.py --dir dist --port 8899`.

Or rsync it straight to a remote box:

```sh
rsync -a --delete dist/ user@example.com:/var/www/neonstartv/
```

## The clock

The client syncs its clock to the **`Date` response header** sent by whatever serves the site. That header is the single source of truth for "now", so:

* Make sure your host emits an accurate `Date` header (nearly all HTTP servers do by default).
* If you put a cache in front of the site, make sure responses still carry a current `Date`, otherwise the guide will drift.
* The bundled `serve.py` always computes `Date` at response time.

While loading the lineup, the client sends three parallel `HEAD` requests to
`clockPath` and uses the fastest successful response with a valid date. If all fail,
the client tries one `GET` for hosts without `HEAD` support. The probes and fallback
share a 2.5-second deadline. If none succeeds, the guide uses the device clock.

## Range requests

If you serve media from the host itself (like the bundled bumper MP3s or locally placed `.mp4` files), the host needs HTTP `Range` support so browsers can seek. The bundled `serve.py`, CDNs and mainstream web servers handle ranges by default. Video streamed from archive.org comes straight from archive.org and doesn't rely on your host's range support.

## Content types

Serve `.json` as `application/json`, `.js` as `text/javascript`, `.woff2` as `font/woff2`, `.webmanifest` as `application/manifest+json`, and `.mp4`/`.m4v` as `video/mp4`. `serve.py` maps these explicitly, and most web servers infer them from the extension.

## Caching and updates

Generated data lives under `data/`. When you re-run `make publish` and re-deploy, update the whole `dist/` tree together so `lineup.json`, manifests and details stay in sync. Don't put long-lived caching on `data/lineup.json`, or browsers will stick to an old schedule. The bundled `serve.py` sends `Cache-Control: no-cache` with `ETag` / `Last-Modified` (`304 Not Modified`) and on-the-fly `gzip` for HTML/CSS/JS/JSON assets, streams large files in 64 KiB chunks, blocks symlinks that escape the document root, and ignores noisy client-disconnect tracebacks.

For unattended or periodic bakes, pass `--query-ttl` and `--cache-ttl` (and optionally `--prune-cache`) to `publish/build.py` so cached search pages and item metadata expire on schedule instead of keeping old archive.org responses forever. Run `make check-media` to probe baked archive.org URLs for dead links.

## Client configuration

Deployment-specific settings sit in one `CONFIG` object at the top of `client/app.js`:

```js
const CONFIG = {
  name: "NeonStarTV",
  dataBase: "data",                 // where lineup.json and manifests live
  audioBase: "assets/bumpers/music/", // bumper music, relative to the page
  clockPath: "/?_clock=",           // the host's Date header is the clock
  storagePrefix: "neonstartv:",     // localStorage namespace
  skin: "neon",                     // "neon" | "modern"
};
```

All paths in the client are relative, so it also works from a subdirectory (e.g. `https://example.com/neonstar/`) without edits, as long as the host serves `/neonstar/index.html`. If `data/lineup.json` specifies `audioBase`, that overrides `CONFIG.audioBase`.
