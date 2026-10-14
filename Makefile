# NeonStarTV — build, package and serve.
# Plain `make` on macOS works; all recipes use stdlib Python and coreutils.

PYTHON  ?= python3
CHANNELS ?= channels
OUT     ?= data
CACHE   ?= .cache
DIST    ?= dist
PORT    ?= 8899

.PHONY: all publish dist serve check clean

all: publish dist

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

# Run the test suite.
check:
	$(PYTHON) -m unittest discover -s tests

clean:
	rm -rf $(DIST) $(CACHE)
