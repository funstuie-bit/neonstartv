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

## Always-on instance on a Mac (launchd)

Two user LaunchAgents turn a Mac into the house transmitter:

| Agent | When | What |
| --- | --- | --- |
| `com.example.neonstartv-serve` | at login, restarted on exit | `serve.py` on `0.0.0.0:8899` |
| `com.example.neonstartv-bake` | daily at 04:15 | `publish/nightly.py` |

```sh
make install-agents     # write and load both agents
make uninstall-agents   # unload and remove them
```

`make refresh` is the same bake run by hand. It publishes into
`.cache/nightly-data` instead of `data/`, so an unattended run never dirties the
working tree, assembles `releases/<UTC stamp>/`, and points the `dist` symlink at
it with one atomic rename. A running server keeps serving the previous release
until that instant, then serves the new one; the three newest releases are kept.
Logs land in `~/Library/Logs/neonstartv-serve.log` and
`~/Library/Logs/neonstartv-bake.log`.

Because the nightly job does not update `data/`, the committed snapshot stays as
you last baked it. Run `make publish && make dist` yourself when you want the
repository's own copy to match what is on air.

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
version the URL.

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
