#!/usr/bin/env bash
# Start API and frontend together; Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
trap 'kill 0' EXIT
(cd backend && SF_RELOAD=1 uv run studentflow) &
(cd frontend && npm run dev -- --host 127.0.0.1) &
echo "StudentFlow: http://127.0.0.1:5173  (API http://127.0.0.1:8000/docs)"
wait
