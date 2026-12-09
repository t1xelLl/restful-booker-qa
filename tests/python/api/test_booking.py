import json
import re
from datetime import date
from itertools import product

import pytest

from support import (
    BOOKING, INVALID_COOKIE, OMIT, ROOM, dates, json_response, shifted, status, verify,
)


def change(payload, field, value):
    updated = payload.copy()
    if value is OMIT:
        updated.pop(field)
    else:
        updated[field] = value
    return updated


def rejected(site, payload, code, field=None):
    response = status(site.post(payload), code)
    if field:
        body = json_response(response, 400)
        assert body["errorCode"] == 400
        assert isinstance(body["fieldErrors"], list) and body["fieldErrors"]
        field_in_errors = any(field.lower() in str(error).lower() for error in body["fieldErrors"])
        field_in_context = re.search(
            rf"on field '(?:[^']+\.)?{re.escape(field)}'", body.get("errorMessage", ""), re.IGNORECASE
        )
        if not (field_in_errors or field_in_context):
            pytest.fail(f"Validation response did not identify {field}", pytrace=False)
    site.absent(payload)
    assert not site.own(payload)


def test_API_BK_01(site):
    site.create()


@pytest.mark.parametrize("window", ["before", "after", "other-room"])
def test_API_BK_02(site, window):
    first = site.payload()
    offset = -4 if window == "before" else 4
    if window == "other-room":
        second = site.payload(site.test_rooms(2)[1]["roomid"], first["bookingdates"])
    else:
        second = site.payload(first["roomid"], shifted(first["bookingdates"], offset, offset))
    assert site.create(first) != site.create(second)


@pytest.mark.parametrize("deposit,nights", list(product([False, True], [1, 3])),
                         ids=["unpaid-one-night", "unpaid-three-nights", "paid-one-night", "paid-three-nights"])
def test_API_BK_03(site, deposit, nights):
    room_id = site.test_rooms()[0]["roomid"]
    payload = dict(site.payload(room_id, site.window([room_id], nights=nights)), depositpaid=deposit)
    booking_id = site.create(payload)
    verify(site.detail(booking_id), payload, booking_id)


@pytest.mark.parametrize("field,length", [
    pytest.param(field, length, id=f"{field}-{length}")
    for field, lengths in {"firstname": [3, 4, 17, 18], "lastname": [3, 4, 29, 30],
                           "phone": [11, 12, 20, 21]}.items()
    for length in lengths
])
def test_API_BK_04(site, field, length):
    payload = change(site.payload(), field, ("7" if field == "phone" else "A") * length)
    site.create(payload)
    if field == "phone":
        messages = site.messages(payload, wait=True)
        assert len(messages) == 1
        if messages[0]["phone"] != payload["phone"]:
            pytest.fail("Notification phone differs", pytrace=False)


@pytest.mark.parametrize("length", [2, 19])
def test_API_BK_05(site, length):
    rejected(site, change(site.payload(), "firstname", "A" * length), 400, "firstname")


@pytest.mark.parametrize("length", [2, 31])
def test_API_BK_06(site, length):
    rejected(site, change(site.payload(), "lastname", "A" * length), 400, "lastname")


@pytest.mark.parametrize("field", ["firstname", "lastname"])
@pytest.mark.parametrize("value", ["", "   ", None, OMIT], ids=["empty", "blank", "null", "omitted"])
def test_API_BK_07(site, field, value):
    payload = change(site.payload(), field, value)
    response = status(site.post(payload), 400)
    body = json_response(response, 400)
    assert body["errorCode"] == 400 and body["fieldErrors"] and "booking" not in body
    site.absent(payload)
    assert not site.own(payload)


@pytest.mark.parametrize("value", [0, -1, OMIT], ids=["zero", "negative", "omitted"])
def test_API_BK_08(site, value):
    rejected(site, change(site.payload(), "roomid", value), 400, "roomid")


@pytest.mark.parametrize("variant", ["no-at", "empty", "plus"])
def test_API_BK_09(site, variant):
    payload = site.payload()
    if variant == "plus":
        site.create(dict(payload, email=payload["email"].replace("@", "+guest@")))
    else:
        rejected(site, dict(payload, email={"no-at": "invalid.example.test", "empty": ""}[variant]), 400, "email")


@pytest.mark.parametrize("length", [10, 22, 0], ids=["10", "22", "empty"])
def test_API_BK_10(site, length):
    rejected(site, change(site.payload(), "phone", "7" * length), 400, "phone")


@pytest.mark.parametrize("field,value", [
    ("roomid", {}), ("depositpaid", {}), ("bookingdates", []), ("json", "{"),
], ids=["room-object", "deposit-object", "dates-array", "malformed-json"])
def test_API_BK_11(site, field, value):
    if field == "json":
        response = site.guest.post(BOOKING, content=value, headers={"Content-Type": "application/json"})
        status(response, 400)
    else:
        rejected(site, change(site.payload(), field, value), 400)


@pytest.mark.parametrize("end", [-2, -3], ids=["same-day", "reversed"])
def test_API_BK_12(site, end):
    payload = site.payload()
    rejected(site, dict(payload, bookingdates=shifted(payload["bookingdates"], end=end)), 409)


@pytest.mark.parametrize("field", ["checkin", "checkout"])
@pytest.mark.parametrize("value", [None, OMIT], ids=["null", "omitted"])
def test_API_BK_13(site, field, value):
    payload = site.payload()
    rejected(site, dict(payload, bookingdates=change(payload["bookingdates"], field, value)), 400, field)


@pytest.mark.parametrize("value", ["31/12/2030", "2030-02-30"], ids=["format", "impossible-day"])
def test_API_BK_14(site, value):
    payload = site.payload()
    rejected(site, dict(payload, bookingdates=dict(payload["bookingdates"], checkin=value)), 400)


@pytest.mark.parametrize("start,end", [
    ("2032-01-31", "2032-02-02"), ("2031-12-31", "2032-01-02"), ("2032-02-28", "2032-03-01"),
], ids=["month", "year", "leap-day"])
def test_API_BK_15(site, start, end):
    payload = site.payload(period=dates(date.fromisoformat(start), date.fromisoformat(end)))
    site.create(payload)
    assert payload["bookingdates"] in site.summary(payload["roomid"])


@pytest.mark.q
@pytest.mark.parametrize("field,value", [
    pytest.param(field, value, id=f"{field}-{label}")
    for field in ("bookingdates", "email", "phone", "depositpaid")
    for value, label in [(None, "null"), (OMIT, "omitted")]
] + [
    pytest.param("roomid", "numeric", id="room-numeric-string"),
    pytest.param("roomid", "missing", id="room-absent"),
    pytest.param("depositpaid", "false", id="deposit-string"),
    pytest.param("bookingdates", {"checkin": "2000-01-01", "checkout": "2000-01-03"}, id="past-dates"),
])
def test_API_BK_16(site, field, value):
    payload = site.payload()
    if value == "numeric":
        value = str(payload["roomid"])
    if value == "missing":
        value = site.missing_room()
    candidate = change(payload, field, value)
    variants = [candidate]
    if field == "roomid" and isinstance(value, str):
        variants.append(dict(candidate, roomid=int(value)))
    if field == "depositpaid":
        variants.extend(dict(candidate, depositpaid=flag) for flag in (False, True))
    for variant in variants:
        site.track(variant)
    response = site.post(candidate)
    owned = [row for row in site.bookings() if row["lastname"] == payload["lastname"]]
    for row in owned:
        site.track(row, row["bookingid"])
    site.note("observed", f"HTTP {response.status_code}; {response.headers.get('content-type')}; own records={len(owned)}")
    assert response.status_code < 500
    if field == "roomid" and isinstance(value, int):
        assert 400 <= response.status_code < 500 and not owned
    else:
        pytest.skip("BLOCKED Q: product rule pending, see observed status")


@pytest.mark.parametrize("firstname", ["Anne-Marie", "O'Neil", "Алёна", "Élodie", " Anne "],
                         ids=["hyphen", "apostrophe", "cyrillic", "diacritic", "outer-spaces"])
def test_API_BK_17(site, firstname):
    payload = dict(site.payload(), firstname=firstname)
    if firstname == firstname.strip():
        booking_id = site.create(payload)
        verify(site.detail(booking_id), payload, booking_id)
        return

    result = json_response(site.post(payload), 201)
    booking_id = result["bookingid"]
    stored = site.detail(booking_id)
    site.note("name_whitespace", "preserved" if stored["firstname"] == firstname else "normalized")
    observed = dict(payload, firstname=stored["firstname"])
    verify(stored, observed, booking_id)
    site.track(observed, booking_id)


@pytest.mark.parametrize("start,end", [(0, 0), (-2, -2), (2, 2), (1, -1), (-1, 1)],
                         ids=["exact", "left", "right", "inside", "covering"])
def test_API_BK_18(site, start, end):
    room_id = site.test_rooms()[0]["roomid"]
    first = site.payload(room_id, site.window([room_id], nights=4))
    booking_id = site.create(first)
    second = first if start == end == 0 else site.payload(room_id, shifted(first["bookingdates"], start, end))
    status(site.post(second), 409)
    assert [row["bookingid"] for row in site.bookings(room_id)] == [booking_id]
    verify(site.detail(booking_id), first, booking_id)


@pytest.mark.q
@pytest.mark.parametrize("offset", [-2, 2], ids=["ends-at-start", "starts-at-end"])
def test_API_BK_19(site, offset):
    first = site.payload()
    site.create(first)
    second = site.payload(first["roomid"], shifted(first["bookingdates"], offset, offset))
    response = site.post(second)
    site.note("adjacent", f'{first["bookingdates"]} / {second["bookingdates"]}: HTTP {response.status_code}')
    status(response, 201)


@pytest.mark.parametrize("body,media,code", [("", "application/json", 400), (None, "text/plain", 415)],
                         ids=["empty-json", "unsupported-media"])
def test_API_BK_31(site, body, media, code):
    if body is None:
        payload = site.payload()
        site.track(payload)
        body = json.dumps(payload)
    status(site.guest.post(BOOKING, content=body, headers={"Content-Type": media}), code)


def test_API_BK_21(site):
    payload = site.payload()
    booking_id = site.create(payload)
    verify(site.detail(booking_id), payload, booking_id)


def test_API_BK_22(site):
    first, second = [site.payload(room["roomid"]) for room in site.test_rooms(2)]
    first_id, second_id = site.create(first), site.create(second)
    assert {first_id, second_id} <= {row["bookingid"] for row in site.bookings()}
    rows = site.bookings(first["roomid"])
    assert {row["bookingid"] for row in rows} == {first_id}
    assert all(row["roomid"] == first["roomid"] for row in rows)


def test_API_BK_23(site):
    payload = site.payload()
    booking_id = site.create(payload)
    site.remove(booking_id, payload)
    status(site.get(f"{BOOKING}/{booking_id}", site.admin), 404)
    assert site.bookings(site.missing_room()) == []


@pytest.mark.parametrize("booking_id", [0, "abc"])
def test_API_BK_24(site, booking_id):
    status(site.get(f"{BOOKING}/{booking_id}", site.admin), 404)


def test_API_BK_25(site):
    payload = site.payload()
    booking_id = site.create(payload)
    candidate = dict(payload, bookingid=booking_id, lastname=payload["lastname"] + "new")
    site.track(candidate)
    status(site.guest.put(f"{BOOKING}/{booking_id}", json=candidate), 403)
    verify(site.detail(booking_id), payload, booking_id)


def test_API_BK_26(site):
    payload = site.payload()
    booking_id = site.create(payload)
    edited = dict(payload, lastname=payload["lastname"] + "new", depositpaid=True)
    result = json_response(site.update(booking_id, edited))
    assert result["bookingid"] == booking_id
    verify(result["booking"], edited, booking_id)
    verify(site.detail(booking_id), edited, booking_id)


@pytest.mark.parametrize("variant,code", [("occupied", 409), ("reversed", 409), ("short-name", 400)])
def test_API_BK_27(site, variant, code):
    first = site.payload()
    second = site.payload(first["roomid"], shifted(first["bookingdates"], 5, 5))
    first_id, second_id = site.create(first), site.create(second)
    if variant == "short-name":
        update = dict(first, lastname="Ab")
    else:
        period = second["bookingdates"] if variant == "occupied" else shifted(first["bookingdates"], end=-4)
        update = dict(first, bookingdates=period)
    status(site.update(first_id, update), code)
    verify(site.detail(first_id), first, first_id)
    verify(site.detail(second_id), second, second_id)


def test_API_BK_28(site):
    payload = site.payload()
    booking_id = site.create(payload)
    site.remove(booking_id, payload)
    status(site.update(booking_id, payload), 404)
    site.absent(payload)


@pytest.mark.parametrize("token", [None, INVALID_COOKIE], ids=["anonymous", "invalid-cookie"])
def test_API_BK_29(site, token):
    payload = site.payload()
    booking_id = site.create(payload)
    status(site.client(token).delete(f"{BOOKING}/{booking_id}"), 403)
    verify(site.detail(booking_id), payload, booking_id)


def test_API_BK_30(site):
    payload = site.payload()
    booking_id = site.create(payload)
    site.remove(booking_id, payload)
    status(site.get(f"{BOOKING}/{booking_id}", site.admin), 404)
    status(site.admin.delete(f"{BOOKING}/{booking_id}"), 404)


@pytest.mark.q
@pytest.mark.parametrize("variant", ["move-dates", "repeat", "omit-id", "change-room"])
def test_API_BK_32(site, variant):
    first, other = site.test_rooms(2)
    payload = site.payload(first["roomid"])
    booking_id = site.create(payload)
    candidate = dict(payload, bookingid=booking_id)
    if variant == "move-dates":
        candidate["bookingdates"] = shifted(payload["bookingdates"], 5, 5)
    if variant == "omit-id":
        candidate.pop("bookingid")
    if variant == "change-room":
        candidate["roomid"] = other["roomid"]
    site.track(candidate)
    response = site.admin.put(f"{BOOKING}/{booking_id}", json=candidate)
    if variant == "repeat":
        status(response, 200)
        response = site.admin.put(f"{BOOKING}/{booking_id}", json=candidate)
    own = [row for row in site.bookings() if row["lastname"] == payload["lastname"]]
    site.note("update_observation", f"HTTP {response.status_code}; own records={len(own)}; "
              f"room changed={bool(own and own[0]['roomid'] != payload['roomid'])}")
    assert response.status_code < 500 and len(own) == 1
    if variant in {"move-dates", "repeat"}:
        status(response, 200)
        verify(own[0], candidate, booking_id)
    else:
        pytest.skip("BLOCKED Q: product rule pending, see update observation")


def test_API_AV_04(site):
    first, second = site.test_rooms(2)
    payload = site.payload(first["roomid"])
    site.create(payload)
    assert payload["bookingdates"] in site.summary(first["roomid"])
    assert payload["bookingdates"] not in site.summary(second["roomid"])


def test_API_AV_05(site):
    first = site.payload()
    second = site.payload(first["roomid"], shifted(first["bookingdates"], 5, 5))
    site.create(first)
    site.create(second)
    rows = site.unavailable(shifted(first["bookingdates"], -1, 6))
    assert [row["roomid"] for row in rows].count(first["roomid"]) == 1


@pytest.mark.q
@pytest.mark.parametrize("start,end", [(-2, -2), (2, 2), (1, -1)], ids=["left", "right", "inside"])
def test_API_AV_07(site, start, end):
    room_id = site.test_rooms()[0]["roomid"]
    payload = site.payload(room_id, site.window([room_id], nights=4))
    site.create(payload)
    period = shifted(payload["bookingdates"], start, end)
    unavailable = room_id in [row["roomid"] for row in site.unavailable(period)]
    response = site.post(site.payload(room_id, period))
    site.note("overlap", f"{period}: unavailable={unavailable}; POST HTTP {response.status_code}")
    status(response, 409)
    assert unavailable


@pytest.mark.q
@pytest.mark.parametrize("variant", ["empty", "format", "same", "reversed"])
def test_API_AV_08(site, variant):
    period = site.window()
    if variant in {"empty", "format"}:
        period["checkin"] = "" if variant == "empty" else "31/12/2030"
    if variant == "same":
        period["checkout"] = period["checkin"]
    if variant == "reversed":
        period = shifted(period, end=-4)
    response = site.get(f"{BOOKING}/unavailable", params=period)
    site.note("invalid_window", f"HTTP {response.status_code}; {response.headers.get('content-type')}")
    assert 400 <= response.status_code < 500


def test_API_AV_09(site):
    payload = site.payload()
    booking_id = site.create(payload)
    period, room_id = payload["bookingdates"], payload["roomid"]
    assert room_id in [row["roomid"] for row in site.unavailable(period)]
    site.remove(booking_id, payload)
    assert room_id not in [row["roomid"] for row in site.unavailable(period)]
