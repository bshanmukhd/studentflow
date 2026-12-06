import { expect, test } from '@playwright/test'
import { pickSample } from './helpers'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))

async function loadSample(page: import('@playwright/test').Page) {
  await page.goto('/data')
  await pickSample(page, 'P2P')
  await expect(page).toHaveURL(/ds=/)
  await expect(page.getByText('51 of 51 cases')).toBeVisible()
}

test('conformance: sample model, deviation drill-down, case detail', async ({ page }) => {
  await loadSample(page)
  await page.getByRole('link', { name: 'Overview' }).click()
  await expect(page.getByRole('button', { name: /Conformance rate\s*86 %/ })).toBeVisible()

  await page.getByRole('link', { name: 'Conformance' }).click()
  await expect(page.getByTestId('cf-rate')).toHaveText('86 %')
  await expect(page.getByText('44 of 51 cases without deviations')).toBeVisible()
  // the model graph shows each step with its counts
  await expect(page.getByRole('button', { name: /^Create Purchase Requisition: done in 50 cases, missing in 1$/ })).toBeVisible()

  // invoice before goods receipt is a swap; the alignment may name either step as the displaced one
  await page.getByLabel(/^Wrong order: (Enter Invoice|Post Goods Receipt)/).click()
  const drawer = page.getByRole('dialog', { name: /^Wrong order: (Enter Invoice|Post Goods Receipt)$/ })
  await expect(drawer.getByRole('cell', { name: 'LEARN-707' })).toBeVisible()
  await drawer.getByRole('cell', { name: 'LEARN-707' }).click()
  const caseDrawer = page.getByRole('dialog', { name: /^Case 4500000107-10/ })
  await expect(caseDrawer.getByText('1 deviations · fitness')).toBeVisible()
  await expect(caseDrawer.getByText(/done after (Create Purchase Order|Enter Invoice); expected after (Post Goods Receipt|Create Purchase Order)/)).toBeVisible()
  await page.keyboard.press('Escape')
  await drawer.getByRole('button', { name: 'Apply as filter' }).click()
  await expect(page.getByText('1 of 51 cases', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Clear all' }).click()

  // global filter: only conforming cases
  await page.getByRole('button', { name: /^Conformance/ }).first().click()
  await page.getByRole('button', { name: 'Fits the model' }).click()
  await expect(page.getByText('44 of 51 cases', { exact: true })).toBeVisible()
})

test('conformance: upload a strict BPMN, set allowed times, rebuild in the editor', async ({ page }) => {
  await loadSample(page)
  await page.getByRole('link', { name: 'Conformance' }).click()
  await expect(page.getByTestId('cf-rate')).toHaveText('86 %')

  // strict model: every step once -> the usual 3 RFQs become deviations
  await page.getByTestId('bpmn-input').setInputFiles(join(HERE, 'fixtures', 'p2p_strict.bpmn'))
  await expect(page.getByText(/BPMN file p2p_strict\.bpmn/)).toBeVisible()
  await expect(page.getByTestId('cf-rate')).toHaveText('0 %')

  for (const [step, n] of [['Create RFQ', '3'], ['Maintain Quotation', '3'], ['Reject Quotation', '2'], ['Post Goods Receipt', '2']]) {
    await page.getByLabel(`Allowed times: ${step}`).fill(n)
  }
  await page.getByRole('button', { name: 'Save and recheck' }).click()
  await expect(page.getByTestId('cf-rate')).toHaveText('86 %')

  // delete, then rebuild from the happy path with typical counts
  page.once('dialog', (d) => d.accept())
  await page.getByRole('button', { name: 'Delete model' }).click()
  await expect(page.getByText('No target model yet')).toBeVisible()
  await page.getByRole('button', { name: 'Build from happy path' }).click()
  await expect(page.getByLabel('Step 1', { exact: true })).toHaveValue('Create Purchase Requisition')
  await expect(page.getByLabel('Step 8', { exact: true })).toHaveValue('Clear Invoice (Payment)')
  await page.getByRole('button', { name: 'Save and check cases' }).click()
  await expect(page.getByText('Built in the editor')).toBeVisible()
  await expect(page.getByTestId('cf-rate')).toHaveText(/\d+ %/)

  // German UI
  await page.getByRole('button', { name: 'Deutsch' }).click()
  await expect(page.getByRole('heading', { name: 'Konformität', exact: true })).toBeVisible()
  await expect(page.getByText('Abweichungen über alle Fälle')).toBeVisible()
})
