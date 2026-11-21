import importlib.util
import json
import time

import pytest

spec = importlib.util.spec_from_file_location("webhook_verify", "webhook-verify.py")
wh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wh)

SECRET = b"topsecret"
STORED = {}
_OMIT = object()


def _now():
    return STORED.get("now", 1_700_000_000.0)


@pytest.fixture()
def client():
    STORED["now"] = 1_700_000_000.0
    app = wh.create_app(SECRET, clock=_now)
    app.config.update(TESTING=True)
    return app.test_client()


def post(client, body, *, ts=None, signature=_OMIT):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    ts = str(int(STORED["now"])) if ts is None else str(ts)
    sig = wh.sign(SECRET, ts, raw) if signature is _OMIT else signature
    headers = {"Content-Type": "application/json", "X-Timestamp": ts}
    if sig is not None:
        headers["X-Signature"] = sig
    return client.post("/webhook", data=raw, headers=headers)


def test_valid_signature_accepted(client):
    r = post(client, {"id": "evt_1", "kind": "push"})
    assert r.status_code == 202
    assert r.get_json()["id"] == "evt_1"


def test_tampered_body_rejected(client):
    raw = json.dumps({"id": "evt_2", "amount": 1}).encode()
    ts = str(int(STORED["now"]))
    sig = wh.sign(SECRET, ts, raw)
    r = client.post(
        "/webhook",
        data=json.dumps({"id": "evt_2", "amount": 999}).encode(),
        headers={"X-Signature": sig, "X-Timestamp": ts},
    )
    assert r.status_code == 401


def test_missing_signature_header_rejected(client):
    r = post(client, {"id": "evt_3"}, signature=None)
    assert r.status_code == 401


def test_wrong_secret_rejected(client):
    raw = json.dumps({"id": "evt_4"}).encode()
    ts = str(int(STORED["now"]))
    sig = wh.sign(b"wrong", ts, raw)
    r = client.post("/webhook", data=raw, headers={"X-Signature": sig, "X-Timestamp": ts})
    assert r.status_code == 401


def test_replayed_event_rejected(client):
    assert post(client, {"id": "evt_5"}).status_code == 202
    assert post(client, {"id": "evt_5"}).status_code == 409


def test_stale_timestamp_rejected(client):
    assert post(client, {"id": "evt_6"}, ts=STORED["now"] - 301).status_code == 401


def test_empty_body_rejected(client):
    r = client.post("/webhook", data=b"", headers={"X-Signature": "00", "X-Timestamp": "1"})
    assert r.status_code == 400


def test_non_json_body_rejected(client):
    assert post(client, b"not json").status_code == 400


def test_non_hex_signature_rejected(client):
    assert post(client, {"id": "evt_7"}, signature="zzzz").status_code == 401
