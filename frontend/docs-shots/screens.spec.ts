import { expect, test, type Page } from '@playwright/test'
import { pickSample } from '../e2e/helpers'
import { fileURLToPath } from 'node:url'

const OUT = fileURLToPath(new URL('../../docs/screenshots/', import.meta.url))
const shot = (page: Page, name: string) => page.screenshot({ path: `${OUT}${name}.png` })

async function load(page: Page, name: string, cases: number) {
  await page.goto('/data')
  await pickSample(page, name)
  await expect(page.getByText(`${cases} of ${cases} cases`)).toBeVisible()
}
async function go(page: Page, link: string) {
  await page.getByRole('link', { name: link, exact: true }).click()
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(600)
}

test('screenshots from the synthetic samples', async ({ page }) => {
  test.setTimeout(120_000)
  await load(page, 'P2P', 51)
  await go(page, 'Overview'); await shot(page, 'overview')
  await go(page, 'Process Map'); await shot(page, 'process-map')
  await go(page, 'Conformance'); await shot(page, 'conformance')
  await go(page, 'Cohort'); await shot(page, 'cohort')
  await go(page, 'Students')
  await page.getByRole('combobox', { name: 'Student ID, number or SAP document' }).fill('707')
  await page.getByRole('option', { name: /^LEARN-707/ }).click()
  await page.waitForTimeout(600); await shot(page, 'student')

  await load(page, 'O2C', 41)
  await go(page, 'Root Cause')
  await page.getByRole('combobox', { name: 'Issue' }).selectOption('kpi:stopped_incomplete')
  await expect(page.getByTestId('rc-factors')).toBeVisible()
  await page.waitForTimeout(600); await shot(page, 'root-cause')

  await page.goto('/data/sap')
  await page.getByRole('button', { name: /MTO/ }).first().click()
  await page.waitForLoadState('networkidle'); await page.waitForTimeout(1200)
  await shot(page, 'sap-tables')
})
