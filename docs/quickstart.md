# Quickstart

## Prerequisites

* Python 3.9 or newer (standard library only — no packages to install).
* Network access to archive.org for the initial bake.
* A POSIX shell with `make` (macOS ships both).

## Build and run

```sh
make publish   # bake the channels into data/
make dist      # assemble the static tree in dist/
make serve     # serve dist/ at http://127.0.0.1:8899/
```

Then open <http://127.0.0.1:8899/>.

## What each step does

* **`make publish`** runs `python3 publish/build.py --channels channels
  --out data --cache .cache`. It queries archive.org for each channel's items,
  resolves durations and licence URLs, and writes:
  * `data/lineup.json` — the channel list the guide reads.
  * `data/manifests/<id>/v<N>.json` — one manifest per channel version.
  * `data/details/<id>/v<N>.json` — per-item descriptions and licences.
  * `data/platform/<id>.json` — platform-wide bumpers and audio.
* **`make dist`** copies `client/`, `assets/` and `data/` into `dist/`, ready
  to serve or upload.
* **`make serve`** runs `python3 serve.py --dir dist --port 8899` — a small
  static server that sends an accurate `Date` header and supports `Range`
  requests.

## Useful variations

Bake a single channel while iterating:

```sh
python3 publish/build.py --channels channels --out data --cache .cache --only computer-chronicles
```

Re-bake without touching the network (uses only the response cache):

```sh
python3 publish/build.py --channels channels --out data --cache .cache --offline
```

Serve on a different port:

```sh
python3 serve.py --dir dist --port 8080
```

Run the tests:

```sh
make check
```

Remove the build output and the fetch cache:

```sh
make clean
```
