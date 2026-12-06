import { expect, test } from '@playwright/test'
import { pickSample } from './helpers'

async function loadSample(page: import('@playwright/test').Page) {
  await page.goto('/data')
  await pickSample(page, 'P2P')
  await expect(page).toHaveURL(/ds=/)
  await expect(page.getByText('51 of 51 cases')).toBeVisible()
}

test('overview: tiles, top issue filters every page', async ({ page }) => {
  await loadSample(page)
  await page.getByRole('link', { name: 'Overview' }).click()
  await expect(page.getByText('Median throughput')).toBeVisible()
  const issue = page.getByRole('button', { name: /^PO without purchase requisition/ })
  await issue.click()
  await expect(page.getByText('1 of 51 cases', { exact: true })).toBeVisible()
  await expect(issue).toHaveAttribute('aria-pressed', 'true')
  // the filter follows to the data page
  await page.getByRole('link', { name: 'Data' }).click()
  await expect(page.getByRole('cell', { name: 'LEARN-703' }).first()).toBeVisible()
  await expect(page.getByText('1 of 51 cases', { exact: true })).toBeVisible()
})

test('kpis: breakdown by student, build and save a custom KPI', async ({ page }) => {
  await loadSample(page)
  await page.getByRole('link', { name: 'KPIs' }).click()
  await page.getByRole('button', { name: /^Invoice before goods receipt/ }).click()
  await expect(page.getByTestId('kpi-value')).toHaveText(/%/)
  await page.getByRole('combobox', { name: 'Breakdown by' }).selectOption({ label: 'Student' })
  await page.getByRole('button', { name: 'Table', exact: true }).click()
  await expect(page.getByRole('cell', { name: 'LEARN-707' })).toBeVisible()

  await page.getByRole('button', { name: 'New KPI' }).click()
  await page.getByPlaceholder('e.g. PO changed after GR').fill('No invoice entered')
  await page.getByLabel('not', { exact: true }).check()
  await page.getByLabel('activity', { exact: true }).selectOption('Enter Invoice')
  await expect(page.getByTestId('kpi-preview')).toHaveText('2.0 %')
  await expect(page.getByText('1 of 51 cases', { exact: true })).toBeVisible()
  await page.getByLabel('Show in "Top issues" on the overview').check()
  await page.getByRole('button', { name: 'Save KPI' }).click()
  await expect(page.getByRole('button', { name: /^No invoice entered/ })).toBeVisible()

  await page.getByRole('link', { name: 'Overview' }).click()
  await expect(page.getByRole('button', { name: /^No invoice entered/ })).toBeVisible()
})
