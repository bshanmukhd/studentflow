import { expect, test } from '@playwright/test'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SAMPLES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../samples')

test('SAP tables: sample P2P tables → preview → build → rebuild', async ({ page }) => {
  await page.goto('/data')
  await page.getByRole('button', { name: 'From SAP tables' }).first().click()
  await expect(page.getByRole('heading', { name: 'Build event log from SAP tables' })).toBeVisible()
  await page.getByRole('button', { name: 'Sample tables: P2P' }).click()
  await expect(page).toHaveURL(/raw=/)

  // tables imported and named from the file names
  for (const tb of ['CDHDR', 'EKPO', 'EKBE', 'BSAK']) await expect(page.getByRole('cell', { name: tb, exact: true }).first()).toBeVisible()
  // the P2P template is detected and selected
  await expect(page.getByRole('radio', { name: /Procure-to-Pay/ })).toBeChecked()

  // preview: the synthetic tables rebuild the sample log
  const stats = page.getByRole('heading', { name: 'Preview event log' }).locator('xpath=ancestor::section')
  await expect(stats.getByText('666', { exact: true })).toBeVisible()
  await expect(stats.getByText('51', { exact: true })).toBeVisible()
  await expect(page.getByText('all 50 pass')).toBeVisible()
  await expect(page.getByRole('row', { name: /Clear Invoice \(Payment\) EKBE/ })).toBeVisible()

  // look at raw rows of a table
  await page.getByRole('button', { name: 'Show rows of EKKO' }).click()
  await expect(page.getByText(/First \d+ rows of EKKO/)).toBeVisible()

  await page.getByRole('button', { name: 'Build event log' }).click()
  await expect(page).toHaveURL(/\/\?ds=/)
  await expect(page.getByText('51 of 51 cases')).toBeVisible()

  await page.getByRole('link', { name: 'Data', exact: true }).click()
  await expect(page.getByText('Built from SAP tables with template p2p')).toBeVisible()
  await page.getByRole('button', { name: 'Rebuild from SAP tables' }).click()
  await expect(page.getByText('Rebuilt: 666 events')).toBeVisible()
})

test('SAP tables: upload a zip, remove a required table, template fit updates', async ({ page }) => {
  await page.goto('/data/sap')
  await page.getByLabel('Drop SAP table exports here (.xlsx, .csv, .zip), or click to choose').setInputFiles(path.join(SAMPLES, 'sample_mto_sap_tables.zip'))
  await expect(page.getByRole('radio', { name: /Make-to-Order/ })).toBeChecked()
  await expect(page.getByText(/rows without a direct reference were assigned by the fallback rule/).first()).toBeVisible()

  page.once('dialog', (d) => d.accept())
  await page.getByRole('button', { name: 'Remove table VBAK' }).click()
  await expect(page.getByRole('cell', { name: 'VBAK', exact: true })).toHaveCount(0)
  await expect(page.locator('label', { hasText: 'Make-to-Order' }).getByText('Missing required: VBAK')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Build event log' })).toHaveCount(0)

  // German
  await page.getByRole('button', { name: 'Deutsch' }).click()
  await expect(page.getByRole('heading', { name: 'Event-Log aus SAP-Tabellen erstellen' })).toBeVisible()
  await expect(page.locator('label', { hasText: 'Kundenauftragsfertigung' }).getByText('Pflichttabellen fehlen: VBAK')).toBeVisible()
  await page.getByRole('button', { name: 'English' }).click()
})
