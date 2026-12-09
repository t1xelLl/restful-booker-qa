const { test: base, expect, request: http } = require('@playwright/test');
const allure = require('allure-js-commons');
const { randomBytes } = require('node:crypto');

const bookingPath = /\/ui-api\/booking$/;
const searchPath = /\/ui-api\/room\?checkin=/;
const fields = ['firstname', 'lastname', 'email', 'phone'];
const businessFields = ['roomid', 'firstname', 'lastname', 'depositpaid', 'bookingdates'];

function same(record, payload) {
  return businessFields.every(key => key === 'bookingdates'
    ? ['checkin', 'checkout'].every(day => record[key]?.[day] === payload[key]?.[day])
    : record[key] === payload[key]);
}

function period(nights = 2, offset = 7, timezone = process.env.TEST_TIMEZONE || 'UTC') {
  const parts = new Intl.DateTimeFormat('en', { timeZone: timezone, year: 'numeric', month: 'numeric', day: 'numeric' })
    .formatToParts(new Date());
  const part = key => Number(parts.find(entry => entry.type === key).value);
  const today = Date.UTC(part('year'), part('month') - 1, part('day'));
  const day = days => new Date(today + days * 86_400_000).toISOString().slice(0, 10);
  return { checkin: day(offset), checkout: day(offset + nights) };
}

function guest() {
  const marker = Array.from(randomBytes(10), code => String.fromCharCode(97 + code % 26)).join('');
  return { firstname: 'Testa', lastname: 'Guest' + marker,
    email: 'rbp.' + marker + '@example.test', phone: '07000000000' };
}

function creds() {
  const username = process.env.ADMIN_USERNAME;
  const password = process.env.ADMIN_PASSWORD;
  base.skip(!username || !password, 'BLOCKED: ADMIN_USERNAME and ADMIN_PASSWORD required');
  return { username, password };
}

async function json(response, code = 200) {
  expect(response.status(), new URL(response.url()).pathname).toBe(code);
  expect(response.headers()['content-type']).toContain('json');
  return response.json();
}

class Site {
  constructor(api, baseURL) {
    this.api = api;
    this.baseURL = baseURL;
    this.owned = [];
  }

  async preflight() {
    let response;
    try {
      response = await this.api.get('/', { timeout: 12_000 });
    } catch {
      base.skip(true, 'BLOCKED: cannot reach stand');
    }
    base.skip(response.status() >= 500, 'BLOCKED: homepage HTTP ' + response.status());
    expect(response.status()).toBe(200);
  }

  async rooms(dates = {}) {
    return (await json(await this.api.get('/api/room', { params: dates }))).rooms;
  }

  async offered(nights = 2) {
    for (let offset = 7; offset <= 19; offset += 3) {
      const dates = period(nights, offset);
      for (const room of (await this.rooms(dates)).slice(0, 3)) {
        const rows = (await json(await this.api.get('/api/booking/summary', { params: { roomid: room.roomid } }))).bookings;
        if (rows.every(({ bookingDates: row }) => row.checkout < dates.checkin || row.checkin > dates.checkout)) {
          return { room, dates };
        }
      }
    }
    base.skip(true, 'BLOCKED: no free room among rendered cards');
  }

  async admin() {
    if (!this.adminApi) {
      this.adminApi = await http.newContext({ baseURL: this.baseURL });
      const response = await this.adminApi.post('/api/auth/login', { data: creds() });
      expect(response.status()).toBe(200);
      expect((await this.adminApi.storageState()).cookies.some(cookie => cookie.name === 'token')).toBeTruthy();
    }
    return this.adminApi;
  }

  track(payload) {
    this.owned.push(payload);
  }

  async create(room, dates) {
    await this.admin();
    const payload = { ...guest(), roomid: room.roomid, bookingdates: dates, depositpaid: false };
    this.track(payload);
    const result = await json(await this.api.post('/api/booking', { data: payload, maxRedirects: 0 }), 201);
    expect(same(result.booking, payload)).toBeTruthy();
    expect(result.booking.bookingid).toBe(result.bookingid);
    return { payload, id: result.bookingid };
  }

  async cleanup(testInfo) {
    if (!this.adminApi) return;
    try {
      if (!this.owned.length) return;
      const rows = (await json(await this.adminApi.get('/api/booking'))).bookings;
      for (const row of rows) {
        const payload = this.owned.find(target => same(row, target));
        if (!payload) continue;
        const path = '/api/booking/' + row.bookingid;
        const detail = await this.adminApi.get(path);
        if (detail.status() === 200 && same(await detail.json(), payload)) {
          expect((await this.adminApi.delete(path, { maxRedirects: 0 })).status()).toBe(202);
        } else {
          testInfo.annotations.push({ type: 'cleanup', description: 'Own booking ID absent or changed' });
        }
      }
      const candidates = this.owned.filter(payload => /^rbp\.[a-z0-9]+@example\.test$/.test(payload.email || ''));
      if (candidates.length) {
        const messages = (await json(await this.adminApi.get('/api/message'))).messages;
        for (const message of messages) {
          const sameName = candidates.filter(payload => message.name === payload.firstname + ' ' + payload.lastname);
          if (!sameName.length) continue;
          const path = '/api/message/' + message.id;
          const detail = await json(await this.adminApi.get(path));
          if (sameName.some(payload => detail.email === payload.email &&
              Object.values(payload.bookingdates).every(day => detail.description.includes(day)))) {
            expect((await this.adminApi.delete(path, { maxRedirects: 0 })).status()).toBe(202);
          }
        }
      }
    } finally {
      await this.adminApi.dispose();
    }
  }
}

const test = base.extend({
  reportMetadata: [async ({}, use, info) => {
    const [caseId, area] = /UI-(HM|RS|AD)-\d+/.exec(info.title);
    const sections = { HM: 'Availability', RS: 'Reservation', AD: 'Admin' };
    await allure.parentSuite('Playwright');
    await allure.suite(sections[area]);
    await allure.label('caseId', caseId);
    await allure.tag(process.env.TEST_PROFILE || 'public-smoke');
    await use();
    for (const { type, description } of info.annotations) {
      if (type === 'observed' && description) {
        await allure.attachment('Observation', description, 'text/plain');
      }
    }
  }, { auto: true }],
  site: async ({ request, baseURL }, use, testInfo) => {
    const site = new Site(request, baseURL);
    await site.preflight();
    try {
      await use(site);
    } finally {
      await site.cleanup(testInfo);
    }
  },
  maskedEvidence: [async ({ page }, use, info) => {
    await use();
    if (info.status === info.expectedStatus || page.isClosed()) return;
    const screen = info.outputPath('masked.png');
    try {
      await page.screenshot({ path: screen, timeout: 3000, mask: [page.locator('input, .detail, .rbc-event, [role=alert]')] });
      // A masked attachment with this name replaces Playwright's raw page snapshot.
      await info.attach('error-context', { path: screen, contentType: 'image/png' });
    } catch (error) {
      info.annotations.push({ type: 'screenshot', description: error.name });
      await info.attach('error-context', { body: 'Masked screenshot unavailable', contentType: 'text/plain' });
    }
  }, { auto: true }],
});

async function search(page, dates, navigate = true) {
  if (navigate) {
    await page.goto('/');
    await expect(links(page).first()).toBeVisible();
  }
  const datesInputs = page.locator('#booking .dateWrapper input');
  for (const [index, day] of Object.values(dates).entries()) {
    const field = datesInputs.nth(index);
    await field.fill(day.split('-').reverse().join('/'));
    await field.press('Tab');
  }
  const response = page.waitForResponse(searchPath);
  await page.getByRole('button', { name: 'Check Availability' }).click();
  return response;
}

function links(page) {
  return page.locator('#rooms').getByRole('link', { name: 'Book now', exact: true });
}

function roomLink(page, room) {
  return page.locator('#rooms a[href^="/reservation/' + room.roomid + '?"]');
}

function reserve(page) {
  return page.getByRole('button', { name: 'Reserve Now', exact: true });
}

async function openRoom(page, room, dates, viaHome = false) {
  if (viaHome) {
    await search(page, dates);
    await roomLink(page, room).click();
  } else {
    await page.goto('/reservation/' + room.roomid + '?' + new URLSearchParams(dates));
  }
  await expect(page.getByRole('heading', { name: 'Book This Room' })).toBeVisible();
}

async function enter(page, payload) {
  for (const field of fields) {
    await page.getByRole('textbox', { name: field, exact: false }).fill(payload[field]);
  }
}

async function setupForm(page, site, payload = guest()) {
  const { room, dates } = await site.offered();
  await openRoom(page, room, dates);
  await reserve(page).click();
  await enter(page, payload);
  return { room, dates };
}

async function mockBooking(page, status, response, received = [], delay = 0) {
  await page.route(bookingPath, async route => {
    if (route.request().method() !== 'POST') return route.continue();
    received.push(route.request().postDataJSON());
    if (delay) await new Promise(resolve => setTimeout(resolve, delay));
    if (status === 'abort') return route.abort('failed');
    return route.fulfill(response === undefined ? { status, body: '' } : { status, json: response });
  });
}

async function login(page, data = creds()) {
  await page.goto('/admin');
  await page.getByLabel('Username').fill(data.username);
  await page.getByLabel('Password').fill(data.password);
  const response = page.waitForResponse('**/ui-api/auth/login');
  await page.getByRole('button', { name: 'Login' }).click();
  const result = await response;
  if (result.ok()) {
    await expect(page).toHaveURL(/\/admin\/rooms$/);
    await expect(page.getByRole('link', { name: 'Rooms', exact: true })).toBeVisible();
  }
  return result;
}

function adminRow(page, lastname) {
  return page.locator('.detail').filter({ has: page.getByText(lastname, { exact: true }) });
}

module.exports = { test, expect, json, creds, period, guest, fields, bookingPath, searchPath,
  search, links, roomLink, reserve, openRoom, enter, setupForm, mockBooking, login, adminRow };
