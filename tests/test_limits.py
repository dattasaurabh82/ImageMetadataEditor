"""Rules for running in public: job queue, limits per address, client address, caps. No network, no sleeping clock."""

import struct
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi.testclient import TestClient

import geocode
import limits
import main
import preview
import store
from conftest import upload

BUSY = {"error": "The tool is busy right now. Try again in a moment."}
FULL = {"error": "The tool is full right now. Try again in a few minutes."}
RESTING = {"error": "The place search is resting until tomorrow."}
UNKNOWN_ID = "0" * 32


def too_many(seconds: int) -> dict:
    minutes = max(1, -(-seconds // 60))
    unit = "minute" if minutes == 1 else "minutes"
    return {"error": f"Too many requests from your address. Try again in about {minutes} {unit}."}



class Clock:
    """A clock the test moves by hand."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(client):
    fake = Clock()
    limits.limiter.clock = fake
    return fake


@pytest.fixture
def fake_places(monkeypatch):
    """Replace both functions that talk to the network and count their calls."""
    calls = []

    def fake_fetch(path, params):
        calls.append(path)
        if path == "/reverse":
            return {"address": {"city": "Berlin", "country": "Germany"}}
        return [{"display_name": "Berlin, Germany", "lat": "52.5", "lon": "13.4"}]

    def fake_photon(params):
        calls.append("photon")
        return {"features": [{"properties": {"name": "Berlin"}, "geometry": {"coordinates": [13.4, 52.5]}}]}

    monkeypatch.setattr(geocode, "fetch", fake_fetch)
    monkeypatch.setattr(geocode, "fetch_photon", fake_photon)
    geocode._cache.clear()
    yield calls
    geocode._cache.clear()


def wait_until(check, seconds: float = 10) -> bool:
    """Poll until the check is true. Only for things another thread is about to do."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.005)
    return False


# ---------- job queue ----------


def test_heavy_work_waits_in_line(client, images, monkeypatch):
    """One job at a time: the second preview waits, the third finds the line full."""
    monkeypatch.setattr(limits, "jobs", limits.JobQueue(1, 1))
    ids = [upload(client, images["JPEG"]).json()["id"] for _ in range(3)]
    started, release, running = threading.Event(), threading.Event(), []
    real_make = preview.make

    def slow_make(path, file_type):
        running.append(1)
        assert len(running) == 1
        started.set()
        release.wait(10)
        running.pop()
        return real_make(path, file_type)

    monkeypatch.setattr(preview, "make", slow_make)
    with ThreadPoolExecutor(2) as pool:
        try:
            first = pool.submit(client.get, f"/api/preview/{ids[0]}")
            assert started.wait(10)
            second = pool.submit(client.get, f"/api/preview/{ids[1]}")
            assert wait_until(lambda: limits.jobs.waiting == 1)
            assert client.get("/api/busy").json() == {"waiting": 1}
            assert client.get("/api/health").status_code == 200
            third = client.get(f"/api/preview/{ids[2]}")
            assert third.status_code == 503
            assert third.json() == BUSY
            assert third.headers["retry-after"] == "10"
            turned_away = upload(client, images["JPEG"])
            assert turned_away.status_code == 503 and turned_away.json() == BUSY
            assert not second.done()
        finally:
            release.set()
        assert first.result(10).status_code == 200
        assert second.result(10).status_code == 200
    assert client.get("/api/busy").json() == {"waiting": 0}
    assert client.get(f"/api/preview/{ids[2]}").status_code == 200


def test_apply_and_upload_use_the_queue(client, images, monkeypatch):
    upload_id = upload(client, images["JPEG"]).json()["id"]
    monkeypatch.setattr(limits, "jobs", limits.JobQueue(1, 0))
    with limits.jobs.slot():
        answers = [
            client.post(f"/api/apply/{upload_id}", json={"fields": {"title": "x"}}),
            upload(client, images["JPEG"]),
            client.get(f"/api/preview/{upload_id}"),
        ]
    for answer in answers:
        assert answer.status_code == 503 and answer.json() == BUSY
        assert answer.headers["retry-after"] == "10"
    assert [path.name for path in store.ROOT.iterdir()] == [upload_id]
    assert client.post(f"/api/apply/{upload_id}", json={"fields": {"title": "x"}}).status_code == 200


def test_waiting_too_long_is_busy():
    queue = limits.JobQueue(1, 5, max_wait_seconds=0.02)
    with queue.slot():
        with pytest.raises(limits.Busy):
            with queue.slot():
                pass
        assert queue.waiting == 0
    with queue.slot():
        pass


def test_two_jobs_run_side_by_side_by_default():
    assert (limits.MAX_JOBS, limits.MAX_WAITING, limits.MAX_WAIT_SECONDS) == (2, 10, 60)
    queue = limits.JobQueue(2, 10)
    with queue.slot(), queue.slot():
        assert queue.waiting == 0 and not queue.full()


# ---------- limits per address ----------


def post_upload(client):
    return client.post("/api/upload", data={"last_modified": "1"})


@pytest.mark.parametrize("kind, call, limit, window", [
    ("upload", post_upload, 12, 600),
    ("apply", lambda c: c.post(f"/api/apply/{UNKNOWN_ID}", json={}), 40, 600),
    ("preview", lambda c: c.get(f"/api/preview/{UNKNOWN_ID}"), 40, 600),
    ("geocode", lambda c: c.get("/api/geocode", params={"q": "Berlin"}), 15, 60),
    ("reverse", lambda c: c.get("/api/reverse", params={"lat": 52.5, "lon": 13.4}), 40, 60),
])
def test_limit_triggers_and_recovers(client, clock, fake_places, kind, call, limit, window):
    assert limits.RATES[kind] == (limit, window)
    for _ in range(limit):
        assert call(client).status_code != 429
    answer = call(client)
    assert answer.status_code == 429
    assert answer.json() == too_many(window)
    assert answer.headers["retry-after"] == str(window)
    clock.now += window - 1
    assert call(client).headers["retry-after"] == "1"
    clock.now += 1
    assert call(client).status_code != 429


def test_suggest_over_the_limit_is_an_empty_list(client, clock, fake_places):
    assert limits.RATES["suggest"] == (60, 60)
    for _ in range(60):
        assert len(client.get("/api/suggest", params={"q": "Berlin"}).json()) == 1
    answer = client.get("/api/suggest", params={"q": "Berlin"})
    assert answer.status_code == 200 and answer.json() == []
    clock.now += 60
    assert len(client.get("/api/suggest", params={"q": "Berlin"}).json()) == 1


def test_limits_can_be_switched_off(client, clock, fake_places, monkeypatch):
    monkeypatch.setattr(limits, "RATE_LIMITS", False)
    for _ in range(20):
        assert client.get("/api/geocode", params={"q": "Berlin"}).status_code == 200


def test_health_and_busy_are_never_limited(client, monkeypatch):
    monkeypatch.setattr(limits, "allow", lambda address, kind: 5)
    assert client.get("/api/geocode", params={"q": "Berlin"}).status_code == 429
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/busy").status_code == 200


def test_limiter_counts_each_address_and_kind_alone():
    limiter = limits.RateLimiter({"a": (2, 60), "b": (1, 60)})
    limiter.clock = clock = Clock()
    assert [limiter.check("1.1.1.1", "a") for _ in range(3)] == [0, 0, 60]
    assert limiter.check("1.1.1.1", "b") == 0
    assert limiter.check("2.2.2.2", "a") == 0
    clock.now += 30
    assert limiter.check("1.1.1.1", "a") == 30
    clock.now += 30
    assert limiter.check("1.1.1.1", "a") == 0


def test_limiter_forgets_old_addresses():
    limiter = limits.RateLimiter({"a": (2, 60)}, max_addresses=3)
    limiter.clock = clock = Clock()
    for number in range(5):
        limiter.check(f"10.0.0.{number}", "a")
        limiter.check(f"10.0.0.{number}", "a")
    assert len(limiter) == 3
    assert limiter.check("10.0.0.0", "a") == 0  # the oldest was dropped, it starts again
    assert limiter.check("10.0.0.4", "a") == 60
    clock.now += 61
    limiter.check("10.0.0.9", "a")
    limiter.sweep()
    assert len(limiter) == 1


# ---------- client address ----------


@pytest.mark.parametrize("peer, forwarded, behind_proxy, expected", [
    ("127.0.0.1", "203.0.113.7", False, "127.0.0.1"),                # switch off: header ignored
    ("127.0.0.1", "203.0.113.7", True, "203.0.113.7"),               # on, peer is our proxy
    ("::1", "2001:db8::7", True, "2001:db8::7"),
    ("198.51.100.4", "203.0.113.7", True, "198.51.100.4"),           # on, but the peer is not our proxy
    ("127.0.0.1", "6.6.6.6, 10.1.1.1 , 203.0.113.9", True, "203.0.113.9"),  # the last entry counts
    ("127.0.0.1", "", True, "127.0.0.1"),                            # no header
    ("127.0.0.1", "not an address", True, "127.0.0.1"),              # garbage
    ("127.0.0.1", "203.0.113.7, <script>", True, "127.0.0.1"),
    ("127.0.0.1", ",,,", True, "127.0.0.1"),
    ("testclient", "203.0.113.7", True, "testclient"),
    ("", "203.0.113.7", True, ""),
])
def test_client_address(peer, forwarded, behind_proxy, expected):
    assert limits.client_address(peer, forwarded, behind_proxy) == expected


def test_visitors_behind_the_proxy_are_counted_apart(client, clock, monkeypatch):
    monkeypatch.setattr(limits, "BEHIND_PROXY", True)
    monkeypatch.setattr(limits, "RATES", {**limits.RATES, "geocode": (1, 60)})
    limits.limiter.rates = limits.RATES
    proxied = TestClient(main.app, client=("127.0.0.1", 50000))

    def search(address):
        return proxied.get("/api/geocode", headers={"X-Forwarded-For": f"9.9.9.9, {address}"}).status_code

    assert search("203.0.113.1") == 422
    assert search("203.0.113.2") == 422
    assert search("203.0.113.1") == 429
    # A peer that is not the proxy cannot pick its own address.
    assert client.get("/api/geocode", headers={"X-Forwarded-For": "203.0.113.3"}).status_code == 422
    assert client.get("/api/geocode", headers={"X-Forwarded-For": "203.0.113.4"}).status_code == 429


# ---------- caps ----------


def png_header(width: int, height: int) -> bytes:
    """A tiny valid PNG file that claims to be a very large picture."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"\x00" * 64)) + chunk(b"IEND", b"")


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
@pytest.mark.parametrize("size", [(12000, 11000), (40000, 40000)])
def test_oversized_picture_gets_no_preview_but_can_be_edited(client, size):
    """Over the cap, and far over it where Pillow itself calls it a decompression bomb."""
    assert limits.MAX_PIXELS == 120_000_000 == preview.Image.MAX_IMAGE_PIXELS
    body = upload(client, png_header(*size), "huge.png").json()
    assert body["format"] == "PNG" and body["info"]["width"] == size[0]
    answer = client.get(f"/api/preview/{body['id']}")
    assert answer.status_code == 404
    assert answer.json() == {"error": "No preview is available for this file."}
    assert client.post(f"/api/apply/{body['id']}", json={"fields": {"title": "big"}}).status_code == 200


def test_lowered_pixel_cap(client, images, monkeypatch):
    monkeypatch.setattr(limits, "MAX_PIXELS", 320 * 240 - 1)
    body = upload(client, images["JPEG"]).json()
    assert client.get(f"/api/preview/{body['id']}").status_code == 404
    monkeypatch.setattr(limits, "MAX_PIXELS", 320 * 240)
    assert client.get(f"/api/preview/{body['id']}").status_code == 200


def test_store_cap_refuses_an_upload_that_would_not_fit(client, images, monkeypatch):
    assert limits.MAX_STORE_BYTES == 2000 * 1024 * 1024
    monkeypatch.setattr(limits, "MAX_STORE_BYTES", len(images["JPEG"]) * 2)
    first = upload(client, images["JPEG"]).json()["id"]
    answer = upload(client, images["JPEG"])
    assert answer.status_code == 503
    assert answer.json() == FULL
    assert [path.name for path in store.ROOT.iterdir()] == [first]
    assert store.used_bytes() == len(images["JPEG"])
    store.remove(first)
    assert upload(client, images["JPEG"]).status_code == 200


def test_store_cap_while_streaming(client, images, monkeypatch):
    """Without a declared size the cap still stops the upload while it is read."""
    monkeypatch.setattr(limits, "MAX_STORE_BYTES", 1024)
    head = b'--xyz\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n\r\n'
    body = head + images["JPEG"] + b"\r\n--xyz--\r\n"

    def chunks():
        for start in range(0, len(body), 500):
            yield body[start:start + 500]

    answer = client.post(
        "/api/upload", content=chunks(), headers={"Content-Type": "multipart/form-data; boundary=xyz"}
    )
    assert "content-length" not in answer.request.headers
    assert answer.status_code == 503 and answer.json() == FULL
    assert list(store.ROOT.iterdir()) == []


def test_daily_lookup_cap(client, fake_places, monkeypatch):
    assert limits.MAX_LOOKUPS_PER_DAY == 5000
    monkeypatch.setattr(limits, "lookups", limits.DailyCap(3))
    day = [date(2026, 12, 15)]
    limits.lookups.today = lambda: day[0]

    def search(text):
        return client.get("/api/geocode", params={"q": text})

    assert search("Berlin").status_code == 200
    assert search("berlin").status_code == 200  # from the cache, not counted
    assert client.get("/api/reverse", params={"lat": 1, "lon": 2}).status_code == 200
    assert len(client.get("/api/suggest", params={"q": "Berl"}).json()) == 1
    assert fake_places == ["/search", "/reverse", "photon"]
    # Used up: Photon and Nominatim count together.
    for answer in (search("Hamburg"), client.get("/api/reverse", params={"lat": 3, "lon": 4})):
        assert answer.status_code == 503 and answer.json() == RESTING
    answer = client.get("/api/suggest", params={"q": "Hamb"})
    assert answer.status_code == 200 and answer.json() == []
    assert search("Berlin").status_code == 200  # cached answers still work
    assert len(fake_places) == 3
    day[0] = date(2026, 12, 16)
    assert search("Hamburg").status_code == 200
    assert len(fake_places) == 4
