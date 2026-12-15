# StudentFlow – one-command local setup. Nothing leaves this machine.
export PATH := $(HOME)/.local/node/current/bin:$(HOME)/.local/bin:$(PATH)

.PHONY: dev install api web build start share test test-api test-web samples backup clean

dev: install            ## API on :8000 + Vite on :5173 (hot reload)
	./scripts/dev.sh

install:                ## install Python + Node dependencies
	cd backend && uv sync -q --inexact   # keeps the optional PyRFC install
	cd frontend && npm install --silent

api:
	cd backend && SF_RELOAD=1 uv run studentflow

web:
	cd frontend && npm run dev

build:                  ## production build of the frontend (served by the API)
	cd frontend && npm run build

start: install build    ## single process on http://127.0.0.1:8000
	cd backend && uv run studentflow

share: install build    ## like start, but reachable from other devices on the same network (no login!)
	@echo "Open on other devices: http://$$(ipconfig getifaddr en0 || ipconfig getifaddr en1 || hostname -I | cut -d' ' -f1):$${SF_PORT:-8000}"
	cd backend && SF_HOST=0.0.0.0 uv run studentflow

test: test-api          ## run all tests
test-api:
	cd backend && uv run pytest -q

samples:                ## regenerate the synthetic sample data
	cd backend && uv run python -m studentflow.samples.generate ../samples

backup:                 ## zip data/ and config/ into backups/ (holds student data: keep it local)
	mkdir -p backups && zip -qr backups/studentflow-$$(date +%Y%m%d-%H%M%S).zip data config -x 'data/backups/*'

clean:
	rm -rf data frontend/dist
