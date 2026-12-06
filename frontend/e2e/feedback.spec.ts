import { expect, test } from '@playwright/test'
import { pickSample } from './helpers'

test('tutor marks a diagnosis as wrong; the rules page counts it and tries edits', async ({ page }) => {
  await page.goto('/data')
  await pickSample(page, 'P2P')
  await expect(page.getByText('51 of 51 cases')).toBeVisible()

  await page.getByRole('link', { name: 'Students', exact: true }).click()
  await page.getByRole('combobox', { name: 'Student ID, number or SAP document' }).fill('703')
  await page.getByRole('option', { name: /^LEARN-703/ }).click()
  const issue = page.getByTestId('issues').locator('li[data-rule="po_without_pr"]')
  await issue.getByRole('button', { name: 'Wrong' }).click()
  await issue.getByLabel(/Why is it wrong/).fill('allowed in this exercise')
  await issue.getByRole('button', { name: 'Mark as wrong' }).click()
  await expect(page.getByTestId('issues').locator('li[data-rule="po_without_pr"]')).toHaveCount(0)
  await expect(page.getByTestId('dismissed')).toContainText('1 marked as wrong')

  await page.getByRole('link', { name: 'Rules', exact: true }).click()
  const row = page.getByTestId('rules').locator('tr[data-rule="po_without_pr"]')
  await expect(row).toContainText('allowed in this exercise')
  await expect(row.locator('td').nth(3)).toContainText('1')
  await page.getByRole('button', { name: 'Try on this dataset' }).click()
  await expect(page.getByText(/rules OK/)).toBeVisible()

  // undo restores the issue
  await page.goBack()
  await page.getByTestId('dismissed').locator('summary').click()
  await page.getByTestId('dismissed').getByRole('button', { name: 'Undo' }).click()
  await expect(page.getByTestId('issues').locator('li[data-rule="po_without_pr"]')).toHaveCount(1)
})
