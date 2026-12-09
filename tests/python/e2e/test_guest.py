import allure
import pytest
from playwright.sync_api import expect

from browser_steps import (
    BOOKING_ROUTE, booking_post, confirm_booking, enter_guest, open_room, price, reserve, same_period, search, submit,
)


@pytest.mark.public_write
def test_E2E_01(site, page):
    room, period = site.offered()
    payload = site.payload(room["roomid"], period)
    open_room(page, room, period)
    price(page, room, 2)
    reserve(page).click()
    enter_guest(page, payload)
    actual = submit(page, site, payload)
    confirm_booking(site, page, actual)
    page.get_by_role("link", name="Return home").click()
    expect(page.get_by_role("button", name="Check Availability")).to_be_visible()
    same_period(period, actual["bookingdates"])


def test_E2E_02(site, page):
    room, period = site.offered()
    payload = site.payload(room["roomid"], period)
    open_room(page, room, period)
    reserve(page).click()
    invalid = dict(payload, email="invalid", phone="1234567890")
    enter_guest(page, invalid)
    submit(page, site, invalid, 400)
    expect(page.locator(".booking-card").get_by_role("alert")).to_be_visible()
    expect(page.get_by_role("heading", name="Booking Confirmed")).to_have_count(0)
    site.absent(payload)
    enter_guest(page, payload)
    actual = submit(page, site, payload)
    assert len(site.own(actual)) == 1
    assert len(site.messages(actual, wait=True)) == 1


def test_E2E_03(site, page, new_context):
    room, period = site.offered()
    first, second = site.payload(room["roomid"], period), site.payload(room["roomid"], period)
    other = new_context().new_page()
    for current, payload in ((page, first), (other, second)):
        open_room(current, room, period)
        reserve(current).click()
        enter_guest(current, payload)
    actual = submit(page, site, first)
    assert len(site.own(actual)) == 1
    submit(other, site, second, 409)
    expect(other.get_by_role("heading", name="Booking Confirmed")).to_have_count(0)
    offered = search(page, period)
    site.absent(second)
    assert len(site.own(actual)) == 1
    problems = []
    if room["roomid"] in [row["roomid"] for row in offered]:
        problems.append("occupied room offered again")
    alert = other.locator(".booking-card").get_by_role("alert")
    if not alert.count() or not alert.is_visible():
        problems.append("conflict HTTP 409 has no visible explanation")
    site.note("conflict", "HTTP 409; one record remains; " + (", ".join(problems) or "UI recovered"))
    assert not problems, ", ".join(problems)


def test_E2E_06(site, page):
    (first, second), period = site.offered(2)
    payload = site.payload(second["roomid"], period)
    before = site.summary(first["roomid"])
    open_room(page, first, period)
    reserve(page).click()
    enter_guest(page, payload)
    page.get_by_role("button", name="Cancel").click()
    open_room(page, second, period)
    reserve(page).click()
    enter_guest(page, payload)
    actual = submit(page, site, payload)
    assert site.summary(first["roomid"]) == before
    assert actual["bookingdates"] in site.summary(second["roomid"])
    assert len(site.own(actual)) == 1 and actual["roomid"] == second["roomid"]
    same_period(period, actual["bookingdates"])


@pytest.mark.smoke
def test_E2E_07(site, page):
    """Guest can check the price and cancel before submitting."""
    with allure.step("Find a room with a free period"):
        room, period = site.offered()
    writes = []

    def intercept(route):
        if booking_post(route.request):
            writes.append(route.request)
            route.abort()
        else:
            route.continue_()

    page.route(BOOKING_ROUTE, intercept)
    with allure.step("Open the room and verify the two-night price"):
        open_room(page, room, period)
        price(page, room, 2)
    with allure.step("Cancel the guest form and verify no booking is submitted"):
        reserve(page).click()
        enter_guest(page, site.payload(room["roomid"], period))
        page.get_by_role("button", name="Cancel").click()
        expect(page.get_by_role("heading", name="Price Summary")).to_be_visible()
        expect(page.get_by_role("textbox", name="Firstname")).to_have_count(0)
        assert not writes
