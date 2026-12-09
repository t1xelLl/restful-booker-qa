import re
from datetime import date
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from playwright.sync_api import expect

from support import BOOKING, credentials, status

CONTACTS = ("firstname", "lastname", "email", "phone")
BOOKING_ROUTE = re.compile(r"/ui-api/booking$")
SEARCH_ROUTE = re.compile(r"/ui-api/room\?checkin=")


def search(page, period):
    page.goto("/")
    expect(page.locator("#rooms .room-card").first).to_be_visible()
    fields = page.locator("#booking .dateWrapper input")
    for index, name in enumerate(("checkin", "checkout")):
        day = date.fromisoformat(period[name])
        fields.nth(index).fill(day.strftime("%d/%m/%Y"))
        fields.nth(index).press("Tab")
    with page.expect_response(SEARCH_ROUTE) as result:
        page.get_by_role("button", name="Check Availability").click()
    assert result.value.ok
    sent = parse_qs(urlsplit(result.value.url).query, keep_blank_values=True)
    assert sent == {key: [day] for key, day in period.items()}, f"Search date mismatch: {sent}"
    return result.value.json()["rooms"]


def link(page, room_id):
    return page.locator(f'#rooms a[href^="/reservation/{room_id}?"]')


def open_room(page, room, period, via_home=True):
    room_id = room["roomid"]
    if via_home:
        offered = search(page, period)
        assert room_id in [row["roomid"] for row in offered[:3]], "Room has no visible search card"
        link(page, room_id).click()
    else:
        page.goto(f"/reservation/{room_id}?{urlencode(period)}")
    expect(page).to_have_url(re.compile(rf"/reservation/{room_id}(?:\?|$)"))
    expect(page.get_by_role("heading", name=f'{room["type"]} Room')).to_be_visible(timeout=15_000)
    expect(page.get_by_role("heading", name="Book This Room")).to_be_visible(timeout=15_000)


def price(page, room, nights):
    tariff = room["roomPrice"]
    card = page.locator(".booking-card")
    expect(card.get_by_text(f"£{tariff}", exact=True)).to_be_visible()
    expect(card.get_by_text(f"£{tariff} x {nights} nights", exact=True)).to_be_visible()
    expect(card.get_by_text(f"£{tariff * nights + 40}", exact=True)).to_be_visible()


def reserve(page):
    return page.get_by_role("button", name="Reserve Now", exact=True)


def enter_guest(page, payload):
    for name in CONTACTS:
        page.get_by_role("textbox", name=name, exact=False).fill(payload[name])


def booking_post(request):
    return request.method == "POST" and urlsplit(request.url).path == "/ui-api/booking"


def submit(page, site, payload, expected=201):
    site.admin
    site.track(payload)
    captured = []

    def remember(request):
        if booking_post(request):
            actual = request.post_data_json
            site.track(actual)
            captured.append(actual)

    page.on("request", remember)
    try:
        with page.expect_response(lambda response: booking_post(response.request)) as pending:
            reserve(page).click()
        response = pending.value
    finally:
        page.remove_listener("request", remember)
    assert response.status == expected, f"UI booking POST expected {expected}; got {response.status}"
    assert len(captured) == 1
    actual = captured[0]
    if expected == 201:
        result = response.json()
        site.track(actual, result.get("bookingid"))
        expect(page.get_by_role("heading", name="Booking Confirmed")).to_be_visible()
    return actual


def confirm_booking(site, page, submitted):
    assert len(site.own(submitted)) == 1
    assert_report(site, submitted)
    period = submitted["bookingdates"]
    expect(page.get_by_text(f'{period["checkin"]} - {period["checkout"]}', exact=True)).to_be_visible()


def same_period(selected, submitted):
    assert submitted == selected, f"Date drift: selected {selected}; submitted {submitted}"


def assert_report(site, payload):
    period = payload["bookingdates"]
    rows = site.report(payload["roomid"])
    relevant = [row for row in rows if row["start"] == period["checkin"] and row["end"] == period["checkout"]]
    assert any(row.get("title") == "Unavailable" for row in relevant)
    for row in relevant:
        assert not {"email", "phone", "firstname", "lastname"}.intersection(key.lower() for key in row)
        assert payload["lastname"] not in str(row)


def login(page):
    data = credentials()
    page.goto("/admin")
    page.get_by_label("Username").fill(data["username"])
    page.get_by_label("Password").fill(data["password"])
    with page.expect_response("**/ui-api/auth/login") as response:
        page.get_by_role("button", name="Login").click()
    assert response.value.ok, f"Admin UI login HTTP {response.value.status}"
    expect(page).to_have_url(re.compile(r"/admin/rooms$"))
    expect(page.get_by_role("link", name="Rooms", exact=True)).to_be_visible()


def admin_row(page, lastname):
    return page.locator(".detail").filter(has=page.get_by_text(lastname, exact=True))


def edit(page, payload, updated, deposit=False):
    row = admin_row(page, payload["lastname"])
    row.locator(".bookingEdit").click()
    editing = page.locator(f'.detail.booking-{payload["roomid"]}').filter(
        has=page.locator("input[name=lastname]")
    )
    editing.locator("input[name=lastname]").fill(updated["lastname"])
    if deposit:
        editing.locator("select[name=depositpaid]").select_option(str(updated["depositpaid"]).lower())
    with page.expect_response(lambda res: res.request.method == "PUT" and "/ui-api/booking/" in res.url) as response:
        editing.locator(".confirmBookingEdit").click()
    assert response.value.ok, f"Admin edit HTTP {response.value.status}"
    expect(admin_row(page, updated["lastname"])).to_be_visible()


def calendar_month(page, iso_day):
    target = date.fromisoformat(iso_day)
    for _ in range(9):
        label = page.locator(".rbc-toolbar-label")
        expect(label).to_be_visible()
        if label.inner_text() == target.strftime("%B %Y"):
            return
        page.get_by_role("button", name="Next", exact=True).click()
    pytest.fail("Calendar did not reach requested month")
