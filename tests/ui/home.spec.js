const { test, expect, search, period, links, roomLink, searchPath, json } = require('./fixtures/site');

test('UI-HM-01 availability and room cards', { tag: '@smoke' }, async ({ page, site }) => {
  await test.step('Open the home page and find the availability form', async () => {
    await page.goto('/');
    await expect(page.locator('#booking').getByRole('heading')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Check Availability' })).toBeVisible();
  });
  await test.step('Verify a room card shows a nightly price and booking link', async () => {
    await expect(links(page).first()).toHaveAttribute('href', /^\/reservation\/\d+/);
    await expect(page.locator('#rooms .room-card').first()).toContainText(/£\d+ per night/);
  });
});

test('UI-HM-02 main CTA leads to date fields', async ({ page, site }) => {
  await page.goto('/');
  await page.locator('a[href="#booking"]').filter({ hasText: /Book Now/i }).first().click();
  await expect(page).toHaveURL(/#booking$/);
  await expect(page.locator('#booking .dateWrapper input').first()).toBeInViewport();
});

test('UI-HM-03 search renders first available rooms', async ({ page, site }) => {
  const { dates } = await site.offered();
  const { rooms } = await json(await search(page, dates));
  const expected = rooms.slice(0, 3).map(room => room.roomid);
  await expect(links(page)).toHaveCount(expected.length);
  for (const roomid of expected) await expect(roomLink(page, { roomid })).toBeVisible();
});

test('UI-HM-04 occupied card is excluded', async ({ page, site }) => {
  const { room, dates } = await site.offered();
  const available = await site.rooms(dates);
  const other = available.slice(0, 3).find(row => row.roomid !== room.roomid);
  test.skip(!other, 'BLOCKED: need a second visible free room');
  await site.create(room, dates);
  const result = await search(page, dates);
  expect(result.ok()).toBeTruthy();
  await expect(roomLink(page, other)).toBeVisible();
  await expect(roomLink(page, room)).toHaveCount(0);
});

test('UI-HM-05 reservation link carries chosen dates', async ({ page, site }) => {
  const { room, dates } = await site.offered();
  await search(page, dates);
  await roomLink(page, room).click();
  const location = new URL(page.url());
  expect(location.pathname).toBe('/reservation/' + room.roomid);
  expect(Object.fromEntries(location.searchParams)).toEqual(dates);
});

test('UI-HM-06 empty results recover on next search', { tag: '@mock' }, async ({ page, site }) => {
  const { room, dates } = await site.offered();
  await page.goto('/');
  await expect(links(page).first()).toBeVisible();
  let searches = 0;
  await page.route(searchPath, route => route.fulfill({ json: { rooms: searches++ ? [room] : [] } }));
  await search(page, dates, false);
  await expect(links(page)).toHaveCount(0);
  await search(page, period(2, 18), false);
  await expect(roomLink(page, room)).toBeVisible();
});

for (const variant of ['same', 'reversed', 'blank']) {
  test('UI-HM-07 invalid window ' + variant, { tag: ['@q', '@mock'] }, async ({ page, site }, info) => {
    await page.goto('/');
    const inputs = page.locator('#booking .dateWrapper input');
    const valid = period();
    const checkin = variant === 'reversed' ? valid.checkout : valid.checkin;
    const checkout = variant === 'blank' ? '' : valid.checkin;
    const observed = [];
    await page.route(searchPath, route => {
      observed.push(new URL(route.request().url()).search);
      return route.fulfill({ status: 400, json: { errors: ['Invalid dates'] } });
    });
    for (const [index, value] of [checkin, checkout].entries()) {
      await inputs.nth(index).fill(value.split('-').reverse().join('/'));
      await inputs.nth(index).press('Tab');
    }
    const button = page.getByRole('button', { name: 'Check Availability' });
    if (await button.isEnabled()) await button.click();
    const invalid = await inputs.evaluateAll(elements => elements.some(element => !element.validity.valid));
    const alert = await page.locator('#booking [role=alert]').isVisible();
    info.annotations.push({ type: 'observed', description: JSON.stringify({
      query: observed, values: await inputs.evaluateAll(elements => elements.map(input => input.value)), invalid, alert,
    }) });
    expect(alert || (!observed.length && (invalid || await button.isDisabled())),
      'Invalid dates should show a validation error or prevent submission').toBeTruthy();
  });
}

for (const timezoneId of ['UTC', 'Europe/Moscow']) {
  test.describe(timezoneId, () => {
    test.use({ timezoneId });
    test('UI-HM-08 calendar dates survive timezone conversion', { tag: '@q' }, async ({ page, site }, info) => {
      const { room } = await site.offered();
      const dates = period(2, 12, timezoneId);
      const response = await search(page, dates);
      const sent = Object.fromEntries(new URL(response.url()).searchParams);
      const href = await roomLink(page, room).getAttribute('href');
      const linked = Object.fromEntries(new URL(href, page.url()).searchParams);
      info.annotations.push({ type: 'observed', description: JSON.stringify({ timezoneId, dates, sent, linked }) });
      expect.soft(sent, 'dates sent to Room').toEqual(dates);
      expect(linked, 'dates in reservation link').toEqual(dates);
    });
  });
}
