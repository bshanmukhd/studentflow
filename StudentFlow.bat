@echo off
rem Double-click to start StudentFlow (Windows). Needs uv and Node.js. Close this window to stop it.
cd /d "%~dp0"
pushd backend && uv sync -q && popd
pushd frontend && call npm install --silent && call npm run build && popd
start "" powershell -NoProfile -Command "while (-not (Test-NetConnection 127.0.0.1 -Port 8000 -InformationLevel Quiet)) { Start-Sleep 1 }; Start-Process http://127.0.0.1:8000"
cd backend && uv run studentflow
