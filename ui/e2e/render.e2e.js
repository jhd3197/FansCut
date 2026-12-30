import { execFileSync } from 'node:child_process';
import { test, expect } from './fixtures.js';

test('render a season, verify its chapters and keep the cached export', async ({ page, request }) => {
  await page.goto('/library');
  await page.getByRole('link', { name: /Harbor Lights/ }).click();
  await page.getByRole('link', { name: /Season 1\b/ }).click();
  await page.getByRole('button', { name: 'Build cut' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByText('Options for this run').click();
  // The settings tests may change the global padding while this dialog is open.
  await dialog.getByLabel('Padding (s)').fill('1.5');
  const keep = dialog.getByLabel('Keep the rendered file');
  const refresh = dialog.getByLabel('Render again (ignore the cache)');

  async function render() {
    // the dialog also asks there whether it fits on the disk, which starts nothing
    const response = page.waitForResponse(r => r.url().endsWith('/render') && !r.request().postDataJSON()?.dry_run);
    await dialog.getByRole('button', { name: 'Render', exact: true }).click();
    const { id } = await (await response).json();
    const read = async () => (await request.get(`/api/jobs/${id}`)).json();
    await expect.poll(async () => (await read()).status, { timeout: 15000 }).toBe('done');
    return (await read()).result;
  }

  await keep.uncheck();
  await refresh.check();
  const first = await render();
  expect(first.keep).toBe(false);
  const probe = JSON.parse(execFileSync('ffprobe', ['-v', 'error', '-show_chapters',
    '-show_entries', 'format=duration', '-of', 'json', first.output], { encoding: 'utf8' }));
  expect(probe.chapters.map(c => c.tags.title.trim())).toEqual(['S01E01', 'S01E02', 'S01E03']);
  expect(Number(probe.format.duration)).toBeCloseTo(18, 0);

  await keep.check();
  await refresh.uncheck();
  expect(await render()).toMatchObject({ cached: true, keep: true, output: first.output });
  await expect(dialog.getByText('cache hit')).toBeVisible();
});
