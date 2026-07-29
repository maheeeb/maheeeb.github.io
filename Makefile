PYTHON ?= python3
PORT   ?= 8000

.PHONY: build serve install clean

## Render content/*.md into HTML at the repo root
build:
	$(PYTHON) build.py

## Build, then serve the site at http://localhost:$(PORT)
serve: build
	@echo "Serving on http://localhost:$(PORT) (Ctrl-C to stop)"
	$(PYTHON) -m http.server $(PORT)

## Install the build dependency
install:
	$(PYTHON) -m pip install -r requirements.txt

## Remove generated HTML
clean:
	rm -rf blog
	rm -f index.html
