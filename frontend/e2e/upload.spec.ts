import { expect, test } from '@playwright/test'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const REAL = join(homedir(), 'Documents/CIDP/P2P_204_combined_log.csv')
const SAMPLE = join(import.meta.dirname, '../../samples/sample_mto_eventlog.csv')
// real-data screenshots stay in the git-ignored test-results folder
const SHOTS = join(import.meta.dirname, '../test-results/screens')

async function runWizard(page: import('@playwright/test').Page, file: string, shotPrefix?: string) {
  await page.goto('/data/upload')
  await page.locator('input[type=file]').setInputFiles(file)
  // step 2: mapping is suggested automatically
  await expect(page.getByLabel('Case ID (required)')).toBeVisible()
  await expect(page.getByRole('heading', { name: /Preview/ })).toBeVisible()
  await expect(page.getByText(/same within/).first()).toBeVisible()
  if (shotPrefix) await page.screenshot({ path: `${SHOTS}/${shotPrefix}-1-mapping.png`, fullPage: true })
  await page.getByRole('button', { name: 'Next' }).click()
  // step 3: quality report
  await expect(page.getByText('Data quality')).toBeVisible()
  if (shotPrefix) await page.screenshot({ path: `${SHOTS}/${shotPrefix}-2-quality.png`, fullPage: true })
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: /^Import .* events$/ }).click()
  await expect(page).toHaveURL(/\/data\?ds=/)
}

test('real P2P log: 156 cases and 1,995 events', async ({ page }) => {
  test.skip(!existsSync(REAL), 'real data not on this machine')
  await runWizard(page, REAL, 'p2p-real')
  await expect(page.getByText('156 of 156 cases')).toBeVisible()
  await expect(page.locator('button[aria-current="true"]').getByText('1,995 Events')).toBeVisible()
  await page.screenshot({ path: `${SHOTS}/p2p-real-3-cases.png` })
  // filter: lacks purchase requisition -> 16 cases
  await page.getByRole('button', { name: 'Lacks activity' }).click()
  const cb = page.getByRole('checkbox', { name: 'Create Purchase Requisition' })
  await cb.click()
  await expect(cb).toBeChecked()
  await page.keyboard.press('Escape')
  await expect(page.getByText('16 of 156 cases')).toBeVisible()
})

test('MTO sample through the wizard, case drawer, German UI', async ({ page }) => {
  await runWizard(page, SAMPLE)
  await expect(page.getByText('53 of 53 cases')).toBeVisible()
  await page.getByRole('row', { name: 'Case BPRO-04/1104' }).click()
  const drawer = page.getByRole('dialog', { name: 'Case BPRO-04/1104' })
  await expect(drawer.getByText('Create Delivery')).toBeVisible()
  await expect(drawer.getByText('Incomplete')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Deutsch' }).click()
  await expect(page.getByRole('link', { name: 'Daten' })).toBeVisible()
  await expect(page.getByText('53 von 53 Fällen')).toBeVisible()
})
