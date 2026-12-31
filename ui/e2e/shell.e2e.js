import { test, expect, sidebar } from './fixtures.js';

test('the shell loads with the sidebar', async ({ page }) => {
  const statusRequests = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/status') statusRequests.push(request);
  });
  await page.goto('/');
  await expect(page).toHaveTitle('My cuts · FansCut');
  const side = sidebar(page);
  await expect(side).toBeVisible();
  await expect(side.getByRole('link', { name: 'FansCut home' })).toBeVisible();
  await expect(side.getByRole('link', { name: /^FansCut \d/ })).toBeVisible();
  expect(statusRequests).toHaveLength(1);
  await expect(page.locator('nav.tabbar')).toBeHidden();
});

test('a failed app download offers a retry on the same page', async ({ page }) => {
  const appScript = '**/assets/main-*.js';
  await page.route(appScript, (route) => route.abort());
  await page.goto('/library');
  await expect(page.getByRole('status')).toHaveText('FansCut couldn’t open');
  await page.unroute(appScript);
  await page.getByRole('link', { name: 'reload this page' }).click();
  await expect(page).toHaveURL('/library');
  await expect(page.getByRole('heading', { name: 'Shows' })).toBeVisible();
});

test('the sidebar stays in view and opens the next long page at the top', async ({ page }) => {
  await page.goto('/library');
  await expect(page.getByRole('heading', { name: 'Shows' })).toBeVisible();
  // Keep both pages tall even while the next one loads, so the browser cannot reset the scroll for us.
  await page.addStyleTag({ content: 'main { min-height: 300vh; }' });
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  expect(await page.evaluate(() => window.scrollY > window.innerHeight)).toBe(true);
  const side = sidebar(page);
  await expect(side).toBeInViewport({ ratio: 1 });
  await side.getByRole('link', { name: /^Activity/ }).click();
  await expect(page).toHaveURL('/jobs');
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
});

test('the library still scrolls to a linked section', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 360 });
  await page.goto('/library#movies-h');
  await expect(page.locator('#movies-h')).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
});

test('a short window lets the sidebar scroll independently of the page', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 300 });
  await page.goto('/library');
  const side = sidebar(page);
  const version = side.getByRole('link', { name: /^FansCut \d/ });
  await expect(version).toBeVisible();
  await expect(version).not.toBeInViewport();
  await side.hover();
  await page.mouse.wheel(0, 500);
  await expect(version).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

test('the page starts beside the sidebar just above the phone breakpoint', async ({ page }) => {
  await page.setViewportSize({ width: 761, height: 680 });
  await page.goto('/library');
  await expect(sidebar(page)).toBeInViewport();
  await expect(page.getByRole('link', { name: 'Categories', exact: true })).toBeInViewport({ ratio: 1 });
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
    // All five links fit without a swipe.
    await expect(tabbar.getByRole('link', { name: 'Settings' })).toBeInViewport({ ratio: 1 });
    await tabbar.getByRole('link', { name: 'Settings' }).click();
    await expect(page).toHaveURL('/settings');
    await expect(tabbar.getByRole('link', { name: 'Settings' })).toBeInViewport({ ratio: 1 });
  });
});
