import { defineConfig } from '@playwright/test'
import base from './playwright.config'

// `npm run screenshots` → ../docs/screenshots/*.png. Uses the same throwaway server as the e2e tests,
// which only ever holds the synthetic samples, so no real student data can end up in the docs.
export default defineConfig({ ...base, testDir: './docs-shots', use: { ...base.use, viewport: { width: 1366, height: 820 }, colorScheme: 'light' } })
