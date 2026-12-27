# NeonStarTV: build, package and serve.
# Plain `make` on macOS works; all recipes use stdlib Python and coreutils.

PYTHON        ?= python3
CHANNELS      ?= channels
OUT           ?= data
CACHE         ?= .cache
DIST          ?= dist
PACK_GUIDE    ?= 1
PORT          ?= 8899
NAME          ?=
FROM          ?=
TEMPLATE_OUT  ?= ../neonstartv-template
TEMPLATE_NAME ?= Your TV

# Export user-supplied variables to the child environment so shell recipes pass
# them as quoted literal values ("$$VAR") instead of interpolating Make text
# into shell syntax.
export CHANNELS OUT CACHE DIST PACK_GUIDE PORT NAME FROM TEMPLATE_OUT TEMPLATE_NAME

.PHONY: all publish dist serve check clean init new-channel check-channels check-media template

all: publish dist

# Scaffold a fresh instance: site.yaml (name, colours, straplines) + a starter channel.
#   make init NAME="My TV"
init:
	$(PYTHON) publish/init.py --name "$$NAME"

# Add a channel from an archive.org URL or identifier:
#   make new-channel FROM="https://archive.org/details/some-item-id"
new-channel:
	$(PYTHON) publish/channel_tool.py --from "$$FROM"

# Validate every channel file without touching the network.
check-channels:
	$(PYTHON) publish/channel_tool.py --check

# Probe baked archive.org media URLs (override PROBE_FLAGS="--sample 5" etc.).
check-media:
	$(PYTHON) publish/probe_media.py --data "$$OUT" $(PROBE_FLAGS)

# Export a clean starter tree to release (allowlisted release files only):
#   make template TEMPLATE_OUT=../my-tv TEMPLATE_NAME="My TV"
template:
	$(PYTHON) publish/export_template.py --out "$$TEMPLATE_OUT" --name "$$TEMPLATE_NAME"

# Bake every channel into data/ (manifests, details, lineup, platform).
publish:
	$(PYTHON) publish/build.py --channels "$$CHANNELS" --out "$$OUT" --cache "$$CACHE" $(PUBLISH_FLAGS)

# Assemble the static deployment tree: client at the root, plus assets/ and data/.
dist:
	rm -rf "$$DIST"
	mkdir -p "$$DIST" "$$DIST/assets" "$$DIST/data"
	cp -R client/. "$$DIST/"
	cp -R assets/. "$$DIST/assets/"
	cp -R "$$OUT/." "$$DIST/data/"
	if [ "$$PACK_GUIDE" != "0" ]; then $(PYTHON) publish/bundle.py "$$DIST/data"; fi

# Serve the built tree locally.
serve:
	$(PYTHON) serve.py --dir "$$DIST" --port "$$PORT"

# Run the test suite.
check:
	$(PYTHON) -m unittest discover -s tests

clean:
	rm -rf "$$DIST" "$$CACHE"
