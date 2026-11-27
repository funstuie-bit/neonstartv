# Deploy

NeonStarTV deploys as a static site. There is no application server, database
or background process to run: `dist/` is a directory of HTML, CSS, JavaScript,
fonts and JSON that any static host can serve as-is.

## Build the tree

```sh
make publish   # bake data/
make dist      # assemble dist/
```

`dist/` then contains the client at its root, plus `assets/` and `data/`.

## Copy it anywhere

Upload or sync the contents of `dist/` to your host. Common options:

* **Object storage / CDN** — sync `dist/` to a bucket and map a domain to it.
  Set the default document to `index.html`.
* **A web server** (nginx, Apache, Caddy) — point a document root at `dist/`.
* **A local directory** — for testing, serve it with the bundled server:
  `python3 serve.py --dir dist --port 8899`.

You can also rsync it to a remote host:

```sh
rsync -a --delete dist/ user@example.com:/var/www/neonstartv/
```

## The clock

The client syncs its clock to the **`Date` response header** sent by whatever
serves the site. That header is the single source of truth for "now", so:

* Make sure your host emits an accurate `Date` header on responses (nearly all
  HTTP servers do by default).
* If you front the site with a cache, ensure responses still carry a correct
  `Date` — a stale cached `Date` will drift the guide.
* The bundled `serve.py` always sends a `Date` computed at response time.

## Range requests

If you serve any media from the host itself (for example, locally placed
`.mp4` files), the host should support HTTP `Range` requests so the player can
seek. The bundled `serve.py` does this. CDNs and mainstream web servers handle
ranges by default; verify if in doubt. Media referenced from archive.org is
fetched from archive.org and does not depend on your host's range support.

## Content types

Serve `.json` as `application/json`, `.js` as `text/javascript`, `.woff2` as
`font/woff2` and `.mp4`/`.m4v` as `video/mp4`. The bundled server maps these
explicitly. Most hosts infer them correctly from the file extension.

## Caching and updates

Generated data lives under `data/`. When you re-run `make publish` and
re-deploy, update the whole `dist/` tree together so the lineup, manifests and
details stay consistent. Avoid long-lived caching of `data/lineup.json`, or
clients may act on a stale lineup — either give it a short cache lifetime or
version the URL. The bundled `serve.py` emits `Cache-Control: no-cache` with
`ETag` / `Last-Modified` (`304 Not Modified`) and on-the-fly `gzip` for
HTML/CSS/JS/JSON assets, streams large files in 64 KiB chunks, and silences
abrupt client disconnect tracebacks.

For unattended or periodic bakes, pass `--query-ttl` and `--cache-ttl` (and
optionally `--prune-cache`) to `publish/build.py` so cached search pages and
item metadata expire on schedule instead of pinning old archive.org responses
indefinitely. Use `make check-media` to probe baked archive.org URLs for dead
links.

## Client configuration

Everything deployment-specific is in one object at the top of `client/app.js`:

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

All paths in the client are relative, so the site also works from a subdirectory
(for example `https://example.com/neonstar/`) without changes — as long as the
host serves `/neonstar/index.html` for that URL. `data/lineup.json` may also carry
its own `audioBase`, which takes precedence over `CONFIG.audioBase`.
