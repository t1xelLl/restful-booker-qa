const {
  test, expect, bookingPath, guest, fields, openRoom, setupForm, reserve, enter, mockBooking,
} = require('./fixtures/site');

function confirmed(page) {
  return page.getByRole('heading', { name: 'Booking Confirmed' });
}

async function submit(page, expected) {
  const pending = page.waitForResponse(response => bookingPath.test(response.url()) && response.request().method() === 'POST');
  await reserve(page).click();
  expect((await pending).status()).toBe(expected);
}

test('UI-RS-01 selected room and price match Room API', async ({ page, site }) => {
  const { room, dates } = await site.offered();
  await openRoom(page, room, dates, true);
  await expect(page.getByRole('heading', { name: room.type + ' Room' })).toBeVisible();
  await expect(page.locator('.booking-card').getByText('£' + room.roomPrice, { exact: true })).toBeVisible();
  await expect(page).toHaveURL(new RegExp('/reservation/' + room.roomid + '\\?'));
  expect(Object.fromEntries(new URL(page.url()).searchParams)).toEqual(dates);
  await expect(page.getByText('Selected', { exact: true }).first()).toBeVisible();
});

async function selectCalendar(page, checkin, checkout) {
  const day = value => Number(value.slice(-2));
  const month = new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(checkin + 'T00:00:00Z'));
  const label = page.locator('.rbc-toolbar-label');
  await expect(label).toBeVisible();
  for (let count = 0; count < 8 && await label.innerText() !== month; count++) {
    await page.getByRole('button', { name: 'Next', exact: true }).click();
  }
  await expect(label).toHaveText(month);
  const cells = page.locator('.rbc-date-cell:not(.rbc-off-range)');
  const cell = value => cells.filter({ hasText: new RegExp('^0?' + day(value) + '$') });
  await cell(checkin).scrollIntoViewIfNeeded();
  const first = await cell(checkin).boundingBox();
  const lastNight = new Date(checkout + 'T00:00:00Z');
  lastNight.setUTCDate(lastNight.getUTCDate() - 1);
  const last = await cell(lastNight.toISOString().slice(0, 10)).boundingBox();
  expect(first && last).toBeTruthy();
  await page.mouse.move(first.x + first.width / 2, first.y + first.height + 10);
  await page.mouse.down();
  await page.mouse.move(last.x + last.width / 2, last.y + last.height + 10, { steps: 10 });
  await page.mouse.up();
}

test('UI-RS-02 new calendar selection sets submitted range', { tag: ['@q', '@mock'] }, async ({ page, site }, info) => {
  const { room, dates } = await site.offered();
  await page.route('**/ui-api/report/room/*', route => route.fulfill({ json: [] }));
  await openRoom(page, room, dates);
  const nextMonth = new Date(dates.checkin + 'T00:00:00Z');
  nextMonth.setUTCDate(1);
  nextMonth.setUTCMonth(nextMonth.getUTCMonth() + 1);
  const month = nextMonth.toISOString().slice(0, 7);
  const chosen = { checkin: month + '-10', checkout: month + '-12' };
  await selectCalendar(page, chosen.checkin, chosen.checkout);
  await expect(page.getByText('Selected', { exact: true }).first()).toBeVisible();
  const received = [];
  await mockBooking(page, 201, {}, received);
  await reserve(page).click();
  await enter(page, guest());
  await submit(page, 201);
  info.annotations.push({ type: 'observed', description: JSON.stringify({ chosen, submitted: received[0].bookingdates }) });
  expect(received[0].bookingdates).toEqual(chosen);
});

for (const nights of [1, 2, 3]) {
  test('UI-RS-03 price summary ' + nights + ' nights', async ({ page, site }) => {
    const { room, dates } = await site.offered(nights);
    await openRoom(page, room, dates);
    const panel = page.locator('.booking-card');
    const exact = text => panel.getByText(text, { exact: true });
    await expect(exact('£' + room.roomPrice + ' x ' + nights + ' nights')).toBeVisible();
    for (const [label, amount] of [['Cleaning fee', 25], ['Service fee', 15], ['Total', nights * room.roomPrice + 40]]) {
      await expect(exact(label).locator('..')).toContainText('£' + amount);
    }
    await expect(exact('£' + room.roomPrice + ' x ' + nights + ' nights').locator('..')).toContainText('£' + nights * room.roomPrice);
  });
}

test('UI-RS-04 dates reach booking request without drift', { tag: ['@q', '@mock'] }, async ({ page, site }, info) => {
  const { room, dates } = await site.offered();
  const received = [];
  await mockBooking(page, 201, {}, received);
  await openRoom(page, room, dates, true);
  await reserve(page).click();
  await enter(page, guest());
  await submit(page, 201);
  info.annotations.push({ type: 'observed', description: JSON.stringify({ selected: dates, submitted: received[0].bookingdates }) });
  expect(received[0].bookingdates).toEqual(dates);
});

test('UI-RS-05 cancel returns to dates and clears form errors', async ({ page, site }) => {
  const received = [];
  await mockBooking(page, 500, {}, received);
  await setupForm(page, site);
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.locator('.rbc-calendar')).toBeVisible();
  await expect(confirmed(page)).toHaveCount(0);
  expect(received.length).toBe(0);
  await reserve(page).click();
  await expect(page.getByRole('textbox', { name: 'Firstname' })).toHaveValue('');
  await expect(page.locator('.booking-card').getByRole('alert')).toHaveCount(0);
});

test('UI-RS-06 empty form stays available with a validation error', { tag: '@mock' }, async ({ page, site }) => {
  const { room, dates } = await site.offered();
  const received = [];
  await mockBooking(page, 400, { errors: ['Firstname is required'] }, received);
  await openRoom(page, room, dates);
  await reserve(page).click();
  await submit(page, 400);
  await expect(confirmed(page)).toHaveCount(0);
  await expect(page.locator('.booking-card').getByRole('alert')).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Firstname' })).toBeEditable();
  expect(received.map(row => fields.every(key => row[key] === ''))).toEqual([true]);
});

for (const [field, value] of [['firstname', 'Ab'], ['email', 'invalid'], ['phone', '1234567890']]) {
  test('UI-RS-07 invalid ' + field + ' keeps the other input', { tag: '@mock' }, async ({ page, site }) => {
    const payload = { ...guest(), [field]: value };
    const received = [];
    await mockBooking(page, 400, { errors: ['Invalid ' + field] }, received);
    await setupForm(page, site, payload);
    await submit(page, 400);
    await expect(page.locator('.booking-card').getByRole('alert')).toContainText(field);
    await expect(confirmed(page)).toHaveCount(0);
    expect(received.length).toBe(1);
    for (const key of fields.filter(key => key !== field)) {
      await expect.poll(async () => await page.getByRole('textbox', { name: key }).inputValue() === payload[key],
      { message: key + ' retained' }).toBeTruthy();
    }
  });
}

for (const [name, lengths] of [['minimum', [3, 3, 11]], ['maximum', [18, 30, 21]]]) {
  test('UI-RS-08 valid ' + name + ' input is submitted intact', { tag: '@mock' }, async ({ page, site }) => {
    const payload = { ...guest(), firstname: 'A'.repeat(lengths[0]), lastname: 'B'.repeat(lengths[1]),
      phone: '7'.repeat(lengths[2]) };
    const received = [];
    await mockBooking(page, 201, {}, received);
    await setupForm(page, site, payload);
    await submit(page, 201);
    await expect(confirmed(page)).toBeVisible();
    expect(fields.map(key => received[0][key] === payload[key])).toEqual([true, true, true, true]);
  });
}

for (const [variant, body] of [['structured', { errors: ['Room is unavailable'] }], ['empty', undefined]]) {
  test('UI-RS-09 conflict ' + variant + ' leaves a visible recovery path', { tag: ['@q', '@mock'] }, async ({ page, site }, info) => {
    const errors = [];
    page.on('pageerror', error => errors.push(error.name));
    await mockBooking(page, 409, body);
    await setupForm(page, site);
    await submit(page, 409);
    await expect(confirmed(page)).toHaveCount(0);
    info.annotations.push({ type: 'observed', description: 'HTTP 409 ' + variant + '; page errors: ' + errors.join(', ') });
    await expect(page.locator('.booking-card').getByRole('alert')).toContainText(/unavailable|conflict|booked/i);
    await page.getByRole('button', { name: 'Cancel' }).click();
    await expect(page.locator('.rbc-calendar')).toBeVisible();
  });
}

for (const failure of ['abort', 503]) {
  test('UI-RS-10 failed request ' + failure + ' leaves recoverable form', { tag: ['@q', '@mock'] }, async ({ page, site }, info) => {
    const payload = guest();
    const count = [];
    await mockBooking(page, failure, failure === 503 ? { error: 'Service unavailable' } : undefined, count);
    await setupForm(page, site, payload);
    if (failure === 'abort') {
      const aborted = page.waitForEvent('requestfailed', request => bookingPath.test(request.url()));
      await reserve(page).click();
      await aborted;
    } else {
      await submit(page, failure);
    }
    info.annotations.push({ type: 'observed', description: 'Requests sent: ' + count.length + '; failure: ' + failure });
    await expect(confirmed(page)).toHaveCount(0);
    await expect(page.locator('.booking-card').getByRole('alert')).toBeVisible();
    await expect.poll(async () => await page.getByRole('textbox', { name: 'Email' }).inputValue() === payload.email,
      { message: 'Email retained' }).toBeTruthy();
    await expect(reserve(page)).toBeEnabled();
  });
}

test('UI-RS-11 successful response displays confirmation and home link', { tag: '@mock' }, async ({ page, site }) => {
  const received = [];
  await mockBooking(page, 201, {}, received);
  await setupForm(page, site);
  await submit(page, 201);
  const dates = received[0].bookingdates;
  await expect(confirmed(page)).toBeVisible();
  await expect(page.getByText(dates.checkin + ' - ' + dates.checkout, { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Return home' })).toHaveAttribute('href', '/');
});

test('UI-RS-12 double click submits at most one booking', { tag: '@q' }, async ({ page, site }, info) => {
  const payload = guest();
  const { room } = await setupForm(page, site, payload);
  const admin = await site.admin();
  const submitted = [];
  const statuses = [];
  await page.route(bookingPath, async route => {
    const data = route.request().postDataJSON();
    site.track(data);
    submitted.push(data);
    await new Promise(resolve => setTimeout(resolve, 450));
    const response = await route.fetch({ maxRedirects: 0 });
    statuses.push(response.status());
    await route.fulfill({ response });
  });
  await reserve(page).dblclick();
  await expect.poll(() => submitted.length).toBeGreaterThan(0);
  await expect.poll(() => statuses.length).toBe(submitted.length);
  const rows = (await (await admin.get('/api/booking', { params: { roomid: room.roomid } })).json()).bookings;
  const count = rows.filter(row => row.lastname === payload.lastname).length;
  info.annotations.push({ type: 'observed', description: JSON.stringify({ requests: submitted.length, statuses, bookings: count }) });
  expect(count).toBe(1);

});

test('UI-RS-13 mobile reservation form fits viewport', async ({ page, site }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { room, dates } = await site.offered();
  await openRoom(page, room, dates, true);
  await reserve(page).click();
  for (const field of fields) await expect(page.getByRole('textbox', { name: field })).toBeVisible();
  await expect(reserve(page)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test('UI-RS-14 date and form controls work by keyboard and announce errors', { tag: '@mock' }, async ({ page, site }) => {
  await page.goto('/');
  const checkin = page.locator('#booking .dateWrapper input').first();
  const checkout = page.locator('#booking .dateWrapper input').last();
  await checkin.focus();
  await page.keyboard.press('Tab');
  await expect(checkout).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('button', { name: 'Check Availability' })).toBeFocused();
  const dateLabel = await checkin.evaluate(input => Boolean(input.labels?.length || input.getAttribute('aria-label')));
  const checkoutLabel = await checkout.evaluate(input => Boolean(input.labels?.length || input.getAttribute('aria-label')));
  const { room, dates } = await site.offered();
  await openRoom(page, room, dates);
  await mockBooking(page, 400, { errors: ['Firstname is required'] });
  await reserve(page).focus();
  await page.keyboard.press('Enter');
  const first = page.getByRole('textbox', { name: 'Firstname' });
  await first.focus();
  expect(await first.evaluate(element => element.matches(':focus-visible'))).toBeTruthy();
  for (const field of fields.slice(1)) {
    await page.keyboard.press('Tab');
    await expect(page.getByRole('textbox', { name: field })).toBeFocused();
  }
  await page.keyboard.press('Tab');
  await expect(reserve(page)).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('.booking-card').getByRole('alert')).toContainText('Firstname');
  expect(dateLabel && checkoutLabel, 'Check In and Check Out need linked labels').toBeTruthy();
});
