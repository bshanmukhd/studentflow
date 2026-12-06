import { expect, test, type Page } from '@playwright/test'

async function lookup(page: Page, id: string, exercise?: string) {
  if (exercise) await page.getByLabel('Exercise').selectOption({ label: exercise })
  await page.getByLabel('Your student ID').fill(id)
  await page.getByLabel('Your student ID').press('Enter')
}

test.beforeEach(async ({ request }) => {
  for (const s of ['mto', 'p2p']) expect((await request.post(`/api/samples/${s}`)).ok()).toBeTruthy()
})

test('demo students see their issues, the transaction and steps with their own documents', async ({ page }) => {
  await page.goto('/check')
  await expect(page.getByRole('link', { name: 'Overview' })).toHaveCount(0) // no tutor navigation

  const t0 = Date.now()
  await lookup(page, '04')
  const gi = page.locator('[data-rule="goods_issue_missing"]')
  await expect(gi).toBeVisible({ timeout: 2000 })
  expect(Date.now() - t0).toBeLessThan(2000)
  await expect(page.getByTestId('check-issue')).toHaveCount(1)
  await expect(gi.getByTestId('tcode')).toHaveText('VL02N')
  await expect(gi.getByTestId('fix-steps')).toContainText('Enter your delivery 80000104 and press Enter.')
  await expect(page.getByTestId('check-status')).toContainText('Not finished')

  // the help bot: free text, then the issue's own quick reply
  await page.getByLabel('Ask a question').fill('where do I enter the delivery?')
  await page.getByLabel('Ask a question').press('Enter')
  const answer = page.getByTestId('bot-answer').last()
  await expect(answer).toContainText('VL02N')
  await expect(answer).toContainText('80000104')
  await page.getByLabel('Ask a question').fill('how do I bake a cake')
  await page.getByLabel('Ask a question').press('Enter')
  await expect(page.getByTestId('bot-none')).toContainText("I can't answer that one. Please ask your tutor in the next session.")

  await lookup(page, 'BPRO-09')
  const op = page.locator('[data-rule="operation_not_confirmed"]')
  await expect(op.getByTestId('tcode')).toHaveText('CO11N')
  await expect(op.getByTestId('fix-steps')).toContainText('1000417')
  await expect(op.getByTestId('fix-steps')).toContainText('0020')
  await op.getByRole('button', { name: 'Ask about this issue' }).click()
  await expect(page.getByTestId('bot-answer').last()).toContainText('CO11N')

  await lookup(page, '703', 'GBI MM Case Study (Procure-to-Pay)')
  const pr = page.locator('[data-rule="po_without_pr"]')
  await expect(pr.getByTestId('tcode')).toHaveText('ME51N')
  await expect(page.getByTestId('check-issue')).toHaveCount(1)

  // German, and an ID that is not there reveals nothing
  await page.getByRole('button', { name: 'DE' }).click()
  await expect(pr).toContainText('Was ist falsch')
  await page.getByLabel('Deine Studierenden-ID').fill('999')
  await page.getByLabel('Deine Studierenden-ID').press('Enter')
  await expect(page.getByRole('alert')).toHaveText('Keine Daten für diese ID gefunden.')
})

test('a tutor edit shows up on the student page at once', async ({ page }) => {
  await page.goto('/selfcheck')
  await page.getByRole('button', { name: 'Edit post_goods_issue' }).click()
  await page.getByLabel('Check it worked EN').fill('E2E check: document flow shows the goods issue.')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByTestId('kb-editor')).toHaveCount(0)

  await page.goto('/check')
  await lookup(page, '04')
  await expect(page.locator('[data-rule="goods_issue_missing"]')).toContainText('E2E check: document flow shows the goods issue.')
})

test('with self-check off, /check says so', async ({ page }) => {
  await page.route('**/api/check/config', (r) => r.fulfill({ json: { enabled: false } }))
  await page.goto('/check')
  await expect(page.getByTestId('not-active')).toContainText('not active')
  await expect(page.getByLabel('Your student ID')).toHaveCount(0)
})

test('the tutor UI warns when self-check runs on real data', async ({ page }) => {
  const warning = {
    en: "Self-check uses real student data without login. Anyone who knows a student ID can see that student's diagnosis. Use only on a local machine during tutoring.",
    de: 'x',
  }
  await page.route('**/api/kb', (r) => r.fulfill({ json: { enabled: true, mode: 'real', warning, exercises: [] } }))
  await page.goto('/data')
  await expect(page.getByTestId('real-data-warning')).toHaveText(warning.en)
})
