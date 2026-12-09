from datetime import date

import pytest

from support import AUTH, BOOKING, INVALID_COOKIE, ROOM, credentials, json_response, status


def test_API_AU_01(site):
    result = json_response(site.get(BOOKING, site.login(), params={"roomid": site.room_ids()[0]}))
    assert isinstance(result["bookings"], list)


def test_API_AU_02(site):
    data = credentials()
    data["password"] += "-invalid"
    client = site.client()
    status(client.post(f"{AUTH}/login", json=data), 403)
    assert not client.cookies.get("token")
    status(site.get(BOOKING, client), 403)


def test_API_AU_03(site):
    client = site.login()
    token = client.cookies.get("token")
    for operation in ("validate", "logout"):
        status(client.post(f"{AUTH}/{operation}", json={"token": token}), 200)
    status(site.get(BOOKING, site.client(token)), 403)


@pytest.mark.parametrize("token", [None, INVALID_COOKIE], ids=["absent", "invalid"])
def test_API_AU_04(site, token):
    response = status(site.get(BOOKING, site.client(token)), 403)
    assert "bookings" not in response.text


@pytest.mark.smoke
def test_API_RM_01(site):
    """Room catalogue has the expected schema."""
    rooms = site.rooms()
    assert isinstance(rooms, list) and rooms
    for room in rooms:
        assert type(room["roomid"]) is int and room["roomid"] > 0
        assert type(room["roomPrice"]) in (int, float)
        assert isinstance(room["features"], list)


@pytest.mark.smoke
def test_API_RM_02(site):
    """Room details match the catalogue."""
    room = site.rooms()[0]
    actual = json_response(site.get(f'{ROOM}/{room["roomid"]}'))
    for key in ("roomid", "type", "roomName", "roomPrice"):
        assert actual[key] == room[key]


@pytest.mark.q
@pytest.mark.public_q
def test_API_RM_03(site):
    response = site.get(f"{ROOM}/{site.missing_room()}")
    site.note("room_missing", f"{response.status_code} {response.headers.get('content-type', '')}")
    status(response, 404)


def test_API_RM_04(site):
    ids = site.room_ids(site.window())
    assert all(type(room_id) is int and room_id > 0 for room_id in ids)


@pytest.mark.parametrize("field", ["checkin", "checkout"])
def test_API_RM_05(site, field):
    assert set(site.room_ids({field: site.window()[field]})) == set(site.room_ids())


@pytest.mark.parametrize("detail,token", [
    pytest.param(False, None, marks=pytest.mark.smoke, id="list-anonymous"),
    pytest.param(True, None, id="detail-anonymous"),
    pytest.param(False, INVALID_COOKIE, id="list-invalid"),
    pytest.param(True, INVALID_COOKIE, id="detail-invalid"),
])
def test_API_BK_20(site, detail, token):
    """Unauthenticated booking reads are denied."""
    path = f"{BOOKING}/1" if detail else BOOKING
    response = status(site.get(path, site.client(token)), 403)
    assert all(field not in response.text for field in ("firstname", "lastname", "bookingdates", "bookings"))


@pytest.mark.smoke
def test_API_AV_01(site):
    """Public booking summary exposes dates only."""
    rows = json_response(site.get(f"{BOOKING}/summary", params={"roomid": site.room_ids()[0]}))["bookings"]
    assert isinstance(rows, list)
    for row in rows:
        for field in ("checkin", "checkout"):
            value = row["bookingDates"][field]
            assert date.fromisoformat(value).isoformat() == value
        assert {"firstname", "lastname", "phone", "email"}.isdisjoint(key.lower() for key in row)


@pytest.mark.parametrize("empty_room", [True, False], ids=["empty", "omitted"])
def test_API_AV_02(site, empty_room):
    params = {"roomid": site.missing_room()} if empty_room else {}
    response = site.get(f"{BOOKING}/summary", params=params)
    if empty_room:
        assert json_response(response)["bookings"] == []
    else:
        status(response, 400)


@pytest.mark.smoke
def test_API_AV_03(site):
    """Availability response contains unique room IDs."""
    rows = site.unavailable(site.window())
    assert isinstance(rows, list)
    ids = [row["roomid"] for row in rows]
    assert all(type(room_id) is int and room_id > 0 for room_id in ids)
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("missing", ["checkin", "checkout", "both"])
def test_API_AV_06(site, missing):
    params = {key: value for key, value in site.window().items() if missing not in {key, "both"}}
    status(site.get(f"{BOOKING}/unavailable", params=params), 400)
