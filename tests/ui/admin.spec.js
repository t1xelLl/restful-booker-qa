const { test, expect, creds, login, adminRow, json, period } = require('./fixtures/site');

test('UI-AD-01 anonymous admin route shows login', { tag: '@smoke' }, async ({ page, site }) => {
  await test.step('Verify the admin route shows only the login form to guests', async () => {
    await page.goto('/admin');
    await expect(page.getByRole('button', { name: 'Login' })).toBeVisible();
    await expect(page.getByLabel('Username')).toBeVisible();
    await expect(page.getByLabel('Password')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Rooms', exact: true })).toHaveCount(0);
  });
});

test('UI-AD-02 invalid credentials then a successful login', async ({ page, site, browser, baseURL }) => {
  const data = creds();
  const rejected = await login(page, { ...data, password: data.password + '-invalid' });
  expect(rejected.status()).toBe(401);
  await expect(page.locator('.card').getByRole('alert')).toContainText('Invalid credentials');
  const clean = await browser.newContext({ baseURL, timezoneId: process.env.TEST_TIMEZONE || 'UTC' });
  try {
    const other = await clean.newPage();
    expect((await login(other, data)).ok()).toBeTruthy();
    await expect(other.getByRole('link', { name: 'Rooms', exact: true })).toBeVisible();
  } finally {
    await clean.close();
  }
});

async function prepared(page, site) {
  const { room, dates } = await site.offered();
  const booking = await site.create(room, dates);
  expect((await login(page)).ok()).toBeTruthy();
  await page.goto('/admin/room/' + room.roomid);
  await expect(adminRow(page, booking.payload.lastname)).toBeVisible();
  return booking;
}

function editing(page, payload) {
  return page.locator('.detail.booking-' + payload.roomid).filter({ has: page.locator('input[name=lastname]') });
}

test('UI-AD-03 leaving edit mode preserves booking', async ({ page, site }) => {
  const { payload, id } = await prepared(page, site);
  const writes = [];
  page.on('request', request => {
    if (request.method() === 'PUT' && request.url().includes('/ui-api/booking/')) writes.push(request);
  });
  await adminRow(page, payload.lastname).locator('.bookingEdit').click();
  await editing(page, payload).locator('input[name=lastname]').fill(payload.lastname + 'new');
  await editing(page, payload).locator('.exitBookingEdit').click();
  await expect(adminRow(page, payload.lastname)).toBeVisible();
  expect(writes).toHaveLength(0);
  const admin = await site.admin();
  expect((await json(await admin.get('/api/booking/' + id))).lastname).toBe(payload.lastname);
});

test('UI-AD-04 saved booking edit survives reload', async ({ page, site }) => {
  const { payload } = await prepared(page, site);
  const edited = { ...payload, lastname: payload.lastname + 'new' };
  site.track(edited);
  await adminRow(page, payload.lastname).locator('.bookingEdit').click();
  await editing(page, payload).locator('input[name=lastname]').fill(edited.lastname);
  const put = page.waitForResponse(response => response.request().method() === 'PUT' && response.url().includes('/ui-api/booking/'));
  await editing(page, payload).locator('.confirmBookingEdit').click();
  expect((await put).ok()).toBeTruthy();
  await page.reload();
  await expect(adminRow(page, edited.lastname)).toBeVisible();
  await expect(adminRow(page, payload.lastname)).toHaveCount(0);
});

test('UI-AD-05 deleting own row preserves neighboring row', async ({ page, site }) => {
  const { payload } = await prepared(page, site);
  const otherWindow = period(2, 30);
  const other = await site.create({ roomid: payload.roomid }, otherWindow);
  await page.reload();
  await expect(adminRow(page, other.payload.lastname)).toBeVisible();
  const removal = page.waitForResponse(response => response.request().method() === 'DELETE' && response.url().includes('/ui-api/booking/'));
  await adminRow(page, payload.lastname).locator('.bookingDelete').click();
  expect((await removal).ok()).toBeTruthy();
  await expect(adminRow(page, payload.lastname)).toHaveCount(0);
  await expect(adminRow(page, other.payload.lastname)).toBeVisible();
});

test('UI-AD-06 logout protects the admin route again', async ({ page, site }) => {
  expect((await login(page)).ok()).toBeTruthy();
  await page.goto('/admin/report');
  await page.getByRole('button', { name: 'Logout' }).click();
  await expect(page).toHaveURL(new URL('/', page.url()).href);
  await page.goto('/admin/report');
  await expect(page.getByRole('button', { name: 'Login' })).toBeVisible();
  await expect(page.locator('.rbc-calendar')).toHaveCount(0);
});
