"""Optional round trip on the real files in samples/. Skipped when the folder is empty.

The files are only read. Everything is written to the test's temp folder.
"""

from pathlib import Path

import pytest

from conftest import pixels, read_tags, upload

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
FILES = sorted(path for path in SAMPLES.glob("*") if path.is_file() and not path.name.startswith("."))

pytestmark = pytest.mark.skipif(not FILES, reason="no files in samples/")

CHANGES = {
    "taken": "2025-03-04T05:06:07",
    "offset": "-05:00",
    "latitude": 48.7758,
    "longitude": 9.1829,
    "title": "Sample title",
    "keywords": ["sample", "round trip"],
}


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_sample_round_trip(client, tmp_path, path):
    data = path.read_bytes()
    stamp = path.stat().st_mtime_ns
    answer = upload(client, data, path.name)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert client.get(f"/api/preview/{body['id']}").status_code == 200
    if not body["writable"]:
        pytest.skip("exiftool cannot write this type")

    done = client.post(f"/api/apply/{body['id']}", json={"fields": CHANGES})
    assert done.status_code == 200, done.text
    tags = read_tags(done.content, tmp_path, f"out{path.suffix}")
    assert tags["ExifIFD:DateTimeOriginal"] == "2025:03:04 05:06:07"
    assert tags["ExifIFD:OffsetTimeOriginal"] == "-05:00"
    assert tags["GPS:GPSLatitude"] == pytest.approx(48.7758, abs=1e-6)
    assert tags["GPS:GPSLatitudeRef"] == "N"
    assert tags["GPS:GPSLongitude"] == pytest.approx(9.1829, abs=1e-6)
    assert tags["GPS:GPSLongitudeRef"] == "E"
    assert tags["XMP-dc:Title"] == "Sample title"
    assert tags["XMP-dc:Subject"] == ["sample", "round trip"]
    if body["format"] in ("JPEG", "PNG", "WEBP", "TIFF", "HEIC", "HEIF"):
        assert pixels(done.content) == pixels(data)

    # The sample itself is unchanged.
    assert path.read_bytes() == data
    assert path.stat().st_mtime_ns == stamp
