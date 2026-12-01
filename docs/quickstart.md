# Quickstart

NeonStarTV turns Internet Archive videos into a TV guide you can watch: a grid
of channels that all run off one shared clock, so every screen agrees on what is
on right now. It is a static site — you bake it once, copy the files to any web
host, and there is nothing running server-side.

## Run it as-is

A full checkout already contains `channels/` and the baked `data/`, so there is
nothing to fetch:

```sh
make dist      # assemble the finished site in dist/ from the committed data/
make serve     # open http://127.0.0.1:8899/
```

That is the network as published: 40 channels and 2,869 programmes on the shared
clock. Media still streams from archive.org.

## Rebuild or start a new network

```sh
make publish   # gather the videos and write data/
make dist      # assemble the finished site in dist/
make serve     # serve it at http://127.0.0.1:8899/
```

Open <http://127.0.0.1:8899/> and you are watching. You need Python 3.9+ (nothing
to install) and network access to archive.org for a bake.

If this checkout has no `channels/` and `data/` (a starter export), start with
`make init NAME="My TV"` — see below. To start a brand-new network from a full
checkout without deleting anything in it, export a clean starter into a fresh
sibling directory first:

```sh
make template TEMPLATE_OUT=../my-tv TEMPLATE_NAME="My TV"
cd ../my-tv
make init NAME="My TV"
```

## Make it yours

The name, straplines and colours are configuration, not code. The checkout has
built-in defaults; create a `site.yaml` to override them:

```sh
python3 publish/init.py --name "My TV"    # or: make init NAME="My TV"
```

That writes `site.yaml` (your branding) and `channels/first-channel.yaml` (a
channel that is watchable immediately). Existing files are never overwritten,
but on a populated checkout it will still add the starter channel. To change
branding only, create or edit `site.yaml` directly. Then re-run `make publish`.

## Add content

Each channel is one file in `channels/`. The easiest way to create one is from an
archive.org item:

```sh
python3 publish/channel_tool.py --from https://archive.org/details/<identifier>
# or just the identifier:
python3 publish/channel_tool.py --from <identifier>
```

That writes `channels/<id>.yaml`. Then run `make publish` again and the channel
appears.

To build a channel from a whole collection instead of a single item, use a search
query:

```sh
python3 publish/channel_tool.py --from-query 'mediatype:movies AND collection:prelinger AND format:MPEG4'
```

Keep the `format:MPEG4` part — without it many archive.org items have no playable
video and the channel comes out empty.

For how to find good uploads, read item metadata, and choose between several
versions of the same programme, see [`finding-content.md`](finding-content.md).
If you would rather delegate, point an AI agent at this repository and ask it to
build your network — the prompts are in the
[README](../README.md#build-or-deploy-with-an-agent).

Ready-made samples live in `examples/channels/`; copy one into `channels/` and
edit it if you prefer to start from a template. Every field is explained in
[`authoring-channels.md`](authoring-channels.md).

## Check and deploy

Before baking, you can validate every channel file offline — no network needed:

```sh
make check-channels
```

`dist/` is a plain folder of files. Upload it to any static host (a CDN, object
storage, or a web server) and point the host at it. The host's own `Date` response
header is the clock the guide syncs to, so keep it accurate. See
[`deploy.md`](deploy.md).

## When a channel comes out empty

The baker skips any item without a playable `.mp4`/`.m4v` and a positive duration,
warning on stderr as it goes. If a channel shows nothing:

* **Query channel** — add `format:MPEG4` to the query.
* **Single item** — pick an upload that actually carries a playable `.mp4`/`.m4v` file.
* **One upload, many episodes** — set `source.expand_files: true` so each file
  becomes its own programme.
* **Too few programmes** — `source.limit` caps the count; raise it.

For the full field list and the rules the baker enforces, see
[`authoring-channels.md`](authoring-channels.md). If you are an AI agent setting
this up, read [`../AGENT.md`](../AGENT.md).
