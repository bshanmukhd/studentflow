import { expect, test } from '@playwright/test'

test('a folder connection loads P2P, shows its status and the data-as-of line; passwords never come back', async ({ page, request }) => {
  await page.goto('/data')
  await page.getByRole('link', { name: 'SAP connections' }).first().click()
  await expect(page.getByRole('heading', { name: 'SAP connections' })).toBeVisible()

  await page.getByRole('button', { name: 'Add connection' }).click()
  const form = page.getByTestId('conn-form')
  await form.getByRole('textbox', { name: 'Name' }).fill('Exports 204')
  await form.getByLabel('Source').selectOption('folder')
  await form.getByRole('textbox', { name: 'Folder' }).fill('/tmp/sf-e2e/sap204')
  await form.getByLabel('Make-to-Order (sales and production)').uncheck() // preset without the SDK
  await form.getByLabel('Procure-to-Pay (MM purchasing)').check()
  await form.getByRole('button', { name: 'Save' }).click()

  const card = page.getByTestId('conn-card')
  await card.getByRole('button', { name: 'Test connection' }).click()
  await expect(page.getByTestId('test-result')).toContainText('read test on EKPO ok')
  await card.getByRole('button', { name: 'Check authorizations' }).click()
  await expect(page.getByTestId('auth-result')).toContainText('LFA1')

  await card.getByRole('button', { name: 'Refresh now' }).click()
  await expect(page.getByTestId('conn-status')).toContainText('full', { timeout: 20_000 })
  await expect(page.getByTestId('conn-status')).toContainText('EKBE')

  // the new dataset carries the as-of line in the header
  await page.goto('/')
  const id = await page.locator('#ds-picker option', { hasText: 'Exports 204' }).getAttribute('value')
  await page.getByLabel('Dataset').selectOption(id!)
  await expect(page.getByTestId('data-as-of')).toContainText('Data as of')

  // an RFC connection: the password is stored but never returned
  const r = await request.post('/api/sap/connections', {
    data: { name: 'S4 204', kind: 'rfc', templates: ['p2p'], password: 'n0t-returned', params: { ashost: 's4.example', sysnr: '00', client: '204', user: 'RFC_READ' } },
  })
  expect(await r.text()).not.toContain('n0t-returned')
  expect(await (await request.get('/api/sap/connections')).text()).not.toContain('n0t-returned')
  // with an RFC connection and no SAP SDK on the test machine, the page says so
  await page.goto('/data/live')
  await expect(page.getByTestId('no-sdk')).toBeVisible()
})
