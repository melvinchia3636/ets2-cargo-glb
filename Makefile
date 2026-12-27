PY      ?= .venv/bin/python
GAME    ?= /Volumes/External/SteamLibrary/steamapps/common/Euro Truck Simulator 2
WORKERS ?= 6
PIPELINE = $(PY) src/pipeline.py
ARGS     = --workers $(WORKERS) --game "$(GAME)"

.PHONY: all setup game-check extract models render snapshot map clean distclean

# Full pipeline: extract -> models -> render -> snapshot -> map
all: | setup game-check
	$(PIPELINE) all $(ARGS)

# Install missing dependencies (venv, .NET SDK, Extractor, GltfExporter)
setup:
	@bash src/setup.sh

# Fail early if the ETS2 install isn't mounted where expected
game-check:
	@test -d "$(GAME)" || { echo "ETS2 install not found: $(GAME)"; echo "Pass GAME=/path/to/Euro Truck Simulator 2"; exit 1; }

# Pull models/textures/defs from every .scs into raw/
extract: | setup game-check
	$(PIPELINE) extract $(ARGS)

# Export cargo GLBs from raw/ into out/glb/
models: | setup
	$(PIPELINE) models $(ARGS)

# Render previews into out/previews/
render: | setup
	$(PIPELINE) render $(ARGS)

# Build src/data/cargo_meta.json from raw/def
snapshot: | setup
	$(PIPELINE) snapshot $(ARGS)

# Generate src/data/cargo_preview_map.py
map: | setup
	$(PIPELINE) map $(ARGS)

# Remove regenerable caches and build artifacts
clean:
	rm -rf src/__pycache__ src/*/__pycache__ src/*/bin src/*/obj out/previews/.cache

# Also remove generated outputs and local toolchain/env
distclean: clean
	rm -rf out raw .tools .venv
