import { test, expect } from './fixtures.js';

test('a category: films in and out, its own poster, and one of your own', async ({ page }) => {
  await page.goto('/categories');
  await expect(page.getByRole('heading', { name: 'Categories', level: 1 })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Connect Plex or Jellyfin' })).toBeVisible(); // neither is there in this run
  await page.getByLabel('Find a category').fill('pix');
  await page.getByRole('link', { name: /^Pixar\s*3 films/ }).click();

  await expect(page.getByRole('heading', { name: 'Pixar', level: 1 })).toBeVisible();
  await expect(page.getByRole('switch', { name: 'Collection in Plex' })).toBeDisabled();
  await page.getByRole('button', { name: 'Leave out: Tide Pool Three' }).click();
  await expect(page.getByRole('heading', { name: 'Left out' })).toBeVisible();
  await page.getByRole('button', { name: 'Put back: Tide Pool Three' }).click();
  await expect(page.getByRole('heading', { name: 'Left out' })).toHaveCount(0);

  await page.getByLabel('Name', { exact: true }).fill('Lamp films');
  await page.getByLabel('Name', { exact: true }).press('Enter');
  await expect(page.getByRole('heading', { name: 'Lamp films', level: 1 })).toBeVisible();
  await page.getByRole('button', { name: 'Use its first name' }).click();
  await expect(page.getByRole('heading', { name: 'Pixar', level: 1 })).toBeVisible();

  await page.getByRole('link', { name: 'Design a poster' }).click();
  await page.getByRole('button', { name: 'Use this poster' }).click();
  await page.getByRole('button', { name: 'Back to the collage' }).click();
  await expect(page.getByRole('button', { name: 'Back to the collage' })).toHaveCount(0);

  await page.goto('/categories');
  await page.getByRole('button', { name: 'New category' }).click();
  await page.getByLabel('Name of the new category').fill('Rainy days');
  await page.getByRole('button', { name: 'Make it' }).click();
  await expect(page.getByRole('heading', { name: 'Rainy days', level: 1 })).toBeVisible();
  await page.getByLabel('Find a film to add').fill('two');
  await page.getByRole('button', { name: /^Add Tide Pool Two/ }).click();
  await expect(page.getByRole('button', { name: 'Leave out: Tide Pool Two' })).toBeVisible();
  await page.getByRole('button', { name: 'Delete this category' }).click();
  await page.getByRole('button', { name: /^Delete it, and its collections/ }).click();
  await expect(page).toHaveURL(/\/categories$/);
  await expect(page.getByRole('link', { name: /^Rainy days/ })).toHaveCount(0);
});
