# webhook-verify

Minimal Flask service that verifies signed webhooks before trusting them.

## Contract

Caller sends:

| Header | Value |
|---|---|
| `X-Signature` | hex `HMAC-SHA256(secret, "<X-Timestamp>.<raw body>")` |
| `X-Timestamp` | unix seconds |
| `Content-Type` | `application/json` |

Body must be JSON with a unique `id`.

Responses: `202` accepted, `400` empty/non-JSON body, `401` bad or stale signature, `409` replay (same `id` seen before), `413` body over 1 MB.

## Run

```bash
pip install -r requirements.txt
export WEBHOOK_SECRET=dev-secret        # powershell: $env:WEBHOOK_SECRET="dev-secret"
python webhook-verify.py                # listens on :5000
```

## Test

```bash
python -m pytest test_webhook_verify.py -q
```

## Limitations

Replay cache is in-process. Behind more than one worker, swap `_Seen` for Redis (`SET NX EX 600`).
