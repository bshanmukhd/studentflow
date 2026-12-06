#!/bin/bash
# Double-click to start StudentFlow (macOS). Everything runs on this machine; close this window to stop it.
cd "$(dirname "$0")"
export PATH="$HOME/.local/node/current/bin:$HOME/.local/bin:$PATH"
( until curl -sf http://127.0.0.1:8000/api/health >/dev/null; do sleep 1; done; open http://127.0.0.1:8000 ) &
make start
