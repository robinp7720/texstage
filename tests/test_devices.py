# SPDX-FileCopyrightText: 2026 Stefan Decker
# SPDX-License-Identifier: Apache-2.0
"""texstage's presenter devices (server/devices.py): pairing an iPad from the presenter window,
and what a paired device may do."""
from __future__ import annotations

import json

from starlette.testclient import TestClient

from fake_bundle import make_bundle
from test_server import KEY, config, join, recv, say_hello, world  # noqa: F401  (the fixture)
from texstage.server.app import create_app
from texstage.server.devices import PAIR_MS, Devices


def test_pairing_a_presenter_device(world):  # noqa: F811
    """The presenter window (the key) offers a one-time code; the device that opens it waits
    with a code to compare; the lecturer allows it; the device then presents with a token of
    its own - it neither publishes nor pairs - until it is removed, which ends its connection."""
    client, fb = world
    key = {"X-Texquiz-Key": KEY}
    assert client.post("/api/pair").status_code == 403                    # the presenter key only
    offer = client.post("/api/pair", headers=key).json()
    assert offer["url"] == f"http://quiz.test/stage#pair={offer['token']}" and offer["qr"].startswith("<svg")
    assert client.get(f"/api/pair/{offer['token']}", headers=key).json()["state"] == "waiting"
    claim = client.post("/api/pair/claim", json={"token": offer["token"], "name": "iPad · Safari\u0007"}).json()
    assert len(claim["code"]) == 4
    second = client.post("/api/pair/claim", json={"token": offer["token"], "name": "a student"})
    assert second.status_code == 404                                       # one device per code
    assert client.post("/api/pair/wait", json={"claim": claim["claim"]}).json() == {"state": "claimed"}
    status = client.get(f"/api/pair/{offer['token']}", headers=key).json()
    assert status == {"state": "claimed", "name": "iPad · Safari", "code": claim["code"]}
    assert client.post(f"/api/pair/{offer['token']}", json={"allow": True}).status_code == 403
    assert client.post(f"/api/pair/{offer['token']}", json={"allow": True}, headers=key).json() == {"state": "approved"}
    done = client.post("/api/pair/wait", json={"claim": claim["claim"]}).json()
    assert done["state"] == "approved" and done["device"]
    assert client.post("/api/pair/wait", json={"claim": claim["claim"]}).status_code == 404     # told once
    device = {"X-Texquiz-Device": done["device"]}
    assert [d["bundle"] for d in client.get("/api/decks", headers=device).json()] == [fb.id]
    assert client.get(f"/api/deck/{fb.id}", headers=device).status_code == 200
    assert client.post("/api/pair", headers=device).status_code == 403    # a device pairs no devices
    assert client.get("/api/devices", headers=device).status_code == 403
    assert client.put(f"/api/bundles/{fb.id}", content=b"x", headers=device).status_code == 403   # nor publishes
    (listed,) = client.get("/api/devices", headers=key).json()
    assert listed["name"] == "iPad · Safari" and listed["seen"] and listed["paired"]
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "role": "stage", "device": done["device"], "deck": fb.deck, "bundle": fb.id, "id": 1})
        assert recv(ws, "welcome")["role"] == "stage"
        assert client.delete(f"/api/devices/{listed['id']}", headers=key).json() == {"removed": True}
        assert recv(ws, "bye")["reason"] == "removed"                      # out at once
    assert client.get("/api/decks", headers=device).status_code == 403
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "role": "stage", "device": done["device"], "deck": fb.deck, "bundle": fb.id, "id": 1})
        assert recv(ws, "error")["error"] == "bad-key"
    other = client.post("/api/pair", headers=key).json()
    waiting = client.post("/api/pair/claim", json={"token": other["token"], "name": "a student"}).json()
    client.post(f"/api/pair/{other['token']}", json={"allow": False}, headers=key)
    assert client.post("/api/pair/wait", json={"claim": waiting["claim"]}).json() == {"state": "denied"}
    assert client.post("/api/pair/claim", json={"token": "made-up", "name": "x"}).status_code == 404


def test_pairing_codes_expire_and_only_hashes_are_kept(tmp_path):
    devices = Devices(tmp_path / "devices.json")
    late = devices.offer("ada", 0)
    assert devices.claim(late.token, "late", PAIR_MS + 1) is None         # two minutes are over
    p = devices.offer("ada", 0)
    waiting = devices.claim(p.token, "iPad", 1000)
    assert devices.decide("bob", p.token, True, 2000) is None              # another lecturer's code
    assert devices.decide("ada", p.token, True, 2000).state == "approved"
    token = devices.wait(waiting.claim, 3000).device
    stored = (tmp_path / "devices.json").read_text(encoding="utf-8")
    (entry,) = json.loads(stored).values()
    assert entry["owner"] == "ada" and entry["name"] == "iPad" and token not in stored    # only its hash
    assert devices.who(token, 4000)[0] == "ada" and devices.who("guess", 4000) is None


def paired_presenter(app, owner):
    devices = app.state.server.devices
    pair = devices.offer(owner, 0)
    claim = devices.claim(pair.token, "Tablet", 1)
    devices.decide(owner, pair.token, True, 2)
    return devices.wait(claim.claim, 3).device


def test_paired_devices_follow_their_lecturers_selection(tmp_path):
    a = make_bundle(tmp_path / "bundles", deck="a", title="First", stage="pdf")
    b = make_bundle(tmp_path / "bundles", deck="b", title="Second", stage="pdf")
    app = create_app(config(tmp_path))
    other = app.state.server.lecturers.add("other")
    token = paired_presenter(app, "local")
    credentials = {"key": None, "device": token, "follow": True}
    headers = {"X-Texquiz-Device": token}
    with TestClient(app) as api, api.websocket_connect("/ws") as laptop, api.websocket_connect("/ws") as tablet:
        assert api.get("/api/presenting").status_code == 403
        assert api.get("/api/presenting", headers=headers).json() is None
        first = say_hello(laptop, a, role="stage", chosen=True)
        assert say_hello(tablet, a, role="stage", **credentials)["session"] == first["session"]
        with api.websocket_connect("/ws") as window:
            for role in ("display", "host", "stage"):     # a projector, console or passive laptop tab
                assert say_hello(window, b, role=role)["t"] == "welcome"
            say_hello(window, b, role="stage", key=other, chosen=True)
            say_hello(window, b, role="stage", chosen=True, **credentials)
        assert api.get("/api/presenting", headers=headers).json()["bundle"] == a.id
        assert api.get("/api/presenting", headers={"X-Texquiz-Key": other}).json()["bundle"] == b.id
        with api.websocket_connect("/ws") as phone:
            join(phone, first["pin"], "Student")
            second = say_hello(laptop, b, role="stage", chosen=True)
            switched = recv(tablet, "bye")
            assert switched["reason"] == "presenter-deck"
            assert switched["detail"] == {"bundle": b.id, "name": "Second"}
            current = api.get("/api/presenting", headers=headers)
            assert "no-store" in current.headers["Cache-Control"] and current.json() == switched["detail"]
            assert recv(phone, "state")["session"]["pin"] == first["pin"]
        with api.websocket_connect("/ws") as awake:
            stale = say_hello(awake, a, role="stage", **credentials)
            assert stale["error"] == "presenter-deck" and stale["detail"] == switched["detail"]
            assert say_hello(awake, b, role="stage", **credentials)["session"] == second["session"]
        # Closing and reloading the old laptop tab cannot reclaim selection.
        say_hello(laptop, a, role="stage")
        assert api.get("/api/presenting", headers=headers).json()["bundle"] == b.id
        assert api.post(f"/api/decks/b/lectures/{second['session']}/end", headers={"X-Texquiz-Key": KEY}).is_success
        assert api.get("/api/presenting", headers=headers).json() is None
        with api.websocket_connect("/ws") as late:
            assert say_hello(late, b, role="stage", **credentials)["error"] == "no-session"
            say_hello(late, b, role="host")
            assert api.get("/api/presenting", headers=headers).json() is None


def test_following_a_rebuilt_deck_waits_for_the_laptops_confirmation(tmp_path):
    old = make_bundle(tmp_path / "bundles", title="Original", stage="pdf")
    new = make_bundle(tmp_path / "bundles", title="Rebuilt", stage="pdf")
    app = create_app(config(tmp_path))
    credentials = {"key": None, "device": paired_presenter(app, "local"), "follow": True}
    with TestClient(app) as api, api.websocket_connect("/ws") as laptop, api.websocket_connect("/ws") as tablet:
        first = say_hello(laptop, old, role="stage", chosen=True)
        say_hello(tablet, old, role="stage", **credentials)
        tablet.send_json({"t": "board", "after": 256, "kind": "blank", "id": "board"})
        recv(tablet, "ok")
        refused = say_hello(laptop, new, role="stage", chosen=True, ask=True)
        assert refused["error"] == "replaces-game"
        assert api.get("/api/presenting", headers={"X-Texquiz-Key": KEY}).json()["bundle"] == old.id
        second = say_hello(laptop, new, role="stage", chosen=True)
        assert second["pin"] != first["pin"]
        assert recv(tablet, "bye")["detail"]["bundle"] == new.id
        with api.websocket_connect("/ws") as awake:
            assert say_hello(awake, old, role="stage", **credentials)["error"] == "presenter-deck"
            assert say_hello(awake, new, role="stage", **credentials)["pin"] == second["pin"]
