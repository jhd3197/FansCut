import { test, expect, sidebar } from './fixtures.js';

test('the shell loads with the sidebar', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveTitle('My cuts · FansCut');
  const side = sidebar(page);
  await expect(side).toBeVisible();
  await expect(side.getByRole('link', { name: 'FansCut home' })).toBeVisible();
  await expect(page.locator('nav.tabbar')).toBeHidden();
});

test('the sidebar reaches every section', async ({ page }) => {
  await page.goto('/');
  const side = sidebar(page);
  const sections = [
    ['Community', '/community', /Community · FansCut/],
    ['Library', '/library', /Library · FansCut/],
    ['Activity', '/jobs', /Activity · FansCut/],
    ['Settings', '/settings', /Settings · FansCut/],
    ['My cuts', '/', /My cuts · FansCut/],
  ];
  for (const [name, path, title] of sections) {
    // the number of running jobs may follow the name ("Activity 2")
    const link = side.getByRole('link', { name: new RegExp(`^${name}(\\s|$)`) });
    await link.click();
    await expect(page).toHaveURL(path);
    await expect(page).toHaveTitle(title);
    await expect(link).toHaveAttribute('aria-current', 'page');
  }
  // the version opens About; the log is beside the jobs
  await side.getByRole('link', { name: /^FansCut \d/ }).click();
  await expect(page).toHaveURL('/settings?part=about');
  await side.getByRole('link', { name: /^Activity/ }).click();
  await page.getByRole('link', { name: 'Logs', exact: true }).click();
  await expect(page).toHaveURL('/logs');
  await expect(page.getByRole('heading', { level: 1, name: 'Logs' })).toBeVisible();
});

test('an unknown route shows the empty state', async ({ page }) => {
  await page.goto('/no-such-page');
  await expect(page.getByText('Nothing here.')).toBeVisible();
  await page.getByRole('link', { name: 'Back to My cuts' }).click();
  await expect(page).toHaveURL('/');
});

test.describe('phone layout', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('shows the tab bar and hides the sidebar', async ({ page }) => {
    await page.goto('/');
    const tabbar = page.locator('nav.tabbar');
    await expect(tabbar).toBeVisible();
    await expect(sidebar(page)).toBeHidden();
    await tabbar.getByRole('link', { name: 'Library' }).click();
    await expect(page).toHaveURL('/library');
    await expect(page.getByRole('link', { name: /Harbor Lights/ })).toBeVisible();
    // the last ones are a swipe away, and stay in view once opened
    await tabbar.getByRole('link', { name: 'Settings' }).click();
    await expect(page).toHaveURL('/settings');
    await expect(tabbar.getByRole('link', { name: 'Settings' })).toBeInViewport({ ratio: 1 });
  });
});
