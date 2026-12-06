import { defineConfig } from '@playwright/test'

// Runs its own API (port 8100, throwaway data dir) and Vite (port 5174), so it never touches your real data.
export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  use: { baseURL: 'http://127.0.0.1:5174', screenshot: 'only-on-failure', viewport: { width: 1366, height: 820 } },
  webServer: [
    {
      // self-check on; the knowledge base is a copy, so tutor edits in tests never touch config/kb
      command:
        'cd ../backend && rm -rf /tmp/sf-e2e && mkdir -p /tmp/sf-e2e && cp -R ../config /tmp/sf-e2e/config && ' +
        // a folder of SE16N-style P2P tables for the SAP connection test (same fixtures as backend/tests/test_sap.py)
        `uv run python -c "import sys; sys.path.insert(0, 'tests'); from test_sap import _fixtures; from pathlib import Path; d = Path('/tmp/sf-e2e/sap204'); d.mkdir(); [df.to_csv(d / f'{n}.csv', index=False) for n, df in _fixtures('p2p').items()]" && ` +
        'SF_DATA_DIR=/tmp/sf-e2e SF_CONFIG_DIR=/tmp/sf-e2e/config SF_SELF_CHECK_ENABLED=1 SF_PORT=8100 uv run studentflow',
      url: 'http://127.0.0.1:8100/api/health',
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: 'SF_API=http://127.0.0.1:8100 npx vite --port 5174 --strictPort --host 127.0.0.1 --bypass-lock',
      url: 'http://127.0.0.1:5174',
      reuseExistingServer: false,
    },
  ],
})
