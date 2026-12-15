"""Place search and reverse lookup through Nominatim. Standard library only."""

import json
import logging
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import limits

log = logging.getLogger("ime.geocode")

BASE_URL = "https://nominatim.openstreetmap.org"
USER_AGENT = "ImageMetadataEditor/0.1 (local tool)"
TIMEOUT_SECONDS = 10
MIN_INTERVAL_SECONDS = 1.0
CACHE_SIZE = 256
FALLBACK_CA_FILE = "/etc/ssl/cert.pem"

_cache: dict[str, object] = {}
_lock = threading.Lock()
_last_request = 0.0

# Photon is built for search-as-you-type. Nominatim's policy forbids that use.
PHOTON_URL = "https://photon.komoot.io/api"
PHOTON_INTERVAL_SECONDS = 0.5
_photon_lock = threading.Lock()
_last_photon = 0.0


class GeocodeError(Exception):
    """Nominatim could not be reached or gave no usable answer."""


class LookupsUsedUp(GeocodeError):
    """Today's outside lookups are used up."""


def _count_lookup() -> None:
    """Count one real request to Photon or Nominatim against the daily cap."""
    if not limits.lookups.take():
        raise LookupsUsedUp("daily lookup cap reached")


def _ssl_context() -> ssl.SSLContext:
    """Default SSL context. Falls back to the system CA file when Python has no CA bundle."""
    context = ssl.create_default_context()
    paths = ssl.get_default_verify_paths()
    has_file = bool(paths.cafile and os.path.isfile(paths.cafile))
    has_folder = bool(paths.capath and os.path.isdir(paths.capath) and os.listdir(paths.capath))
    empty = not has_file and not has_folder and context.cert_store_stats()["x509_ca"] == 0
    if empty and os.path.isfile(FALLBACK_CA_FILE):
        context.load_verify_locations(FALLBACK_CA_FILE)
    return context


def fetch(path: str, params: dict) -> object:
    """One request to Nominatim. At most one request per second leaves this process."""
    global _last_request
    url = f"{BASE_URL}{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _lock:
        wait = MIN_INTERVAL_SECONDS - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=_ssl_context()) as answer:
                return json.loads(answer.read())
        except (urllib.error.URLError, OSError, ValueError) as err:
            log.warning("nominatim request failed: %s", err)
            raise GeocodeError(str(err)) from err
        finally:
            _last_request = time.monotonic()


def _cached(key: str, path: str, params: dict) -> object:
    """Answer from the cache, or fetch and remember it."""
    if key in _cache:
        return _cache[key]
    _count_lookup()
    data = fetch(path, params)
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[key] = data
    return data


def search(query: str) -> list[dict]:
    """Up to five places for a search text."""
    query = " ".join(query.split())
    params = {"q": query, "format": "jsonv2", "limit": 5, "accept-language": "en"}
    data = _cached(f"search:{query.lower()}", "/search", params)
    places = []
    for item in data if isinstance(data, list) else []:
        try:
            place = {
                "name": str(item["display_name"]),
                "latitude": float(item["lat"]),
                "longitude": float(item["lon"]),
            }
        except (KeyError, TypeError, ValueError):
            continue
        if all(place["name"] != seen["name"] for seen in places):
            places.append(place)
    return places[:5]


def fetch_photon(params: dict) -> object:
    """One request to Photon, the search-as-you-type service. Requests are spaced half a second apart."""
    global _last_photon
    url = f"{PHOTON_URL}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _photon_lock:
        wait = PHOTON_INTERVAL_SECONDS - (time.monotonic() - _last_photon)
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=_ssl_context()) as answer:
                return json.loads(answer.read())
        except (urllib.error.URLError, OSError, ValueError) as err:
            log.warning("photon request failed: %s", err)
            raise GeocodeError(str(err)) from err
        finally:
            _last_photon = time.monotonic()


def suggest(query: str) -> list[dict]:
    """Up to five places while the user is still typing."""
    query = " ".join(query.split())
    key = f"suggest:{query.lower()}"
    if key in _cache:
        return _cache[key]
    _count_lookup()
    data = fetch_photon({"q": query, "limit": 5, "lang": "en"})
    places: list[dict] = []
    for item in (data.get("features") if isinstance(data, dict) else None) or []:
        try:
            props = item["properties"]
            longitude, latitude = item["geometry"]["coordinates"][:2]
            parts = [props.get(part) for part in ("name", "city", "state", "country")]
            name = ", ".join(dict.fromkeys(str(part) for part in parts if part))
            place = {"name": name, "latitude": float(latitude), "longitude": float(longitude)}
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if name and all(name != seen["name"] for seen in places):
            places.append(place)
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[key] = places
    return places


def _short_name(data: dict) -> str:
    """A short label such as Pankow, Berlin, Germany."""
    address = data.get("address") or {}
    parts: list[str] = []
    for keys in (
        ("suburb", "borough", "city_district", "village", "hamlet", "neighbourhood"),
        ("city", "town", "municipality", "county", "state"),
        ("country",),
    ):
        value = next((address[key] for key in keys if address.get(key)), None)
        if value and value not in parts:
            parts.append(str(value))
    return ", ".join(parts) or str(data.get("display_name") or "")


def reverse(latitude: float, longitude: float) -> str:
    """Place name for a position. Empty when Nominatim knows no place there."""
    lat, lon = round(latitude, 4), round(longitude, 4)
    params = {
        "lat": lat, "lon": lon, "format": "jsonv2", "zoom": 14,
        "addressdetails": 1, "accept-language": "en",
    }
    data = _cached(f"reverse:{lat},{lon}", "/reverse", params)
    return _short_name(data) if isinstance(data, dict) else ""
