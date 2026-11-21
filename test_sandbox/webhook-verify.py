"""Verify signed webhooks with HMAC-SHA256, a timestamp window, and replay dedupe."""

import hashlib
import hmac
import json
import os
import threading
import time

from flask import Flask, jsonify, request

MAX_BODY = 1024 * 1024
MAX_SKEW = 300  # seconds
SEEN_TTL = 600


class ReplayCache:
    """In-memory set of accepted event ids.

    ponytail: single-process dict. Multi-worker deploys need Redis
    (`SET key 1 NX EX 600`) or the same event is accepted twice.
    """

    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}

    def claim(self, event_id: str) -> bool:
        now = self._clock()
        with self._lock:
            for key, expiry in list(self._seen.items()):
                if expiry <= now:
                    del self._seen[key]
            if event_id in self._seen:
                return False
            self._seen[event_id] = now + SEEN_TTL
            return True


def sign(secret: bytes, timestamp: str, body: bytes) -> str:
    return hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def create_app(secret: bytes, clock=time.time):
    app = Flask(__name__)
    cache = ReplayCache(clock=clock)

    @app.post("/webhook")
    def webhook():
        body = request.get_data(cache=False)
        if len(body) > MAX_BODY:
            return jsonify(error="payload too large"), 413
        if not body:
            return jsonify(error="empty body"), 400

        signature = request.headers.get("X-Signature", "")
        timestamp = request.headers.get("X-Timestamp", "")
        if not signature or not timestamp:
            return jsonify(error="missing signature headers"), 401

        try:
            delta = abs(float(clock()) - float(timestamp))
        except ValueError:
            return jsonify(error="bad timestamp"), 401
        if delta > MAX_SKEW:
            return jsonify(error="timestamp outside window"), 401

        try:
            given = bytes.fromhex(signature)
        except ValueError:
            return jsonify(error="signature not hex"), 401
        if not hmac.compare_digest(given, bytes.fromhex(sign(secret, timestamp, body))):
            return jsonify(error="bad signature"), 401

        try:
            event = json.loads(body)
        except ValueError:
            return jsonify(error="body is not JSON"), 400
        event_id = event.get("id") if isinstance(event, dict) else None
        if not isinstance(event_id, str) or not event_id:
            return jsonify(error="missing event id"), 400

        if not cache.claim(event_id):
            return jsonify(error="replay"), 409

        return jsonify(status="accepted", id=event_id), 202

    return app


if __name__ == "__main__":
    secret = os.environ.get("WEBHOOK_SECRET")
    if not secret:
        raise SystemExit("WEBHOOK_SECRET is not set")
    create_app(secret.encode()).run(host="127.0.0.1", port=5000)
