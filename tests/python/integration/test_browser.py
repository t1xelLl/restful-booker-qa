import pytest
from playwright.sync_api import expect

from browser_steps import (
    assert_report, calendar_month, confirm_booking, edit, enter_guest, link, login,
    open_room, price, reserve, same_period, search, submit,
)
from support import verify


def test_INT_04(site, page):
    room = site.test_rooms()[0]
    payload = site.payload(room["roomid"])
    site.create(payload)
    assert_report(site, payload)
    period = payload["bookingdates"]
    open_room(page, room, period, via_home=False)
    calendar_month(page, period["checkin"])
    expect(page.locator(".rbc-event").filter(has_text="Unavailable").first).to_be_visible()


@pytest.mark.public_write
def test_INT_05(site, page):
    room, period = site.offered()
    payload = site.payload(room["roomid"], period)
    open_room(page, room, period)
    reserve(page).click()
    enter_guest(page, payload)
    actual = submit(page, site, payload)
    confirm_booking(site, page, actual)
    same_period(period, actual["bookingdates"])


def test_INT_10(site, page):
    room = site.test_rooms()[0]
    payload = site.payload(room["roomid"])
    site.create(payload)
    login(page)
    page.goto("/admin/report")
    calendar_month(page, payload["bookingdates"]["checkin"])
    event = page.locator(".rbc-event").filter(has_text=payload["lastname"]).first
    expect(event).to_contain_text(payload["firstname"])
    expect(event).to_contain_text(room["roomName"])
    assert_report(site, payload)


def test_INT_11(site, page):
    payload = site.payload()
    booking_id = site.create(payload)
    updated = dict(payload, lastname=payload["lastname"] + "new")
    site.track(updated, booking_id)
    login(page)
    page.goto(f'/admin/room/{payload["roomid"]}')
    edit(page, payload, updated)
    verify(site.detail(booking_id), updated, booking_id)


def test_INT_15(site, page):
    room, period = site.offered()
    search(page, period)
    card = page.locator(".room-card").filter(has=page.locator(f'a[href^="/reservation/{room["roomid"]}?"]'))
    expect(card.get_by_role("heading", name=room["type"], exact=True)).to_be_visible()
    expect(card.get_by_text(f'£{room["roomPrice"]}', exact=False)).to_be_visible()
    link(page, room["roomid"]).click()
    expect(page.get_by_role("heading", name=f'{room["type"]} Room')).to_be_visible()
    price(page, room, 2)
