import os
import re
import secrets
import string
from contextlib import ExitStack
from datetime import date, datetime, timedelta
from time import monotonic, sleep
from zoneinfo import ZoneInfo

import allure
import httpx
import pytest

BOOKING = "/api/booking"
ROOM = "/api/room"
MESSAGE = "/api/message"
AUTH = "/api/auth"
INVALID_COOKIE = "rbp-invalid-fixed-token"
OMIT = object()
FIELDS = ("roomid", "firstname", "lastname", "depositpaid", "bookingdates")


def status(response, expected):
    request = response.request
    endpoint = f"{request.method} {request.url.path}"
    with allure.step(f"{endpoint} → HTTP {expected}"):
        assert response.status_code == expected, (
            f"{endpoint}: expected HTTP {expected}, got {response.status_code}"
        )
    return response


def json_response(response, expected=200):
    status(response, expected)
    assert "json" in response.headers.get("content-type", "")
    return response.json()


def dates(start, end):
    return {"checkin": start.isoformat(), "checkout": end.isoformat()}


def shifted(period, start=0, end=0):
    return dates(date.fromisoformat(period["checkin"]) + timedelta(days=start),
                 date.fromisoformat(period["checkout"]) + timedelta(days=end))


def matches(record, payload):
    return all(record.get(key) == payload.get(key) for key in FIELDS)


def verify(record, payload, booking_id):
    assert type(record.get("bookingid")) is int and record["bookingid"] == booking_id
    assert type(record.get("roomid")) is int and type(record.get("depositpaid")) is bool
    assert matches(record, payload), "Stored business fields differ from submitted fields"


def credentials():
    username, password = os.getenv("ADMIN_USERNAME"), os.getenv("ADMIN_PASSWORD")
    if not username or not password:
        pytest.skip("BLOCKED: ADMIN_USERNAME and ADMIN_PASSWORD are required")
    return {"username": username, "password": password}


class Site:
    def __init__(self, profile, url, observations):
        self.profile = profile
        self.url = url
        self.observations = observations
        self.stack = ExitStack()
        self.guest = self.client()
        self._admin = None
        self.targets = []
        self.known = {}
        self.deleted = set()
        self.rooms_created = []
        self._rooms = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        with self.stack:
            self.cleanup()

    def client(self, token=None):
        client = self.stack.enter_context(httpx.Client(base_url=self.url, timeout=12))
        if token:
            client.cookies.set("token", token)
        return client

    def login(self):
        client = self.client()
        status(client.post(f"{AUTH}/login", json=credentials()), 200)
        assert client.cookies.get("token"), "Login did not issue a session cookie"
        return client

    @property
    def admin(self):
        if self._admin is None:
            self._admin = self.login()
        return self._admin

    def note(self, key, value):
        self.observations.append((key, str(value)))
        allure.attach(str(value), name=key, attachment_type=allure.attachment_type.TEXT)

    def get(self, path, client=None, **kwargs):
        response = (client or self.guest).get(path, **kwargs)
        if response.status_code == 308:
            location = response.headers.get("location", "")
            target = response.request.url.join(location)
            assert target.copy_with(path="/", query=None) == response.request.url.copy_with(path="/", query=None)
            response = (client or self.guest).get(target)
        return response

    def rooms(self, params=None):
        return json_response(self.get(ROOM, params=params))["rooms"]

    def room_ids(self, params=None):
        return [room["roomid"] for room in self.rooms(params)]

    def test_rooms(self, count=1):
        if self.profile != "isolated-regression":
            rooms = self.rooms()
            assert len(rooms) >= count
            return rooms[:count]
        while len(self._rooms) < count:
            name = str(secrets.randbelow(90000000) + 10000000)
            payload = dict(roomName=name, type="Single", accessible=True,
                           image="/images/room1.jpg", roomPrice=123,
                           description="Dedicated automated booking test room", features=["WiFi"])
            self.rooms_created.append((None, name))
            room = json_response(self.admin.post(ROOM, json=payload), 201)
            room_id = room["roomid"]
            self.rooms_created[-1] = room_id, name
            self._rooms.append(room)
        return self._rooms[:count]

    def summary(self, room_id):
        data = json_response(self.get(f"{BOOKING}/summary", params={"roomid": room_id}))
        return [entry["bookingDates"] for entry in data["bookings"]]

    def unavailable(self, period):
        return json_response(self.get(f"{BOOKING}/unavailable", params=period))

    def report(self, room_id):
        return json_response(self.get(f"/api/report/room/{room_id}"))["report"]

    def window(self, room_ids=(), nights=2, offset=7):
        today = datetime.now(ZoneInfo(os.getenv("TEST_TIMEZONE", "UTC"))).date()
        summaries = [self.summary(room_id) for room_id in room_ids]
        for days in range(offset, offset + 35, 3):
            start = today + timedelta(days=days)
            period = dates(start, start + timedelta(days=nights))
            if all(not any(row["checkin"] <= period["checkout"] and
                           row["checkout"] >= period["checkin"] for row in rows)
                   for rows in summaries):
                return period
        pytest.skip("BLOCKED: no free test window in sampled dates")

    def offered(self, count=1):
        for offset in range(7, 22, 3):
            period = self.window(offset=offset)
            available = [
                room for room in self.rooms(period)[:3]
                if all(row["checkin"] > period["checkout"] or row["checkout"] < period["checkin"]
                       for row in self.summary(room["roomid"]))
            ]
            if len(available) >= count:
                return (available[0] if count == 1 else available[:count]), period
        pytest.skip("BLOCKED: insufficient free rooms among visible search results")

    def payload(self, room_id=None, period=None):
        if room_id is None:
            room_id = self.test_rooms()[0]["roomid"]
        marker = "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))
        return dict(roomid=room_id, firstname=f"Test{marker}", lastname=f"Guest{marker}",
                    depositpaid=False, bookingdates=period or self.window([room_id]),
                    email=f"rbp.{marker}@example.test", phone="07000000000")

    def track(self, payload, booking_id=None):
        if payload not in self.targets:
            self.targets.append(payload.copy())
        if booking_id:
            self.known[booking_id] = payload.copy()

    def post(self, payload):
        self.admin
        self.track(payload)
        response = self.guest.post(BOOKING, json=payload)
        if response.status_code == 201:
            wrapped = json_response(response, 201)
            self.track(payload, wrapped["bookingid"])
            record = wrapped.get("booking")
            if isinstance(record, dict) and all(record.get(name) == payload.get(name)
                                                for name in ("firstname", "lastname")):
                observed = dict(payload, **{key: record[key] for key in FIELDS})
                self.track(observed, wrapped["bookingid"])
        return response

    def create(self, payload=None):
        payload = self.payload() if payload is None else payload
        document = json_response(self.post(payload), 201)
        booking_id = document["bookingid"]
        assert type(booking_id) is int and booking_id > 0
        verify(document["booking"], payload, booking_id)
        return booking_id

    def bookings(self, room_id=None):
        params = {} if room_id is None else {"roomid": room_id}
        response = self.get(BOOKING, self.admin, params=params)
        if response.status_code == 403 and self.profile == "public-booking" and self.known:
            validation = self.admin.post(f"{AUTH}/validate", json={"token": self.admin.cookies.get("token")})
            if validation.status_code == 403:
                pytest.skip("BLOCKED public reset: confirmed test session is no longer valid")
        return json_response(response)["bookings"]

    def own(self, payload):
        return [row for row in self.bookings() if matches(row, payload)]

    def absent(self, payload):
        names = [(key, payload[key]) for key, prefix in (("firstname", "Test"), ("lastname", "Guest"))
                 if str(payload.get(key, "")).startswith(prefix) and len(payload[key]) > len(prefix) + 4]
        for row in self.bookings():
            if any(row.get(key) == marker for key, marker in names):
                pytest.fail("Unexpected booking with the test marker")

    def detail(self, booking_id):
        response = self.get(f"{BOOKING}/{booking_id}", self.admin)
        if response.status_code == 404 and booking_id in self.known and self.profile == "public-booking":
            pytest.skip("BLOCKED public reset: confirmed test booking disappeared")
        return json_response(response)

    def update(self, booking_id, payload):
        self.track(payload)
        return self.admin.put(f"{BOOKING}/{booking_id}", json=dict(payload, bookingid=booking_id))

    def remove(self, booking_id, payload):
        verify(self.detail(booking_id), payload, booking_id)
        status(self.admin.delete(f"{BOOKING}/{booking_id}"), 202)
        self.deleted.add(booking_id)

    def missing_room(self):
        occupied = set(self.room_ids())
        while True:
            candidate = 2_000_000_000 + secrets.randbelow(100_000_000)
            if candidate not in occupied:
                return candidate

    def messages(self, payload, wait=False):
        email = payload.get("email")
        marker = re.search(r"rbp\.([a-z]+)", email or "")
        period = payload.get("bookingdates")
        if not marker or not isinstance(period, dict) or not all(period.get(k) for k in ("checkin", "checkout")):
            return []
        deadline = monotonic() + (4 if wait else 0)
        while True:
            response = self.get(MESSAGE, self.admin)
            rows = json_response(response)["messages"]
            owned = []
            for row in rows:
                if marker[1] not in str(row.get("name", "")) and row.get("email") != email:
                    continue
                message_id = row["id"]
                detail = json_response(self.get(f"{MESSAGE}/{message_id}", self.admin))
                body = detail.get("description", "")
                if (detail.get("email") == email
                        and f'{payload.get("firstname")} {payload.get("lastname")}' in body
                        and all(day in body for day in period.values())):
                    owned.append(dict(detail, id=message_id))
            if owned or monotonic() >= deadline:
                return owned
            sleep(0.2)

    def cleanup(self):
        if self._admin is None:
            return
        errors = []
        if self.targets:
            try:
                rows = self.bookings()
                for booking_id, payload in self.known.items():
                    if booking_id not in self.deleted and not any(
                        row["bookingid"] == booking_id and any(matches(row, target) for target in self.targets)
                        for row in rows
                    ):
                        self.note("cleanup", f"ID {booking_id} absent or ownership changed")
                for row in rows:
                    owned = next((target for target in self.targets if matches(row, target)), None)
                    if owned is None:
                        continue
                    booking_id = row["bookingid"]
                    response = self.get(f"{BOOKING}/{booking_id}", self.admin)
                    if response.status_code == 200 and matches(response.json(), owned):
                        result = self.admin.delete(f"{BOOKING}/{booking_id}")
                        if result.status_code not in {202, 404}:
                            errors.append(f"Booking cleanup HTTP {result.status_code}")
                    else:
                        self.note("cleanup", f"ID {booking_id} changed before delete")
            except (AssertionError, httpx.HTTPError, KeyError, ValueError) as error:
                errors.append(f"Booking cleanup: {type(error).__name__} {error}")
            try:
                message_ids = {row["id"] for payload in self.targets for row in self.messages(payload)}
                for message_id in message_ids:
                    result = self.admin.delete(f"{MESSAGE}/{message_id}")
                    if result.status_code not in {200, 202, 204, 404}:
                        errors.append(f"Message cleanup HTTP {result.status_code}")
            except (AssertionError, httpx.HTTPError, KeyError, ValueError) as error:
                errors.append(f"Message cleanup: {type(error).__name__} {error}")
        for room_id, name in reversed(self.rooms_created):
            if room_id is None:
                owned_rooms = [row["roomid"] for row in self.rooms() if row["roomName"] == name]
                if len(owned_rooms) != 1:
                    self.note("cleanup", "Unconfirmed room creation could not be resolved uniquely")
                    continue
                room_id = owned_rooms[0]
            response = self.get(f"{ROOM}/{room_id}")
            if response.status_code == 200 and response.json().get("roomName") == name:
                if self.bookings(room_id):
                    errors.append(f"Room {room_id} still has bookings; room cleanup skipped")
                    continue
                result = self.admin.delete(f"{ROOM}/{room_id}")
                if result.status_code not in {200, 202, 204, 404}:
                    errors.append(f"Room cleanup HTTP {result.status_code}")
            else:
                self.note("cleanup", f"Room {room_id} absent or ownership changed")
        assert not errors, "; ".join(errors)
