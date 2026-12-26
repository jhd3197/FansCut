import { execFileSync } from 'node:child_process';
import { test, expect } from './fixtures.js';

test.describe.configure({ mode: 'serial' }); // they join the same films

// what a failed try left behind would be in the way of the next one
test.beforeEach(async ({ request }) => {
  const { virtual } = await (await request.get('/api/virtual')).json();
  for (const { id } of virtual) await request.delete(`/api/virtual/${id}`);
});

test('join films, leave out the odd one, pick credits and play it', async ({ page, request, baseURL }) => {
  const { movies } = await (await request.get('/api/library/movies')).json();
  const keys = movies.sort((a, b) => a.year - b.year).map((m) => m.key);
  expect(keys).toHaveLength(3);
  const { id } = await (await request.post('/api/virtual', { data: { title: 'All the Tides', movies: keys } })).json();

  await page.goto(`/virtual/${id}`);
  await expect(page.getByText('It has a 320x240 picture; the others have a 160x120 picture.')).toBeVisible();
  await page.getByRole('button', { name: 'Leave it out' }).click();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 20000 });

  // the picker: a first look, then every 2 s around the frame that was clicked
  await page.getByRole('link', { name: 'Pick where credits start' }).click();
  await expect(page.getByRole('heading', { name: 'Where do the credits start?' })).toBeVisible();
  const frame = page.getByRole('button', { name: '0:45', exact: true });
  await expect.poll(() => frame.locator('img').evaluate((el) => el.naturalWidth)).toBeGreaterThan(0);
  await frame.click();
  await page.getByRole('button', { name: '0:21', exact: true }).click();
  await expect(page.getByLabel('Credits start')).toHaveValue(/^0:2\d\.\d$/);
  await expect(page.getByText(/^The film stops at 0:3\d\./)).toBeVisible();
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByText(/Stops at 0:3\d, 15 s into the credits/)).toBeVisible();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 20000 });

  // what a player gets: about 36 s of the first film, 12 s of intermission, 75 s of the second
  const { file } = await (await request.get(`/api/virtual/${id}`)).json();
  const probe = JSON.parse(execFileSync('ffprobe', ['-v', 'error', '-show_chapters', '-show_entries', 'format=duration',
    '-of', 'json', `${baseURL}/api/virtual/drive/${encodeURI(file)}`], { encoding: 'utf8' }));
  expect(probe.chapters.map((c) => c.tags.title)).toEqual(['Tide Pool', 'Tide Pool Two']);
  expect(Math.abs(Number(probe.format.duration) - 124)).toBeLessThan(3);

  // its cover: another style, then one film's own poster
  const cover = page.getByRole('link', { name: 'Change the cover' }).locator('img');
  await expect.poll(() => cover.evaluate((el) => el.naturalWidth)).toBe(1000);
  const was = await cover.getAttribute('src');
  await page.getByRole('button', { name: 'Fan', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Fan', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(cover).not.toHaveAttribute('src', was);
  await expect(page.getByText('Ready to play')).toBeVisible(); // not prepared again

  // a poster designed here
  await page.getByRole('link', { name: 'Design a poster' }).click();
  await expect(page.getByLabel('Second line')).toHaveValue('FILMS  I – II');
  await page.getByLabel('Design', { exact: true }).selectOption('ribbon');
  await page.getByRole('button', { name: 'Use this poster' }).click();
  await expect(page).toHaveURL(new RegExp(`/virtual/${id}$`));
  await expect(page.getByRole('button', { name: 'Your own' })).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => cover.evaluate((el) => el.naturalWidth)).toBe(1200);

  await page.goto('/my-cuts');
  await page.getByRole('link', { name: 'All the Tides' }).click();
  await page.getByRole('button', { name: 'Delete this virtual movie' }).click();
  await page.getByRole('button', { name: 'Delete it? The films stay' }).click();
  await expect(page).toHaveURL(/\/virtual$/);
  await expect(page.getByRole('link', { name: 'All the Tides' })).toHaveCount(0);
});

test('draws an intermission for the film that comes next', async ({ page, request }) => {
  test.setTimeout(150_000); // 288 pictures are drawn, then the film is put together again
  const { movies } = await (await request.get('/api/library/movies')).json();
  const keys = movies.sort((a, b) => a.year - b.year).slice(0, 2).map((m) => m.key);
  const { id } = await (await request.post('/api/virtual', { data: { title: 'Drawn', movies: keys } })).json();
  await request.put(`/api/virtual/${id}`, { data: { style: 'plain' } });
  await page.goto(`/virtual/${id}/intermission`);
  await expect(page.getByRole('button', { name: /^Plain card/ })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Neon Rain', exact: true }).click();
  // the preview is drawn, not blank; it starts black, so it must play for a moment before the pause
  const preview = page.getByRole('img', { name: 'Preview of the intermission before Tide Pool Two' });
  await expect.poll(() => preview.evaluate((c) => new Set(c.getContext('2d').getImageData(0, 0, c.width, c.height).data).size)).toBeGreaterThan(20);
  await page.getByRole('button', { name: 'Pause' }).click();
  await page.getByRole('button', { name: 'Use Neon Rain' }).click();
  await expect(page).toHaveURL(new RegExp(`/virtual/${id}$`), { timeout: 100_000 });
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 30_000 });
  const v = await (await request.get(`/api/virtual/${id}`)).json();
  expect([v.style, v.undrawn, v.restyle]).toEqual(['neon', [], false]);
  await request.delete(`/api/virtual/${id}`);
});

test('finds a film series in the library and joins the films that fit', async ({ page }) => {
  await page.goto('/virtual');
  await expect(page.getByRole('heading', { name: 'Virtual movies' })).toBeVisible();
  // looks by itself: the films have the ids of Toy Story 1 to 3, and the third a larger picture
  const join = page.getByRole('button', { name: 'Join 2 of them: Toy Story' });
  await expect(join).toBeVisible({ timeout: 20000 });
  await expect(page.getByText('Tide Pool Three: it has a 320x240 picture')).toBeVisible();
  await join.click();
  await expect(page).toHaveURL(/\/virtual\/.+/);
  await expect(page.getByRole('heading', { name: 'Toy Story', level: 1 })).toBeVisible();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 20000 });
  // no Plex here: the page says so, and offers no button that can't work
  await expect(page.getByRole('link', { name: 'Connect it in Settings' })).toBeVisible();
  await expect(page.getByRole('button', { name: /to Plex/ })).toHaveCount(0);
  await page.goto('/virtual');
  await expect(page.getByRole('heading', { name: 'Yours' })).toBeVisible();
  await expect(join).toHaveCount(0); // already done
  await page.getByRole('link', { name: /^Toy Story\s*2 films/ }).click();
  await page.getByRole('button', { name: 'Delete this virtual movie' }).click();
  await page.getByRole('button', { name: 'Delete it? The films stay' }).click();
  await expect(page.getByText('None yet.')).toBeVisible();
});

test('join a show, pick where an episode starts and play it', async ({ page, request, baseURL }) => {
  const { series } = await (await request.get('/api/library/series')).json();
  const show = series.find((s) => s.title === 'Harbor Lights');
  await page.goto(`/series/${encodeURIComponent(show.key)}`);
  await page.getByRole('link', { name: 'Join into one movie' }).click();
  await page.getByLabel(/^Season 2/).uncheck();
  await expect(page.getByRole('button', { name: 'Join 3 episodes' })).toBeVisible();
  await page.getByLabel(/^Season 2/).check();
  await page.getByRole('button', { name: 'Join 4 episodes' }).click();
  await expect(page).toHaveURL(/\/virtual\/\w+$/);
  const id = page.url().split('/').pop();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 20000 });
  await expect(page.getByText('4 episodes played as one movie')).toBeVisible();
  await expect(page.getByText('Plays its opening · and its full credits').first()).toBeVisible();

  // the second episode from its third second, picked by hand
  await page.getByRole('link', { name: 'Starts and ends' }).click();
  await expect(page.getByRole('heading', { name: 'Where each episode starts and ends' })).toBeVisible();
  await page.getByRole('link', { name: /^S01E02.*: From its beginning/ }).click();
  await expect(page.getByRole('heading', { name: 'Where does this episode start?' })).toBeVisible();
  const frame = page.getByRole('button', { name: '0:00', exact: true });
  await expect.poll(() => frame.locator('img').evaluate((el) => el.naturalWidth)).toBeGreaterThan(0);
  await page.getByLabel('It starts at').fill('0:03');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByRole('link', { name: /^S01E02.*: Starts at 0:03/ })).toBeVisible();

  // and the first one until its fourth: now they get a join
  await page.getByRole('link', { name: /^S01E01.*: To its end/ }).click();
  await page.getByLabel('It ends at').fill('0:04');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByRole('link', { name: /^S01E01.*: Ends at 0:04/ })).toBeVisible();
  await page.getByRole('link', { name: show.title }).click();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 20000 });
  await page.getByRole('link', { name: 'Joins', exact: true }).click();
  await expect(page.getByText('1 cut, 2 follow as they are.')).toBeVisible();
  await expect(page.getByText(/^Cuts at 0:04 of the movie$/)).toBeVisible();
  const how = page.getByRole('radiogroup', { name: 'How S01E02 follows' });
  await expect(how.getByRole('radio', { name: 'Best' })).toBeChecked();
  await how.getByRole('radio', { name: 'Blend' }).click();
  await expect(page.getByText(/^Blends at 0:04 of the movie$/)).toBeVisible({ timeout: 20000 });
  await page.getByRole('button', { name: 'S01E02 begins a second earlier' }).click();
  await expect(page.getByRole('link', { name: '0:02.0' })).toBeVisible({ timeout: 20000 });
  const preview = await request.get(`/api/virtual/${id}/joins/1/preview`);
  expect(preview.headers()['content-type']).toBe('video/mp4');
  await page.getByRole('button', { name: /^Play S01E01 into S01E02/ }).click();
  await expect(page.locator('.join-view video, .join-view .pick-none').first()).toBeVisible();

  await page.getByRole('link', { name: show.title }).click();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 20000 });
  const { file } = await (await request.get(`/api/virtual/${id}`)).json();
  const probe = JSON.parse(execFileSync('ffprobe', ['-v', 'error', '-show_chapters', '-show_entries', 'format=duration',
    '-of', 'json', `${baseURL}/api/virtual/drive/${encodeURI(file)}`], { encoding: 'utf8' }));
  expect(probe.chapters.map((c) => c.tags.title)).toEqual(['S01E01', 'S01E02', 'S01E03', 'S02E01']);
  expect(Math.abs(Number(probe.format.duration) - 20)).toBeLessThan(1.5); // 4 + 4 + 6 + 6

  // as a cut file, and the same movie from it again
  const saved = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Save as a cut file' }).click();
  const cut = await (await saved).path();
  await page.goto('/virtual');
  await page.getByTestId('cut-file').setInputFiles(cut);
  await expect(page.getByRole('heading', { level: 1, name: `${show.title} (2)` })).toBeVisible();
  await expect(page.getByText('Ready to play')).toBeVisible({ timeout: 30000 });
  await expect(page.getByText(/^6 s · Stops at 0:04|Stops at 0:04|stops at 0:04/i).first()).toBeVisible();
  for (const name of [`${show.title} (2)`, show.title]) {
    await page.goto('/virtual');
    await page.getByRole('link', { name: new RegExp(`^${name.replace(/[()]/g, '\\$&')}\\s*4 episodes`) }).click();
    await page.getByRole('button', { name: 'Delete this virtual movie' }).click();
    await page.getByRole('button', { name: 'Delete it? The episodes stay' }).click();
    await expect(page).toHaveURL(/\/virtual$/);
  }
  await expect(page).toHaveURL(/\/virtual$/);
});
