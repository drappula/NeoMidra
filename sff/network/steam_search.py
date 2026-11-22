# NeoMidra - Steam game setup and manifest tool
# Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
#
# This file is part of NeoMidra.
#
# NeoMidra is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# NeoMidra is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with NeoMidra.  If not, see <https://www.gnu.org/licenses/>.

"""Live Steam Store search suggestions for the Simple UI.

The Store's ``SearchSuggestions`` endpoint speaks protobuf rather than
JSON.  The request shape below mirrors what the storefront sends from a
search box; the response carries app IDs and display names, which is all
Simple UI needs to offer a game to the existing download flow.
"""

import base64
import logging
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

_ENDPOINT = "https://store.steampowered.com/um/StoreQuery/SearchSuggestions/"
_COVER_URL = "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{app_id}/capsule_231x87.jpg"
_SESSION = None
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:160.0) "
        "Gecko/20100101 Firefox/160.0"
    ),
    "Accept": "application/octet-stream",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Referer": "https://store.steampowered.com/",
}


def _encode_varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _field_bytes(number, value):
    return _encode_varint((number << 3) | 2) + _encode_varint(len(value)) + value


def _field_string(number, value):
    return _field_bytes(number, value.encode("utf-8"))


def _field_varint(number, value):
    return _encode_varint(number << 3) + _encode_varint(value)


def _encode_query(query, language="english", country="IN"):
    locale = _field_string(1, language) + _field_string(3, country)
    return (
        _field_bytes(2, locale)
        + _field_string(3, query)
        + _field_varint(4, 5)
        + _field_bytes(5, bytes.fromhex("800104800103"))
        + _field_bytes(6, bytes.fromhex("0801800101"))
        + _field_varint(7, 1)
        + _field_varint(8, 1)
        + _field_varint(9, 1)
        + _field_varint(11, 1)
    )


def _decode_varint(data, index):
    value = 0
    shift = 0
    while index < len(data):
        byte = data[index]
        index += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, index
        shift += 7
    raise ValueError("truncated protobuf varint")


def _iter_fields(data):
    index = 0
    while index < len(data):
        tag, index = _decode_varint(data, index)
        number, wire = tag >> 3, tag & 7
        if not number:
            return
        if wire == 0:
            value, index = _decode_varint(data, index)
        elif wire == 1:
            value, index = data[index:index + 8], index + 8
        elif wire == 2:
            length, index = _decode_varint(data, index)
            value, index = data[index:index + length], index + length
        elif wire == 5:
            value, index = data[index:index + 4], index + 4
        else:
            return
        yield number, wire, value


def _asset_url(assets):
    """Build a cover URL from the asset block shipped in the search reply.

    Field 3 is the 231x87 thumbnail Steam itself renders in suggestions;
    fall back to the other sizes only when it is absent.
    """
    template = None
    candidates = {}
    for number, wire, value in _iter_fields(assets):
        if wire != 2 or not isinstance(value, bytes):
            continue
        try:
            text = value.decode()
        except UnicodeDecodeError:
            continue
        if number == 1:
            template = text
        elif number in (2, 3, 4, 18, 19, 20):
            candidates[number] = text
    filename = None
    for number in (3, 19, 2, 18, 4, 20):
        if number in candidates:
            filename = candidates[number]
            break
    if not template or not filename or "${FILENAME}" not in template:
        return ""
    return (
        "https://shared.fastly.steamstatic.com/store_item_assets/"
        + template.replace("${FILENAME}", filename)
    )


def _parse_results(data):
    results = []
    for number, wire, value in _iter_fields(data):
        if number != 3 or wire != 2:
            continue
        app_id = None
        name = None
        cover_url = ""
        for sub_number, sub_wire, sub_value in _iter_fields(value):
            if sub_number == 2 and sub_wire == 0 and app_id is None:
                app_id = sub_value
            elif sub_number == 9 and sub_wire == 0 and app_id is None:
                app_id = sub_value
            elif sub_number == 6 and sub_wire == 2 and name is None:
                try:
                    name = sub_value.decode("utf-8")
                except UnicodeDecodeError:
                    continue
            elif sub_number == 30 and sub_wire == 2:
                cover_url = _asset_url(sub_value)
        if app_id and name and name.strip():
            results.append({
                "app_id": str(app_id),
                "name": name.strip(),
                "cover_url": cover_url,
            })
    return results


def _get_session():
    """Reuse one connection: the first TLS handshake is slow, later queries
    on the same session are an order of magnitude faster."""
    global _SESSION
    if _SESSION is None:
        import requests
        _SESSION = requests.Session()
        _SESSION.headers.update(_HEADERS)
    return _SESSION


def warmup():
    """Establish the Steam connections off the critical path at startup."""
    try:
        results = search_suggestions("a", limit=1)
        logger.debug("Steam search connection warmed (%d result(s))", len(results))
    except Exception as exc:
        logger.debug("Steam search warmup skipped: %s", exc)



def start_keep_warm(interval=15):
    """Keep the search and cover connections alive across idle gaps.

    Steam closes idle keep-alive sockets; without this, the first query
    after a few minutes pays the full cold-handshake cost again.
    """
    import threading as _threading
    import time as _time

    def loop():
        while True:
            _time.sleep(interval)
            try:
                session = _get_session()
                payload = base64.urlsafe_b64encode(_encode_query("a")).decode("ascii").rstrip("=")
                session.get(_ENDPOINT + "?input_protobuf_encoded=" + payload, timeout=4)
                session.get(_COVER_URL.format(app_id="400"), timeout=4)
            except Exception:
                pass

    _threading.Thread(target=loop, name="sff-steam-search-keepalive", daemon=True).start()


def _to_thumbnail(content):
    """Downscale to the size the dropdown actually shows (~96px at 2x)."""
    try:
        from io import BytesIO
        from PIL import Image
        image = Image.open(BytesIO(content)).convert("RGB")
        image.thumbnail((96, 96), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, "JPEG", quality=70, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception as exc:
        logger.debug("cover downscale failed: %s", exc)
        return "data:image/jpeg;base64," + base64.b64encode(content).decode("ascii")


def _fetch_cover(item):
    """Fetch the small store thumbnail through the warmed session.

    The search reply already includes the hashed CDN path for each app, so
    no second service call is needed — the same trick the storefront uses.
    Returning a data URI keeps the view from opening cold CDN connections.
    """
    app_id = item["app_id"]
    urls = [item.get("cover_url"), _COVER_URL.format(app_id=app_id)]
    for url in urls:
        if not url:
            continue
        try:
            response = _get_session().get(url, timeout=4)
            if response.status_code == 200 and response.content[:2] == b"\xff\xd8":
                return _to_thumbnail(response.content)
        except Exception as exc:
            logger.debug("cover fetch failed for %s (%s): %s", app_id, url, exc)
    return ""


def _attach_covers(results):
    if not results:
        return
    with ThreadPoolExecutor(max_workers=6) as pool:
        covers = list(pool.map(_fetch_cover, results))
    for item, cover in zip(results, covers):
        if cover:
            item["cover"] = cover


def search_suggestions(query, limit=20, timeout=6):
    """Return ``[{'app_id': str, 'name': str}, ...]`` for a Steam query.

    Network or parse failures log a warning and yield an empty list — live
    search is a convenience, never a blocker for the rest of the UI.
    """
    query = (query or "").strip()
    if not query:
        return []
    payload = base64.urlsafe_b64encode(_encode_query(query)).decode("ascii").rstrip("=")
    url = _ENDPOINT + "?input_protobuf_encoded=" + payload
    logger.debug("Steam search query: %s", query)
    try:
        response = _get_session().get(url, timeout=timeout)
        response.raise_for_status()
        results = _parse_results(response.content)[:limit]
        _attach_covers(results)
        logger.debug("Steam search '%s' returned %d result(s)", query, len(results))
        return results
    except Exception as exc:
        logger.warning("Steam search failed for '%s': %s", query, exc)
        return []
