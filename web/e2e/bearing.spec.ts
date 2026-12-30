import { expect, test, type Page } from '@playwright/test';

test.beforeEach(({ page }) => { page.on('pageerror', (e) => { throw e; }); });
async function enter(page: Page, role: 'Engineer' | 'Viewer') {
  await page.goto('/login');
  await page.getByRole('button', { name: role }).click();
  await page.waitForURL(/machines/);
}

test('the worst machine comes first and shows where it knocks', async ({ page }) => {
  await enter(page, 'Viewer');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('1 of 9 machines need you now');
  await page.locator('.urgent a').click();
  await expect(page.getByRole('heading', { name: 'Exhaust fan 3' })).toBeVisible();
  await expect(page.getByText('The lines stand exactly where this would knock')).toBeVisible();
  const chart = page.getByRole('img', { name: 'What the forecast said each day' });
  await chart.focus();
  await page.keyboard.press('ArrowLeft');
  await expect(page.locator('.tip')).toContainText('days left');
  // A viewer has no buttons that would not work.
  await expect(page.getByRole('button', { name: 'Bearing changed' })).toHaveCount(0);
});

test('an engineer adds a machine, uploads a measurement and connects a sensor', async ({ page, request }) => {
  await enter(page, 'Engineer');
  await page.getByRole('button', { name: 'Add machine' }).click();
  await page.getByLabel('Code').fill('tst-9');
  await page.getByLabel('Name').fill('Test blower');
  await page.getByLabel('Bearing', { exact: true }).fill('6205');
  await expect(page.getByLabel('Rolling elements')).toHaveValue('9');
  await page.getByLabel('Speed, rpm').fill('1480');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('0 of 11 measurements')).toBeVisible();

  const wave = Array.from({ length: 8192 }, (_, i) => (Math.sin(i * 0.12) + Math.sin(i * 1.7) * 0.4 + ((i * 7919) % 101) / 100).toFixed(4));
  await page.getByRole('button', { name: 'Upload measurement' }).click();
  await page.getByLabel('File').setInputFiles({ name: 'wave.csv', mimeType: 'text/csv', buffer: Buffer.from(`time,a\n${wave.map((v, i) => `${(i / 12800).toFixed(7)},${v}`).join('\n')}`) });
  await page.getByRole('dialog').getByRole('button', { name: 'Upload', exact: true }).click();
  await expect(page.getByText('1 of 11 measurements')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Inside one measurement' })).toBeVisible();

  await page.goto('/settings');
  await page.getByLabel('What is it for?').fill('Gateway');
  await page.getByRole('button', { name: 'Make key' }).click();
  const key = await page.getByLabel('Your new key').last().inputValue();
  const reply = await request.post('/api/v1/machines/TST-9/readings', { headers: { Authorization: `Bearer ${key}` }, data: { samples: wave.map(Number), rate: 12800, temperature: 44 } });
  expect(await reply.json()).toMatchObject({ state: 'new' });
});

test('a changed bearing starts afresh and is counted', async ({ page }) => {
  await enter(page, 'Engineer');
  await page.goto('/alerts');
  await page.locator('.alerts li', { hasText: 'Exhaust fan 3' }).getByRole('button', { name: 'I take care of it' }).click();
  await expect(page.getByText('Mira Lind takes care of it')).toBeVisible();
  await page.getByRole('link', { name: 'Exhaust fan 3' }).first().click();
  await page.getByRole('button', { name: 'Bearing changed' }).click();
  await page.getByRole('radio', { name: 'Damage on the outer race' }).check();
  await page.getByLabel('Note').fill('Pitted all the way round');
  await page.getByRole('button', { name: 'Start with the new bearing' }).click();
  await expect(page.getByText('The app had said so')).toBeVisible();
  await expect(page.getByText('0 of 11 measurements')).toBeVisible();
  await page.goto('/model');
  await expect(page.getByText('4 of 5').first()).toBeVisible();
});

test('every page fits a phone in Bangla', async ({ browser }) => {
  const page = await (await browser.newContext({ viewport: { width: 375, height: 760 }, locale: 'bn-BD' })).newPage();
  const problems: string[] = [];
  page.on('console', (m) => { if (m.type() === 'error') problems.push(m.text()); });
  await page.goto('/login');
  await page.getByRole('button', { name: 'প্রকৌশলী' }).click();
  await page.waitForURL(/machines/);
  const id = (await (await page.request.get('/api/machines')).json() as { id: number }[])[1]!.id;
  for (const path of ['/', '/machines', `/machines/${id}`, '/alerts', '/model', '/settings']) {
    await page.goto(path);
    await page.waitForLoadState('networkidle');
    await expect(page.locator('main')).toContainText(/[\u0980-\u09ff]/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), path).toBeLessThanOrEqual(0);
  }
  expect(problems).toEqual([]);
});
