"""Suggestions while typing, and cleanup of old GPS facts when the location changes."""

import subprocess

import pytest

import exif
import geocode
from conftest import read_tags, upload

OLD_FACTS = ["GPSImgDirection", "GPSImgDirectionRef", "GPSDateStamp", "GPSTimeStamp"]


@pytest.fixture
def fake_photon(monkeypatch):
    """Replace the Photon request. No network in tests."""
    calls = []
    place = {
        "properties": {"name": "Pankow", "city": "Berlin", "country": "Germany"},
        "geometry": {"coordinates": [13.401, 52.5693]},
    }
    nameless = {"properties": {}, "geometry": {"coordinates": [1, 2]}}

    def fake_fetch(params):
        calls.append(params)
        return {"features": [place, place, nameless]}

    monkeypatch.setattr(geocode, "fetch_photon", fake_fetch)
    geocode._cache.clear()
    yield calls
    geocode._cache.clear()


def test_suggest_gives_places_while_typing(client, fake_photon):
    answer = client.get("/api/suggest", params={"q": " Pank "})
    assert answer.status_code == 200
    assert answer.json() == [{"name": "Pankow, Berlin, Germany", "latitude": 52.5693, "longitude": 13.401}]
    assert fake_photon[0]["q"] == "Pank"


def test_suggest_is_cached_and_skips_short_text(client, fake_photon):
    client.get("/api/suggest", params={"q": "Pank"})
    client.get("/api/suggest", params={"q": "pank"})
    assert len(fake_photon) == 1
    assert client.get("/api/suggest", params={"q": "Pa"}).json() == []
    assert len(fake_photon) == 1


def test_suggest_is_quiet_when_unreachable(client, monkeypatch):
    def failing_fetch(params):
        raise geocode.GeocodeError("no network")

    monkeypatch.setattr(geocode, "fetch_photon", failing_fetch)
    geocode._cache.clear()
    answer = client.get("/api/suggest", params={"q": "Berlin"})
    assert answer.status_code == 200 and answer.json() == []


def test_new_location_clears_old_gps_time_and_direction(client, images, tmp_path):
    source = tmp_path / "with_gps.jpg"
    source.write_bytes(images["JPEG"])
    subprocess.run(
        [
            exif.binary(), "-overwrite_original",
            "-GPSLatitude=10", "-GPSLatitudeRef=N", "-GPSLongitude=20", "-GPSLongitudeRef=E",
            "-GPSImgDirection=123", "-GPSImgDirectionRef=T",
            "-GPSDateStamp=2020:01:02", "-GPSTimeStamp=03:04:05",
            str(source),
        ],
        check=True, capture_output=True,
    )
    body = upload(client, source.read_bytes(), "with_gps.jpg").json()

    kept = client.post(f"/api/apply/{body['id']}", json={"fields": {"title": "Same place"}})
    tags = read_tags(kept.content, tmp_path, "kept.jpg")
    for name in OLD_FACTS:
        assert f"GPS:{name}" in tags

    moved = client.post(f"/api/apply/{body['id']}", json={"fields": {"latitude": 48.7758, "longitude": 9.1829}})
    assert moved.status_code == 200, moved.text
    tags = read_tags(moved.content, tmp_path, "moved.jpg")
    assert tags["GPS:GPSLatitude"] == pytest.approx(48.7758, abs=1e-6)
    assert tags["GPS:GPSLongitude"] == pytest.approx(9.1829, abs=1e-6)
    for name in OLD_FACTS:
        assert f"GPS:{name}" not in tags
