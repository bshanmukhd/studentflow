import { expect, test } from '@playwright/test'
import { pickSample } from './helpers'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const REAL = join(homedir(), 'Documents/CIDP/P2P_204_combined_log.csv')
const HAPPY = 'Create Purchase Requisition → Create RFQ → Maintain Quotation → Reject Quotation → Create Purchase Order → Post Goods Receipt → Enter Invoice → Clear Invoice (Payment)'

async function loadSample(page: import('@playwright/test').Page) {
  await page.goto('/data')
  await pickSample(page, 'P2P')
  await expect(page).toHaveURL(/ds=/)
  await expect(page.getByText('51 of 51 cases')).toBeVisible()
}

test('process map: happy path, modes, click-through to cases', async ({ page }) => {
  await loadSample(page)
  await page.getByRole('link', { name: 'Process Map' }).click()
  const flow = page.locator('.react-flow')
  await expect(flow.getByText('Create Purchase Requisition', { exact: true })).toBeVisible()
  await page.getByLabel('Highlight happy path').check()
  await expect(page.getByTestId('happy-path')).toHaveText(`Happy path: ${HAPPY}`)
  await page.getByRole('radio', { name: 'Performance' }).click()
  await expect(flow.getByText(/in \d+ cases/).first()).toBeVisible()
  await flow.getByText('Enter Invoice', { exact: true }).click()
  const panel = page.getByRole('complementary', { name: 'Cases with “Enter Invoice”' })
  await expect(panel.getByText('LEARN-707')).toBeVisible()
  await panel.getByRole('button', { name: 'Apply as filter' }).click()
  await expect(page.getByText('50 of 51 cases')).toBeVisible() // everyone but LEARN-721 (stopped after PO)
  // table view is keyboard-reachable
  await page.getByRole('button', { name: 'Table view' }).click()
  await expect(page.getByRole('cell', { name: 'Post Goods Receipt' }).first()).toBeVisible()
})

test('variants: click filters every page', async ({ page }) => {
  await loadSample(page)
  await page.getByRole('link', { name: 'Variants' }).click()
  const first = page.getByRole('button', { name: /^Variant \d+: \d+ cases/ }).first()
  await expect(first).toBeVisible()
  const n = Number((await first.getAttribute('aria-label'))!.match(/: (\d+) cases/)![1])
  await first.click()
  await expect(first).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText(`${n} of 51 cases`)).toBeVisible()
  await expect(page.getByText('Cases in the selected variants')).toBeVisible()
  await page.getByRole('link', { name: 'Data' }).click()
  await expect(page.getByText(`${n} of 51 cases`)).toBeVisible() // filter carries over
})

test('real P2P: happy path on the map', async ({ page }) => {
  test.skip(!existsSync(REAL), 'real data not on this machine')
  await page.goto('/data/upload')
  await page.locator('input[type=file]').setInputFiles(REAL)
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: /^Import .* events$/ }).click()
  await expect(page.getByText('156 of 156 cases')).toBeVisible()
  await page.getByRole('link', { name: 'Process Map' }).click()
  await page.getByLabel('Highlight happy path').check()
  await expect(page.getByTestId('happy-path')).toHaveText(`Happy path: ${HAPPY}`)
})
