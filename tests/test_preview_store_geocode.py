"""Preview, upload store and place search. The place search never touches the network here."""

import io
import time

import pytest
from PIL import Image

import geocode
import preview
import store
from conftest import FORMATS, make_image, upload


# ---------- preview ----------


@pytest.mark.parametrize("file_type", FORMATS)
def test_preview_is_a_jpeg(client, images, file_type):
    body = upload(client, images[file_type], FORMATS[file_type][1]).json()
    answer = client.get(f"/api/preview/{body['id']}")
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(answer.content)) as image:
        assert image.format == "JPEG"
        assert sorted(image.size) == [240, 320]


@pytest.mark.parametrize("file_type", ["JPEG", "PNG", "WEBP", "TIFF"])
def test_preview_is_upright_and_scaled(client, file_type):
    """Orientation 6 means the stored picture lies on its side: 2400 x 1200 becomes 800 x 1600."""
    data = make_image(file_type, (2400, 1200))
    body = upload(client, data, FORMATS[file_type][1]).json()
    with Image.open(io.BytesIO(client.get(f"/api/preview/{body['id']}").content)) as image:
        assert image.size == (800, 1600)
        assert image.getexif().get(0x0112, 1) == 1


def test_no_preview_answers_404(client, images, monkeypatch):
    body = upload(client, images["JPEG"]).json()
    monkeypatch.setattr(preview, "make", lambda path, file_type: None)
    answer = client.get(f"/api/preview/{body['id']}")
    assert answer.status_code == 404
    assert answer.json() == {"error": "No preview is available for this file."}


def test_raw_without_embedded_preview_gives_none(tmp_path, monkeypatch):
    monkeypatch.setattr(preview.exif, "embedded_jpeg", lambda path: None)
    assert preview.make(tmp_path / "original.dng", "DNG") is None


def test_raw_preview_uses_the_embedded_jpeg(tmp_path, monkeypatch):
    out = io.BytesIO()
    Image.new("RGB", (400, 200), "red").save(out, "JPEG")
    monkeypatch.setattr(preview.exif, "embedded_jpeg", lambda path: out.getvalue())
    monkeypatch.setattr(preview.exif, "orientation", lambda path: 6)
    with Image.open(io.BytesIO(preview.make(tmp_path / "original.dng", "DNG"))) as image:
        assert image.size == (200, 400)


# ---------- store ----------


def test_upload_is_stored_under_a_random_id(client, images):
    body = upload(client, images["PNG"], "My Holiday.png").json()
    assert store.valid_id(body["id"])
    folder = store.ROOT / body["id"]
    assert [path.name for path in folder.iterdir()] == ["original.png"]
    assert (folder / "original.png").read_bytes() == images["PNG"]


def test_ids_are_checked_by_pattern():
    assert store.valid_id("0123456789abcdef0123456789abcdef")
    for bad in ("", "0" * 31, "0" * 33, "G" * 32, "../" * 10 + "ab", "0" * 31 + "\n"):
        assert not store.valid_id(bad)
        assert store.get(bad) is None


def test_old_uploads_are_deleted(client, images, monkeypatch):
    old = upload(client, images["JPEG"]).json()["id"]
    fresh = upload(client, images["JPEG"]).json()["id"]
    monkeypatch.setenv("IME_TTL_MINUTES", "30")
    store.get(old).last_used = time.monotonic() - 31 * 60
    assert store.cleanup() == 1
    assert not (store.ROOT / old).exists()
    assert (store.ROOT / fresh).is_dir()
    assert client.get(f"/api/preview/{old}").status_code == 404


def test_wipe_at_startup(client, images):
    upload_id = upload(client, images["JPEG"]).json()["id"]
    store.wipe()
    assert list(store.ROOT.iterdir()) == []
    assert store.get(upload_id) is None


# ---------- place search ----------


@pytest.fixture
def fake_nominatim(monkeypatch):
    """Replace the one function that talks to the network and count its calls."""
    calls = []
    answers = {
        "/search": [
            {"display_name": "Pankow, Berlin, Germany", "lat": "52.5693", "lon": "13.4010"},
            {"display_name": "broken entry"},
        ] + [{"display_name": f"Place {n}", "lat": "1", "lon": "2"} for n in range(6)],
        "/reverse": {
            "display_name": "long name",
            "address": {"suburb": "Pankow", "city": "Berlin", "state": "Berlin", "country": "Germany"},
        },
    }

    def fake_fetch(path, params):
        calls.append((path, params))
        return answers[path]

    monkeypatch.setattr(geocode, "fetch", fake_fetch)
    geocode._cache.clear()
    yield calls
    geocode._cache.clear()


def test_search_gives_up_to_five_places(client, fake_nominatim):
    answer = client.get("/api/geocode", params={"q": "  Pankow "})
    assert answer.status_code == 200
    places = answer.json()
    assert len(places) == 5
    assert places[0] == {"name": "Pankow, Berlin, Germany", "latitude": 52.5693, "longitude": 13.401}
    assert fake_nominatim[0][1]["q"] == "Pankow"


def test_search_is_cached(client, fake_nominatim):
    client.get("/api/geocode", params={"q": "Pankow"})
    client.get("/api/geocode", params={"q": "pankow"})
    assert len(fake_nominatim) == 1


def test_reverse_gives_a_short_name(client, fake_nominatim):
    answer = client.get("/api/reverse", params={"lat": 52.5586, "lon": 13.3893})
    assert answer.json() == {"name": "Pankow, Berlin, Germany"}


@pytest.mark.parametrize("params", [{}, {"q": "   "}, {"q": "x" * 201}])
def test_search_refuses_bad_text(client, fake_nominatim, params):
    answer = client.get("/api/geocode", params=params)
    assert answer.status_code == 422 and "error" in answer.json()
    assert fake_nominatim == []


@pytest.mark.parametrize("params", [{"lat": 91, "lon": 0}, {"lat": 0, "lon": 181}, {"lat": "x", "lon": 0}, {"lat": 1}])
def test_reverse_refuses_bad_positions(client, fake_nominatim, params):
    answer = client.get("/api/reverse", params=params)
    assert answer.status_code == 422 and "error" in answer.json()
    assert fake_nominatim == []


def test_unreachable_search_answers_502(client, monkeypatch):
    def failing_fetch(path, params):
        raise geocode.GeocodeError("certificate verify failed for /some/path")

    monkeypatch.setattr(geocode, "fetch", failing_fetch)
    geocode._cache.clear()
    for answer in (client.get("/api/geocode", params={"q": "Berlin"}), client.get("/api/reverse?lat=1&lon=2")):
        assert answer.status_code == 502
        assert answer.json() == {"error": "The place search is not reachable right now."}


def test_fetch_waits_between_requests_and_reports_failures(monkeypatch):
    """The real fetch with a fake urlopen: one request per second, errors become GeocodeError."""
    seen, sleeps = [], []

    def fake_urlopen(request, timeout, context):
        seen.append((request.full_url, request.get_header("User-agent"), timeout))
        raise OSError("no network in tests")

    monkeypatch.setattr(geocode.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(geocode.time, "sleep", sleeps.append)
    monkeypatch.setattr(geocode, "_last_request", 0.0)
    for _ in range(2):
        with pytest.raises(geocode.GeocodeError):
            geocode.fetch("/search", {"q": "Berlin"})
    assert seen[0][1] == "ImageMetadataEditor/0.1 (local tool)"
    assert seen[0][2] == 10
    assert seen[0][0].startswith("https://nominatim.openstreetmap.org/search?q=Berlin")
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 1.0
