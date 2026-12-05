.PHONY: setup fmt lint check build serve scaffold import

setup:      ## install everything (Biome comes from Homebrew)
	uv sync
	@command -v biome >/dev/null || echo "Install Biome: brew install biome"

fmt:        ## fix formatting everywhere
	uv run ruff format
	uv run ruff check --fix
	biome check --write

lint:       ## check everything, change nothing (CI runs this)
	uv run ruff format --check
	uv run ruff check
	uv run mypy
	biome ci

check:      ## validate photos + site.toml only
	uv run zinnography check

build:
	uv run zinnography build

serve:      ## build and preview at http://localhost:8000/zinnography/
	uv run zinnography serve

scaffold:   ## make scaffold ROLL=roll-004 ARGS='--film "Kodak Portra 400" --iso 400'
	uv run zinnography scaffold photos/$(ROLL) $(ARGS)

import:     ## make import SRC=~/scans/roll-004 ROLL=roll-004  (lab img-NN.jpg scans -> quality-92 copies)
	@test -n "$(SRC)" && test -n "$(ROLL)" || { echo "usage: make import SRC=<lab scans folder> ROLL=roll-NNN"; exit 1; }
	@src="$(patsubst ~%,$(HOME)%,$(SRC))"; dest="photos/$(ROLL)"; n=0; s=0; \
	test -d "$$src" || { echo "no such folder: $$src"; exit 1; }; \
	mkdir -p "$$dest"; \
	for f in "$$src"/*; do \
	  b=$$(basename "$$f"); \
	  case "$$b" in [iI][mM][gG]-[0-9][0-9].[jJ][pP][gG]|[iI][mM][gG]-[0-9][0-9].[jJ][pP][eE][gG]) ;; *) continue ;; esac; \
	  out="$$dest/$$(echo "$${b%.*}" | tr 'A-Z' 'a-z').jpg"; \
	  if [ -e "$$out" ]; then echo "skip     $$out (already exists; never re-encode twice)"; s=$$((s+1)); continue; fi; \
	  sips -s format jpeg -s formatOptions 92 "$$f" --out "$$out" >/dev/null || exit 1; \
	  n=$$((n+1)); \
	done; \
	echo "$$n photos written to $$dest"; \
	test $$((n+s)) -gt 0 || echo "(files must be named img-NN.jpg; rename the lab scans first)"
