# SteaMidra - Steam game setup and manifest tool (SFF)
# Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
#
# This file is part of SteaMidra.
#
# SteaMidra is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# SteaMidra is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with SteaMidra. If not, see <https://www.gnu.org/licenses/>.

import email.utils
import logging
import time
import asyncio
import atexit
import concurrent.futures
import threading
import socket
from urllib.parse import urljoin, urlsplit
import httpx
from sff.network import provider_quota

logger = logging.getLogger(__name__)
_runtime_lock = threading.Lock()
_runtime = None


class _HttpRuntime:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.resolver = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="manifest-dns")
        self.loop.set_default_executor(self.resolver)
        self.dns_slots = threading.BoundedSemaphore(4)
        self.loop.getaddrinfo = self._getaddrinfo
        self.slots = threading.BoundedSemaphore(16)
        self.thread = threading.Thread(target=self._run, name="manifest-http", daemon=True)
        self.thread.start()

    async def _getaddrinfo(self, host, port, *, family=0, type=0, proto=0, flags=0):
        if not self.dns_slots.acquire(blocking=False):
            raise TimeoutError("Manifest DNS resolver saturated")
        try:
            future = self.resolver.submit(socket.getaddrinfo, host, port, family, type, proto, flags)
        except BaseException:
            self.dns_slots.release()
            raise
        future.add_done_callback(lambda _: self.dns_slots.release())
        # Cancelling an HTTP caller must not release a resolver slot while the
        # OS lookup is still running. No queued DNS work accumulates behind it.
        return await asyncio.shield(asyncio.wrap_future(future))

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        pending = asyncio.all_tasks(self.loop)
        for task in pending:
            task.cancel()
        if pending:
            self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self.loop.close()

    def get(self, url, headers, params, max_bytes, timeout, redirects):
        started = time.monotonic()
        if not self.slots.acquire(timeout=max(0, timeout)):
            raise TimeoutError("Manifest HTTP queue saturated")

        async def run():
            try:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError("Manifest request deadline")
                return await _bounded_get(url, headers, params, max_bytes, remaining, redirects)
            finally:
                self.slots.release()

        future = asyncio.run_coroutine_threadsafe(run(), self.loop)
        try:
            return future.result(timeout=max(0, timeout - (time.monotonic() - started)))
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise TimeoutError("Manifest request deadline") from None

    def close(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=2)
        self.resolver.shutdown(wait=False, cancel_futures=True)


def shutdown_runtime():
    global _runtime
    with _runtime_lock:
        current, _runtime = _runtime, None
    if current:
        current.close()


atexit.register(shutdown_runtime)


def bounded_get(url, headers=None, params=None, max_bytes=64 * 1024 * 1024, timeout=60, redirects=True):
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = _HttpRuntime()
        runtime = _runtime
    return runtime.get(url, headers, params, max_bytes, timeout, redirects)


async def _bounded_get(url, headers, params, max_bytes, timeout, redirects):
    original = urlsplit(url)
    if headers and original.scheme != "https":
        raise ValueError("Authenticated provider requires HTTPS")
    outgoing = dict(headers or {})
    outgoing["Accept-Encoding"] = "identity"
    async with asyncio.timeout(timeout):
        # The read timeout gets the caller's whole deadline: generation
        # endpoints (Ryuu, Hubcap) may sit silent for minutes building the
        # archive before the first byte, while connect/pool stay capped.
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(connect=12.0, read=float(timeout), write=12.0, pool=12.0),
        ) as client:
            for hop in range(4):
                async with client.stream("GET", url, headers=outgoing, params=params) as response:
                    if response.status_code in (301, 302, 303, 307, 308) and redirects:
                        next_url = urljoin(str(response.url), response.headers.get("location", ""))
                        target = urlsplit(next_url)
                        if (target.scheme, target.hostname, target.port) != (original.scheme, original.hostname, original.port):
                            raise ValueError("Cross-origin provider redirect")
                        url, params = next_url, None
                        continue
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise ValueError("Unsupported manifest content encoding")
                    expected = response.headers.get("content-length")
                    if expected is not None and (not expected.isdigit() or int(expected) > max_bytes):
                        raise ValueError("Manifest response too large")
                    body = bytearray()
                    async for chunk in response.aiter_raw():
                        if len(chunk) > max_bytes - len(body):
                            raise ValueError("Manifest response too large")
                        body.extend(chunk)
                    if expected is not None and len(body) != int(expected):
                        raise ValueError("Incomplete manifest response")
                    return httpx.Response(response.status_code, headers=response.headers, content=bytes(body),
                                          request=httpx.Request("GET", url.split("?", 1)[0]))
    raise ValueError("Provider redirect limit")


def hubcap_get(root, key, path, bucket="single", params=None, max_bytes=64 * 1024 * 1024):
    account = provider_quota.account_id("hubcap", key)
    headers = {"Authorization": "Bearer " + key}
    before = provider_quota.sequence(root, account, bucket)
    try:
        usage = bounded_get("https://hubcapmanifest.com/api/v1/generate/usage", headers=headers, max_bytes=65536, timeout=2)
        if usage.status_code in (401, 403):
            return usage
        if usage.status_code == 429:
            return usage
        if usage.status_code == 200:
            data = usage.json()
            if data.get("steam_service_ready") is False:
                return httpx.Response(503)
            state = data.get(bucket, data.get("usage", {}).get(bucket, {}))
            remaining = state.get("remaining")
            reset = state.get("reset_epoch", state.get("reset_timestamp", 0))
            if not isinstance(reset, int):
                reset = 0
            if isinstance(state.get("reset_in_seconds"), int):
                reset = int(time.time()) + state["reset_in_seconds"]
            if isinstance(remaining, int):
                provider_quota.observe(root, account, remaining, reset, before, bucket)
    except (OSError, ValueError, httpx.RequestError):
        logger.debug("Hubcap usage probe unavailable")
    allowed, retry, reservation = provider_quota.reserve(root, account, bucket)
    if not allowed:
        return httpx.Response(429, headers={"Retry-After": str(max(1, retry - int(time.time())))})
    response = bounded_get("https://hubcapmanifest.com/api/v1" + path, headers=headers, params=params,
                           max_bytes=max_bytes)
    provider_quota.complete(root, account, reservation, bucket)
    if response.status_code == 429:
        raw = response.headers.get("retry-after", "60")
        try:
            reset = int(time.time()) + int(raw)
        except ValueError:
            try:
                reset = int(email.utils.parsedate_to_datetime(raw).timestamp())
            except (TypeError, ValueError):
                reset = int(time.time()) + 60
        provider_quota.observe(root, account, 0, reset, provider_quota.sequence(root, account, bucket), bucket)
    return response
