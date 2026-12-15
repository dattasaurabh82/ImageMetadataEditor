"""Round trip per format: upload, apply every field, read the download back with exiftool."""

import pytest

from conftest import FORMATS, MODIFY_DATE, pixels, read_tags, upload

EVERY_FIELD = {
    "taken": "2026-07-14T18:32:10",
    "offset": "+02:00",
    "latitude": -33.8568,
    "longitude": -151.2153,
    "altitude": -12.5,
    "title": "Harbour at dusk",
    "description": "Two lines\nof text, with ümlaut",
    "keywords": ["berlin", "summer", "2026"],
    "author": "Test Person",
    "copyright": "2026 Test Person",
    "make": "TestMake",
    "model": "TestModel 1",
    "lens": "Test Lens 24mm f/1.8",
}


def apply(client, upload_id: str, fields: dict | None = None, strip: str | None = None):
    return client.post(f"/api/apply/{upload_id}", json={"fields": fields or {}, "strip": strip})


@pytest.mark.parametrize("file_type", FORMATS)
def test_every_field_round_trip(client, images, tmp_path, file_type):
    name = FORMATS[file_type][1]
    answer = upload(client, images[file_type], name)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["format"] == file_type
    assert body["writable"] is True
    assert body["can_strip_all"] is True
    assert body["filename"] == name
    assert body["fields"]["title"] is None
    assert body["info"]["width"] == 320 and body["info"]["height"] == 240
    assert body["info"]["size_bytes"] == len(images[file_type])
    assert body["info"]["file_modified"] is not None

    done = apply(client, body["id"], EVERY_FIELD)
    assert done.status_code == 200, done.text
    stem, ext = name.rsplit(".", 1)
    assert f'filename="{stem}_edited.{ext}"' in done.headers["content-disposition"]

    tags = read_tags(done.content, tmp_path, f"out.{ext}")
    assert tags["ExifIFD:DateTimeOriginal"] == "2026:07:14 18:32:10"
    assert tags["ExifIFD:CreateDate"] == "2026:07:14 18:32:10"
    assert str(tags["XMP-exif:DateTimeOriginal"]).startswith("2026:07:14 18:32:10")
    assert tags["ExifIFD:OffsetTimeOriginal"] == "+02:00"
    assert tags["ExifIFD:OffsetTimeDigitized"] == "+02:00"
    assert tags["GPS:GPSLatitude"] == pytest.approx(33.8568, abs=1e-6)
    assert tags["GPS:GPSLatitudeRef"] == "S"
    assert tags["GPS:GPSLongitude"] == pytest.approx(151.2153, abs=1e-6)
    assert tags["GPS:GPSLongitudeRef"] == "W"
    assert tags["GPS:GPSAltitude"] == pytest.approx(12.5)
    assert tags["GPS:GPSAltitudeRef"] == 1
    assert tags["XMP-dc:Title"] == EVERY_FIELD["title"]
    assert tags["XMP-dc:Description"] == EVERY_FIELD["description"]
    assert tags["IFD0:ImageDescription"] == EVERY_FIELD["description"]
    assert [str(word) for word in tags["XMP-dc:Subject"]] == EVERY_FIELD["keywords"]
    assert tags["XMP-dc:Creator"] == EVERY_FIELD["author"]
    assert tags["IFD0:Artist"] == EVERY_FIELD["author"]
    assert tags["XMP-dc:Rights"] == EVERY_FIELD["copyright"]
    assert tags["IFD0:Copyright"] == EVERY_FIELD["copyright"]
    assert tags["IFD0:Make"] == "TestMake"
    assert tags["IFD0:Model"] == "TestModel 1"
    assert tags["ExifIFD:LensModel"] == EVERY_FIELD["lens"]
    assert tags["IFD0:ModifyDate"] == MODIFY_DATE

    # The tool reads its own output back as the same values.
    again = upload(client, done.content, name).json()
    for key, value in EVERY_FIELD.items():
        if isinstance(value, float):
            assert again["fields"][key] == pytest.approx(value, abs=1e-6), key
        else:
            assert again["fields"][key] == value, key


@pytest.mark.parametrize("file_type", FORMATS)
def test_pixels_untouched(client, images, file_type):
    body = upload(client, images[file_type], FORMATS[file_type][1]).json()
    done = apply(client, body["id"], EVERY_FIELD)
    assert done.status_code == 200
    assert done.content != images[file_type]
    assert pixels(done.content) == pixels(images[file_type])


def test_null_removes_a_field(client, images, tmp_path):
    first = apply(client, upload(client, images["JPEG"]).json()["id"], EVERY_FIELD)
    body = upload(client, first.content).json()
    assert body["fields"]["title"] == EVERY_FIELD["title"]
    cleared = {"title": None, "taken": None, "latitude": None, "longitude": None, "keywords": None, "author": None}
    tags = read_tags(apply(client, body["id"], cleared).content, tmp_path, "out.jpg")
    for key in ("XMP-dc:Title", "ExifIFD:DateTimeOriginal", "ExifIFD:CreateDate", "XMP-exif:DateTimeOriginal",
                "GPS:GPSLatitude", "GPS:GPSLatitudeRef", "GPS:GPSLongitude", "GPS:GPSLongitudeRef",
                "XMP-dc:Subject", "XMP-dc:Creator", "IFD0:Artist"):
        assert key not in tags, key
    assert tags["XMP-dc:Description"] == EVERY_FIELD["description"]
    assert tags["GPS:GPSAltitude"] == pytest.approx(12.5)


def test_every_apply_starts_from_the_upload(client, images, tmp_path):
    upload_id = upload(client, images["JPEG"]).json()["id"]
    first = read_tags(apply(client, upload_id, {"title": "First"}).content, tmp_path, "a.jpg")
    second = read_tags(apply(client, upload_id, {"author": "Second"}).content, tmp_path, "b.jpg")
    assert first["XMP-dc:Title"] == "First"
    assert "XMP-dc:Title" not in second
    assert second["XMP-dc:Creator"] == "Second"
    # The stored upload still answers with its first state.
    untouched = apply(client, upload_id)
    assert untouched.content == images["JPEG"]


def test_download_name_is_cleaned(client, images):
    body = upload(client, images["JPEG"], 'Sommer "über" Köln.JPG').json()
    header = apply(client, body["id"], {"title": "x"}).headers["content-disposition"]
    assert header.startswith('attachment; filename="Sommer __ber_ K_ln_edited.JPG"')
    assert "filename*=UTF-8''Sommer%20%22%C3%BCber%22%20K%C3%B6ln_edited.JPG" in header


def test_download_ending_follows_the_real_type(client, images):
    body = upload(client, images["PNG"], "really_a_png.jpg").json()
    assert body["format"] == "PNG"
    header = apply(client, body["id"], {"title": "x"}).headers["content-disposition"]
    assert 'filename="really_a_png_edited.png"' in header
