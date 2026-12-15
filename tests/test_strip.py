"""Remove actions: location only, all, and that color profile and orientation survive."""

import subprocess

import pytest

import exif
from conftest import FORMATS, MODIFY_DATE, ORIENTATION, pixels, read_tags, upload

PLACE = {"latitude": 52.5586, "longitude": 13.3893, "altitude": 48.2, "title": "Keep me"}


def with_location(client, data: bytes, name: str, tmp_path) -> bytes:
    """The picture with a GPS position in EXIF and a second copy of it in XMP."""
    upload_id = upload(client, data, name).json()["id"]
    done = client.post(f"/api/apply/{upload_id}", json={"fields": PLACE})
    assert done.status_code == 200, done.text
    path = tmp_path / f"located_{name}"
    path.write_bytes(done.content)
    subprocess.run(
        [exif.binary(), "-overwrite_original", "-XMP:GPSLatitude=52.5586", "-XMP:GPSLongitude=13.3893", str(path)],
        capture_output=True, timeout=30, check=True,
    )
    return path.read_bytes()


def gps_keys(tags: dict) -> list[str]:
    return [key for key in tags if key.startswith("GPS:") or key.split(":")[-1].startswith("GPS")]


@pytest.mark.parametrize("file_type", FORMATS)
def test_strip_location(client, images, tmp_path, file_type):
    name = FORMATS[file_type][1]
    located = with_location(client, images[file_type], name, tmp_path)
    before = read_tags(located, tmp_path, f"before_{name}")
    assert "GPS:GPSLatitude" in before and "XMP-exif:GPSLatitude" in before

    body = upload(client, located, name).json()
    assert body["fields"]["latitude"] == pytest.approx(52.5586, abs=1e-6)
    done = client.post(f"/api/apply/{body['id']}", json={"strip": "location"})
    assert done.status_code == 200, done.text
    tags = read_tags(done.content, tmp_path, f"after_{name}")
    assert gps_keys(tags) == []
    assert tags["XMP-dc:Title"] == "Keep me"
    assert tags["IFD0:Orientation"] == ORIENTATION
    again = upload(client, done.content, name).json()["fields"]
    assert again["latitude"] is None and again["longitude"] is None and again["altitude"] is None


@pytest.mark.parametrize("file_type", FORMATS)
def test_strip_all_keeps_profile_and_orientation(client, images, tmp_path, file_type):
    name = FORMATS[file_type][1]
    located = with_location(client, images[file_type], name, tmp_path)
    profile_before = read_tags(located, tmp_path, f"before_{name}")["ICC_Profile:ProfileDescription"]

    body = upload(client, located, name).json()
    done = client.post(f"/api/apply/{body['id']}", json={"strip": "all"})
    assert done.status_code == 200, done.text
    tags = read_tags(done.content, tmp_path, f"after_{name}")
    assert gps_keys(tags) == []
    assert "XMP-dc:Title" not in tags
    assert MODIFY_DATE not in tags.values()
    assert tags["ICC_Profile:ProfileDescription"] == profile_before
    assert tags["IFD0:Orientation"] == ORIENTATION
    assert pixels(done.content) == pixels(images[file_type])


def test_strip_all_then_fields(client, images, tmp_path):
    """Fields sent together with strip all are written after the strip."""
    upload_id = upload(client, images["JPEG"]).json()["id"]
    done = client.post(f"/api/apply/{upload_id}", json={"strip": "all", "fields": {"title": "Only this"}})
    tags = read_tags(done.content, tmp_path, "out.jpg")
    assert tags["XMP-dc:Title"] == "Only this"
    assert tags["IFD0:Orientation"] == ORIENTATION


def test_strip_all_is_refused_for_raw(tmp_path):
    source = tmp_path / "original.dng"
    source.write_bytes(b"not used")
    with pytest.raises(exif.ExifError):
        exif.apply(source, tmp_path / "copy.dng", {}, "all", "DNG")
    assert not (tmp_path / "copy.dng").exists()
    assert exif.can_strip_all("DNG", "dng") is False
    assert exif.can_strip_all("JPEG", "jpg") is True
