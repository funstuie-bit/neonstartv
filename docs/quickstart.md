# Quickstart

NeonStarTV turns Internet Archive videos into a TV guide you can watch. All the channels run off one shared clock, so every screen agrees on what's on right now. It builds down to a plain static site: bake it once, copy the files to any web host, and nothing runs server-side.

## Run it as-is

A full checkout already has `channels/` and the baked `data/` folder committed, so there's nothing to fetch:

```sh
make dist      # assemble the finished site in dist/ from the committed data/
make serve     # open http://127.0.0.1:8899/
```

That gives you the published network as-is: 40 channels and 2,869 programmes on the shared clock. Video still streams straight from archive.org.

## Rebuild or start a new network

```sh
make publish   # gather the videos and write data/
make dist      # assemble the finished site in dist/
make serve     # serve it at http://127.0.0.1:8899/
```

Open <http://127.0.0.1:8899/> and you're watching. You only need Python 3.9+ (nothing to install) and network access to archive.org when baking.

If this checkout has no `channels/` and `data/` (a starter export), start with `make init NAME="My TV"`. To build a brand-new network from a full checkout without deleting anything in it, export a clean starter into a fresh sibling directory first:

```sh
make template TEMPLATE_OUT=../my-tv TEMPLATE_NAME="My TV"
cd ../my-tv
make init NAME="My TV"
```

## Make it yours

The network name, straplines and colours live in configuration rather than code. Without a `site.yaml`, the built-in defaults apply. Copy `examples/site.example.yaml` to `site.yaml` to override them, or run:

```sh
python3 publish/init.py --name "My TV"    # or: make init NAME="My TV"
```

That writes `site.yaml` (your branding) and `channels/first-channel.yaml` (a watchable starter channel). Existing files are never overwritten, though on a populated checkout `init` will still add `first-channel.yaml`. If you only want to change branding, create or edit `site.yaml` directly and re-run `make publish`.

## Add content

Each channel is one file in `channels/`. The quickest way to add one is from an archive.org item:

```sh
python3 publish/channel_tool.py --from https://archive.org/details/<identifier>
# or just the identifier:
python3 publish/channel_tool.py --from <identifier>
```

That writes `channels/<id>.yaml`. Re-run `make publish` and the channel shows up in the guide.

To build a channel from a whole collection instead of one item, use a search query:

```sh
python3 publish/channel_tool.py --from-query 'mediatype:movies AND collection:prelinger AND format:MPEG4'
```

Keep the `format:MPEG4` part. Without it, loads of archive.org results have no playable video and the channel comes out empty.

For finding good uploads, checking item metadata and choosing between versions of the same show, see [`finding-content.md`](finding-content.md). If you'd rather hand it to an AI agent, the copy-paste prompts are in the [README](../README.md#build-or-deploy-with-an-ai-agent).

Sample files live in `examples/channels/`. Copy one into `channels/` and edit it if you'd rather start from a template. Every field is documented in [`authoring-channels.md`](authoring-channels.md).

## Check and deploy

Validate every channel file offline before baking:

```sh
make check-channels
```

`dist/` is a plain folder of static files. Upload it to any static host (a CDN, object storage, or a regular web server) and point the host at it. The host's `Date` response header is the clock the guide syncs to, so make sure it's accurate. See [`deploy.md`](deploy.md).

## When a channel comes out empty

The baker skips any item without a playable `.mp4`/`.m4v` and a positive duration, printing warnings to stderr as it goes. If a channel turns up empty:

* **Query channel:** add `format:MPEG4` to the query.
* **Single item:** pick an upload that actually has a playable `.mp4`/`.m4v` file.
* **One upload, many episodes:** set `source.expand_files: true` so each file becomes its own programme.
* **Too few programmes:** `source.limit` caps the count; bump it up.

See [`authoring-channels.md`](authoring-channels.md) for the full field list and bake rules, or [`../AGENT.md`](../AGENT.md) if you're running an AI agent against the repo.
