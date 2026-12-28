import { test, expect } from './fixtures.js';

// docs/SETTINGS-SPEC.md (marcarr repo): shared sections first, FansCut's own,
// then Notifications and Backup and About.
const SECTIONS = [
  ['general', 'General'], ['access', 'Access'], ['marcarr', 'Marcarr'], ['sources', 'Sources'], ['ai', 'AI'],
  ['tags', 'Tags'], ['programs', 'Programs'], ['output', 'Output'], ['plex-out', 'Add to Plex'], ['render', 'Rendering'], ['cut', 'Cut defaults'],
  ['markers', 'Markers'], ['posters', 'Posters'], ['auto', 'Automation'], ['data', 'Filler data'],
  ['system', 'Caches & network'], ['notify', 'Notifications'], ['backup', 'Backup'],
  ['about', 'About'],
];

test('settings renders every section', async ({ page }) => {
  await page.goto('/settings');
  const nav = page.getByRole('navigation', { name: 'Settings' });
  await expect(nav.getByRole('button')).toHaveText(SECTIONS.map(([, label]) => label));
  for (const [id, label] of SECTIONS) {
    await nav.getByRole('button', { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`[?&]section=${id}(&|$)`));
    await expect(nav.getByRole('button', { name: label, exact: true })).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('heading', { level: 2, name: label, exact: true })).toBeVisible();
  }
  await expect(page.getByRole('button', { name: 'Saved' })).toBeDisabled();
  await expect(page.getByText('All changes saved')).toBeVisible();
});

test('caches & network shows the cache rows', async ({ page }) => {
  await page.goto('/settings?section=system');
  const section = page.getByRole('region', { name: 'Caches & network' });
  for (const row of ['Posters and backdrops', 'Library listings', 'Catalogue lookups']) {
    await expect(section.getByText(row, { exact: true })).toBeVisible();
  }
  await expect(section.getByRole('button', { name: /^Clear / })).toHaveCount(3);
});

test('an edit marks the page dirty, Discard drops it and Save keeps it', async ({ page }) => {
  await page.goto('/settings?section=cut');
  const pad = page.getByLabel('Pad');
  const before = await pad.inputValue();
  await pad.fill('3.5');
  await expect(page.getByText('Unsaved changes')).toBeVisible();
  // switching sections keeps the draft
  await page.getByRole('navigation', { name: 'Settings' }).getByRole('button', { name: 'AI', exact: true }).click();
  await expect(page.getByText('Unsaved changes')).toBeVisible();
  await page.getByRole('button', { name: 'Discard' }).click();
  await page.getByRole('navigation', { name: 'Settings' }).getByRole('button', { name: 'Cut defaults' }).click();
  await expect(page.getByLabel('Pad')).toHaveValue(before);

  await page.getByLabel('Pad').fill('2.5');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByText('All changes saved')).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('Pad')).toHaveValue('2.5');
  await page.getByLabel('Pad').fill(before);
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByText('All changes saved')).toBeVisible();
});

test('secrets show as dots and Marcarr lists its status', async ({ page }) => {
  await page.goto('/settings?section=marcarr');
  const section = page.getByRole('region', { name: 'Marcarr' });
  await expect(section.getByLabel('URL')).toBeVisible();
  await expect(section.getByText(/Not set|••••/).first()).toBeVisible();
  await expect(section.getByRole('button', { name: 'Test', exact: true })).toBeVisible();
  await expect(section.getByText(/Not registering|Registering|Registered|Marcarr/).first()).toBeVisible();
  // Set (empty) or Change (already stored). Clear is shown when a secret is set.
  await expect(section.getByRole('button', { name: /^(Change|Set)$/ }).first()).toBeVisible();
  if (await section.getByRole('button', { name: 'Change' }).count()) {
    await expect(section.getByRole('button', { name: 'Clear', exact: true }).first()).toBeVisible();
  }
  // an old #hash link still opens its section
  await page.goto('/settings#ai');
  await expect(page.getByRole('heading', { level: 2, name: 'AI', exact: true })).toBeVisible();
});

test('the logs page loads entries', async ({ page }) => {
  await page.goto('/logs');
  await expect(page.getByRole('heading', { level: 1, name: 'Logs' })).toBeVisible();
  await expect(page.getByText(/\d+ entries/)).toBeVisible();
  await expect(page.getByText(/FansCut .* started/)).toBeVisible();
});

test('About uses the shared panel rows', async ({ page }) => {
  await page.goto('/settings?section=about');
  const section = page.getByRole('region', { name: 'About' });
  await expect(section.getByText('Version', { exact: true })).toBeVisible();
  await expect(section.getByText('This is the version that’s running.')).toBeVisible();
  await expect(section.getByText('Uptime', { exact: true })).toBeVisible();
  await expect(section.getByText('How long this process has been running.')).toBeVisible();
  await expect(section.getByRole('button', { name: 'Check', exact: true })).toBeVisible();
  await expect(section.getByText('Data folder', { exact: true })).toBeVisible();
  await expect(section.getByRole('link', { name: 'Open logs' })).toBeVisible();
  await expect(section.getByRole('link', { name: 'Health' })).toBeVisible();
  await expect(section.getByRole('link', { name: 'Source' })).toBeVisible();
  await expect(section.getByRole('link', { name: 'Docs' })).toBeVisible();
  await expect(section.getByRole('link', { name: 'Star on GitHub' })).toBeVisible();
});

test('leaving with unsaved changes uses the kit dialog, not window.confirm', async ({ page }) => {
  let nativeConfirm = 0;
  page.on('dialog', async (dialog) => { nativeConfirm += 1; await dialog.dismiss(); });
  await page.goto('/settings?section=cut');
  await page.getByLabel('Pad').fill('3.5');
  await expect(page.getByText('Unsaved changes')).toBeVisible();
  await page.getByRole('link', { name: 'Logs' }).click();
  const dialog = page.getByRole('dialog', { name: 'Leave settings?' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('You have unsaved changes. Leave this page?')).toBeVisible();
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toBeHidden();
  await expect(page).toHaveURL(/section=cut/);
  await expect(page.getByText('Unsaved changes')).toBeVisible();
  await page.getByRole('link', { name: 'Logs' }).click();
  await page.getByRole('dialog', { name: 'Leave settings?' }).getByRole('button', { name: 'Leave' }).click();
  await expect(page).toHaveURL(/\/logs/);
  expect(nativeConfirm).toBe(0);
});

test('Change on a secret shows Cancel', async ({ page }) => {
  await page.goto('/settings?section=marcarr');
  const section = page.getByRole('region', { name: 'Marcarr' });
  const change = section.getByRole('button', { name: /^(Change|Set)$/ }).first();
  await change.click();
  await expect(section.getByRole('button', { name: 'Cancel', exact: true }).first()).toBeVisible();
  await section.getByRole('button', { name: 'Cancel', exact: true }).first().click();
  await expect(section.getByRole('button', { name: /^(Change|Set)$/ }).first()).toBeVisible();
});
