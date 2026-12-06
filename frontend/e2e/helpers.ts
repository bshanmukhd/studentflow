import { expect, type Page } from '@playwright/test'

/** Load a sample and wait until it is the active dataset (another worker's identical sample may be active before). */
export async function pickSample(page: Page, name: string) {
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'POST' && /\/api\/samples\/\w+$/.test(r.url())),
    page.getByRole('button', { name: `Load sample: ${name}` }).first().click(),
  ])
  const { dataset_id } = await res.json()
  await expect(page).toHaveURL(new RegExp(`ds=${dataset_id}`))
}
