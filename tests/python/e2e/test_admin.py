import re
from datetime import date, timedelta

from playwright.sync_api import expect

from browser_steps import admin_row, assert_report, booking_post, calendar_month, edit, login, search
from support import BOOKING, dates, status, verify


def test_E2E_04(site, page):
    room = site.test_rooms()[0]
    payload = site.payload(room["roomid"])
    booking_id = site.create(payload)
    updated = dict(payload, lastname=payload["lastname"] + "new", depositpaid=True)
    site.track(updated, booking_id)
    login(page)
    path = f'/admin/room/{room["roomid"]}'
    page.goto(path)
    edit(page, payload, updated, deposit=True)
    page.reload()
    expect(admin_row(page, updated["lastname"])).to_be_visible()
    verify(site.detail(booking_id), updated, booking_id)
    with page.expect_response(lambda res: res.request.method == "DELETE" and "/ui-api/booking/" in res.url) as result:
        admin_row(page, updated["lastname"]).locator(".bookingDelete").click()
    assert result.value.ok
    expect(admin_row(page, updated["lastname"])).to_have_count(0)
    status(site.get(f"{BOOKING}/{booking_id}", site.admin), 404)
    site.deleted.add(booking_id)
    assert room["roomid"] in [row["roomid"] for row in search(page, payload["bookingdates"])]


def test_E2E_05(site, page):
    room = site.test_rooms()[0]
    room_id = room["roomid"]
    anchor = date.fromisoformat(site.window()["checkin"])
    checkin = (anchor.replace(day=28) + timedelta(days=4)).replace(day=10)
    period = dates(checkin, checkin + timedelta(days=2))
    payload = site.payload(room_id, period)
    login(page)
    page.goto("/admin/report")
    calendar_month(page, period["checkin"])
    start = date.fromisoformat(period["checkin"]).day
    end = (date.fromisoformat(period["checkout"]) - timedelta(days=1)).day
    cells = page.locator(".rbc-date-cell:not(.rbc-off-range)")
    start_cell = cells.filter(has_text=re.compile(rf"^0?{start}$"))
    end_cell = cells.filter(has_text=re.compile(rf"^0?{end}$"))
    # The last highlighted day is the last night. Checkout is the following day.
    start_cell.scroll_into_view_if_needed()
    first, last = start_cell.bounding_box(), end_cell.bounding_box()
    assert first and last, "Calendar day cells are outside the viewport"
    page.mouse.move(first["x"] + first["width"] / 2, first["y"] + first["height"] + 10)
    page.mouse.down()
    page.mouse.move(last["x"] + last["width"] / 2, last["y"] + last["height"] + 10, steps=10)
    page.mouse.up()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    dialog.locator("#roomid").select_option(str(room_id))
    for name in ("firstname", "lastname"):
        dialog.get_by_role("textbox", name=name).fill(payload[name])
    site.track(payload)
    captured = []

    def remember(request):
        if booking_post(request):
            actual = request.post_data_json
            actual["roomid"] = int(actual["roomid"])
            site.track(actual)
            captured.append(actual)

    page.on("request", remember)
    with page.expect_response(lambda response: booking_post(response.request)) as result:
        dialog.get_by_role("button", name="Book", exact=True).click()
    assert result.value.ok
    assert len(captured) == 1
    own = site.own(captured[0])
    assert len(own) == 1
    assert_report(site, captured[0])
    assert captured[0]["bookingdates"] == period
    expect(dialog).to_be_hidden()
    expect(page.locator(".rbc-event").filter(has_text=payload["lastname"])).to_be_visible()
    page.goto(f"/admin/room/{room_id}")
    expect(admin_row(page, payload["lastname"])).to_be_visible()
