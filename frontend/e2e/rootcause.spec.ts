import { expect, test } from '@playwright/test'
import { pickSample } from './helpers'

test('root cause: the planted late payer explains incomplete O2C cases', async ({ page }) => {
  await page.goto('/data')
  await pickSample(page, 'O2C')
  await expect(page).toHaveURL(/ds=/)
  await expect(page.getByText('41 of 41 cases')).toBeVisible()

  await page.getByRole('link', { name: 'Root Cause', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Root cause analysis' })).toBeVisible()
  await page.getByRole('combobox', { name: 'Issue' }).selectOption('kpi:stopped_incomplete')
  await expect(page).toHaveURL(/issue=kpi%3Astopped_incomplete|issue=kpi:stopped_incomplete/)

  const factors = page.getByTestId('rc-factors')
  const first = factors.locator('tbody tr').first()
  await expect(first).toContainText('Rocky Mountain Bike Shop')
  await expect(first).toContainText('80 %')
  await expect(page.getByTestId('rc-attributes').locator('li').first()).toContainText(/Customer( name)?/)

  // drill down: the drawer lists the factor's cases that have the issue
  await first.getByRole('button', { name: /Rocky Mountain Bike Shop/ }).click()
  await expect(page.getByText('Incomplete cases · Customer = Rocky Mountain Bike Shop')).toBeVisible()
  await expect(page.getByText('8 rows')).toBeVisible()
})

test('PDF export: student report and cohort download as PDF', async ({ page }) => {
  await page.goto('/data')
  await pickSample(page, 'P2P')
  await expect(page.getByText('51 of 51 cases')).toBeVisible()

  await page.getByRole('link', { name: 'Cohort', exact: true }).click()
  const [cohort] = await Promise.all([page.waitForEvent('download'), page.getByTestId('cohort-pdf').click()])
  expect(cohort.suggestedFilename()).toMatch(/\.pdf$/)

  await page.getByRole('link', { name: 'Students', exact: true }).click()
  await page.getByRole('combobox', { name: 'Student ID, number or SAP document' }).fill('707')
  await page.getByRole('option', { name: /^LEARN-707/ }).click()
  const [student] = await Promise.all([page.waitForEvent('download'), page.getByTestId('student-pdf').click()])
  expect(student.suggestedFilename()).toBe('studentflow_LEARN-707.pdf')
  const buf = await (await student.createReadStream()).toArray()
  expect(Buffer.concat(buf).subarray(0, 4).toString()).toBe('%PDF')
})
