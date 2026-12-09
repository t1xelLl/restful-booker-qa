import os
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, sleep

import httpx
import pytest

from support import BOOKING, MESSAGE, ROOM, json_response, shifted, status


def assert_occupied(site, room_id, period):
    assert room_id in [row["roomid"] for row in site.unavailable(period)]
    assert room_id not in site.room_ids(period)


def test_INT_01(site):
    payload = site.payload()
    room_id, period = payload["roomid"], payload["bookingdates"]
    assert period not in site.summary(room_id)
    site.create(payload)
    assert period in site.summary(room_id)
    assert room_id in [row["roomid"] for row in site.unavailable(period)]


@pytest.mark.public_write
def test_INT_02(site):
    room, period = site.offered()
    room_id = room["roomid"]
    assert room_id in site.room_ids(period)
    site.create(site.payload(room_id, period))
    assert_occupied(site, room_id, period)
    assert json_response(site.get(f"{ROOM}/{room_id}"))["roomid"] == room_id


def test_INT_03(site):
    first, other = [room["roomid"] for room in site.test_rooms(2)]
    period = site.window([first, other])
    assert {first, other} <= set(site.room_ids(period))
    site.create(site.payload(first, period))
    assert_occupied(site, first, period)
    assert other in site.room_ids(period)


def test_INT_06(site):
    first = site.payload()
    room_id, old = first["roomid"], first["bookingdates"]
    new = shifted(old, 5, 5)
    booking_id = site.create(first)
    assert_occupied(site, room_id, old)
    assert room_id in site.room_ids(new)
    status(site.update(booking_id, dict(first, bookingdates=new)), 200)
    assert_occupied(site, room_id, new)
    assert room_id in site.room_ids(old)
    ranges = {(row["start"], row["end"]) for row in site.report(room_id)}
    assert (new["checkin"], new["checkout"]) in ranges
    assert (old["checkin"], old["checkout"]) not in ranges


def test_INT_07(site):
    payload = site.payload()
    room_id, period = payload["roomid"], payload["bookingdates"]
    booking_id = site.create(payload)
    assert_occupied(site, room_id, period)
    assert any(row["start"] == period["checkin"] and row["end"] == period["checkout"]
               for row in site.report(room_id))
    site.remove(booking_id, payload)
    assert room_id in site.room_ids(period)
    assert not any(row["start"] == period["checkin"] and row["end"] == period["checkout"]
                   for row in site.report(room_id))


def test_INT_08(site):
    payload = site.payload()
    site.create(payload)
    rows = site.messages(payload, wait=True)
    assert len(rows) == 1
    message = rows[0]
    assert message["name"] == f'{payload["firstname"]} {payload["lastname"]}'
    if (message["email"], message["phone"]) != (payload["email"], payload["phone"]):
        pytest.fail("Notification contacts differ", pytrace=False)
    assert "booking" in message["subject"].lower()
    assert all(day in message["description"] for day in payload["bookingdates"].values())


def test_INT_09(site):
    first = site.payload()
    second = site.payload(first["roomid"], first["bookingdates"])
    site.create(first)
    assert len(site.messages(first, wait=True)) == 1
    status(site.post(second), 409)
    assert not site.messages(second, wait=True)
    assert len(site.messages(first)) == 1


@pytest.mark.q
def test_INT_12(site):
    room_id = site.test_rooms()[0]["roomid"]
    payload = site.payload(room_id, site.window([room_id], nights=4))
    site.create(payload)
    period = shifted(payload["bookingdates"], -2, -2)
    in_catalog = room_id in site.room_ids(period)
    result = site.post(site.payload(room_id, period))
    site.note("availability_vs_booking", f"{period}; room offered={in_catalog}; HTTP {result.status_code}")
    status(result, 409)
    assert not in_catalog


@pytest.mark.q
def test_INT_13(site):
    first = site.payload()
    second = site.payload(first["roomid"], first["bookingdates"])
    gate = Barrier(2, timeout=10)
    clients = [site.client(), site.client()]
    for payload in (first, second):
        site.track(payload)

    def book(client, payload):
        gate.wait()
        return client.post(BOOKING, json=payload)

    with ThreadPoolExecutor(max_workers=2) as executor:
        operations = [executor.submit(book, client, payload)
                      for client, payload in zip(clients, (first, second))]
        responses = [operation.result() for operation in operations]
    for payload, response in zip((first, second), responses):
        if response.status_code == 201:
            site.track(payload, json_response(response, 201)["bookingid"])
    codes = [response.status_code for response in responses]
    rows = site.own(first) + site.own(second)
    site.note("race", f"HTTP {codes}, records={len(rows)}, period={first['bookingdates']}")
    assert sorted(codes) == [201, 409] and len(rows) == 1


@pytest.mark.q
def test_INT_14(site):
    stop = os.getenv("MESSAGE_STOP_COMMAND")
    start = os.getenv("MESSAGE_START_COMMAND")
    if not stop or not start:
        pytest.skip("BLOCKED: control of isolated Message requires MESSAGE_STOP_COMMAND and MESSAGE_START_COMMAND")
    payload = site.payload()
    site.track(payload)
    try:
        subprocess.run(shlex.split(stop), check=True, timeout=60)
        try:
            still_running = site.get(f"{MESSAGE}/count", timeout=4).status_code == 200
        except httpx.RequestError:
            still_running = False
        if still_running:
            pytest.skip("BLOCKED: Message remained available after the stop command")
        response = site.post(payload)
        during = len(site.own(payload))
    finally:
        subprocess.run(shlex.split(start), check=True, timeout=60)
        deadline = monotonic() + 45
        while monotonic() < deadline:
            try:
                if site.get(f"{MESSAGE}/count", timeout=4).status_code == 200:
                    break
            except httpx.RequestError:
                pass
            sleep(0.5)
        else:
            pytest.fail("Message did not become available after restart", pytrace=False)
    after = len(site.own(payload))
    site.note("message_outage", f"HTTP {response.status_code}; bookings during={during}; after={after}")
    assert during <= 1 and after <= 1
    pytest.skip("BLOCKED Q: retry and compensation rule pending, see message outage observation")
