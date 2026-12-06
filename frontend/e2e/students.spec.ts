import { expect, test, type Page } from '@playwright/test'
import { pickSample } from './helpers'

async function loadSample(page: Page, name: 'P2P' | 'MTO', cases: number) {
  await page.goto('/data')
  await pickSample(page, name)
  await expect(page).toHaveURL(/ds=/)
  await expect(page.getByText(`${cases} of ${cases} cases`)).toBeVisible()
}

async function openStudent(page: Page, query: string, pick: string) {
  await page.getByRole('link', { name: 'Students', exact: true }).click()
  const box = page.getByRole('combobox', { name: 'Student ID, number or SAP document' })
  await expect(page.getByTestId('student-id')).toHaveCount(0) // back on the picker, search box reset
  await box.fill(query)
  await page.getByRole('option', { name: new RegExp(`^${pick}`) }).click()
  await expect(page.getByTestId('student-id')).toHaveText(pick)
}

function issue(page: Page, rule: string) {
  return page.getByTestId('issues').locator(`[data-rule="${rule}"]`)
}

test('student view: LEARN-703 created a PO without a requisition', async ({ page }) => {
  await loadSample(page, 'P2P', 51)
  await openStudent(page, '703', 'LEARN-703')
  await expect(page.getByTestId('status')).toHaveAttribute('data-status', 'complete_issues')
  const i = issue(page, 'po_without_pr')
  await expect(i.getByTestId('issue-message')).toHaveText('PO 4500000103 was created without a purchase requisition.')
  await expect(i.getByTestId('tcode')).toHaveText('Transaction ME51N')
  // checklist: requisition missing, the rest done with SAP documents
  const checklist = page.getByTestId('checklist')
  await expect(checklist.locator('tr[data-step="Create Purchase Requisition"]')).toHaveAttribute('data-state', 'missing')
  await expect(checklist.locator('tr[data-step="Create Purchase Order"]')).toContainText('4500000103')
  // cohort comparison and swimlane are present
  await expect(page.getByTestId('cmp-throughput')).toBeVisible()
  await expect(page.getByTestId('lanes').locator('[data-mark="missing"]').first()).toBeVisible()

  // CSV export
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: 'CSV', exact: true }).click()])
  expect(dl.suggestedFilename()).toBe('studentflow_LEARN-703.csv')

  // German: the diagnosis switches language too
  await page.getByRole('button', { name: 'Deutsch' }).click()
  await expect(i.getByTestId('issue-message')).toHaveText('Bestellung 4500000103 wurde ohne Bestellanforderung angelegt.')
  await page.getByRole('button', { name: 'English' }).click()
})

test('student view: BPRO-04 and BPRO-09 in the make-to-order sample', async ({ page }) => {
  await loadSample(page, 'MTO', 53)
  await openStudent(page, 'bpro-04', 'BPRO-04')
  await expect(page.getByTestId('status')).toHaveAttribute('data-status', 'incomplete')
  let i = issue(page, 'goods_issue_missing')
  await expect(i.getByTestId('issue-message')).toHaveText('Goods issue for delivery 80000104 was never posted.')
  await expect(i.getByTestId('tcode')).toHaveText('Transaction VL02N')

  // the number alone is enough
  await openStudent(page, '09', 'BPRO-09')
  i = issue(page, 'operation_not_confirmed')
  await expect(i.getByTestId('issue-message')).toHaveText('Operation 0020 of production order 1000417 (Engine) is not confirmed.')
  await expect(i.getByTestId('tcode')).toHaveText('Transaction CO11N')
})

test('cohort: counts, heatmap and click-through to the student view', async ({ page }) => {
  await loadSample(page, 'P2P', 51)
  await page.getByRole('link', { name: 'Cohort', exact: true }).click()
  await expect(page.getByTestId('count-complete')).toContainText('46')
  await expect(page.getByTestId('count-complete_issues')).toContainText('3')
  await expect(page.getByTestId('count-incomplete')).toContainText('2')

  const table = page.getByTestId('cohort-table')
  const row703 = table.locator('tr[data-student="LEARN-703"]')
  await expect(row703.locator('td[data-state="missing"]')).toHaveCount(1)
  await expect(row703.getByTitle('LEARN-703, Create Purchase Requisition: missing')).toBeVisible()

  // status tile filters the table
  await page.getByTestId('count-incomplete').click()
  await expect(table.locator('tbody tr')).toHaveCount(2)
  await page.getByTestId('count-incomplete').click()

  // sort by issues, then open a student
  await page.getByRole('button', { name: 'Sort by Issues' }).click()
  await expect(table.locator('tbody tr').first()).toHaveAttribute('data-student', /LEARN-70[37]|LEARN-72[1]|LEARN-734/)
  await page.getByRole('link', { name: 'Open LEARN-703' }).click()
  await expect(page).toHaveURL(/\/students\?.*student=LEARN-703/)
  await expect(issue(page, 'po_without_pr')).toBeVisible()
})
