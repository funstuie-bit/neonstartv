# NeonStarTV — build, package and serve.
# Plain `make` on macOS works; all recipes use stdlib Python and coreutils.

PYTHON  ?= python3
CHANNELS ?= channels
OUT     ?= data
CACHE   ?= .cache
DIST    ?= dist
PORT    ?= 8899

.PHONY: all publish dist serve check clean init new-channel check-channels template refresh install-agents uninstall-agents

all: publish dist

# Scaffold a fresh instance: site.yaml (name, colours, straplines) + a starter channel.
#   make init NAME="My TV"
init:
	$(PYTHON) publish/init.py --name "$(NAME)"

# Add a channel from an archive.org URL or identifier:
#   make new-channel FROM="https://archive.org/details/some-item-id"
new-channel:
	$(PYTHON) publish/channel_tool.py --from "$(FROM)"

# Validate every channel file without touching the network.
check-channels:
	$(PYTHON) publish/channel_tool.py --check

# Export a clean starter tree to release (your channels stay yours):
#   make template TEMPLATE_OUT=../mytv-template
TEMPLATE_OUT ?= ../neonstartv-template
TEMPLATE_NAME ?= Your TV
template:
	$(PYTHON) publish/export_template.py --out "$(TEMPLATE_OUT)" --name "$(TEMPLATE_NAME)"

# Bake every channel into data/ (manifests, details, lineup, platform).
publish:
	$(PYTHON) publish/build.py --channels $(CHANNELS) --out $(OUT) --cache $(CACHE)

# Assemble the static deployment tree: client at the root, plus assets/ and data/.
dist:
	rm -rf $(DIST)
	mkdir -p $(DIST) $(DIST)/assets $(DIST)/data
	cp -R client/. $(DIST)/
	cp -R assets/. $(DIST)/assets/
	cp -R $(OUT)/. $(DIST)/data/

# Serve the built tree locally.
serve:
	$(PYTHON) serve.py --dir $(DIST) --port $(PORT)

# Bake and swap the served tree atomically, without touching data/ or the
# working tree. This is what the nightly launchd job runs.
refresh:
	$(PYTHON) publish/nightly.py

# Install or remove the always-on LAN deployment (serve at login, nightly bake).
install-agents:
	$(PYTHON) publish/launchd.py install

uninstall-agents:
	$(PYTHON) publish/launchd.py uninstall

# Run the test suite.
check:
	$(PYTHON) -m unittest discover -s tests

clean:
	rm -rf $(DIST) $(CACHE)
