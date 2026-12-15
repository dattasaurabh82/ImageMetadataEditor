"""Shared test helpers. All images are made here at test time, none are stored in the repo."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageCms

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import exif  # noqa: E402
import limits  # noqa: E402
import main  # noqa: E402  (also registers the HEIF opener through preview.py)
import store  # noqa: E402

# exiftool file type to (Pillow format name, upload file name).
FORMATS = {
    "JPEG": ("JPEG", "photo.jpg"),
    "PNG": ("PNG", "photo.png"),
    "WEBP": ("WEBP", "photo.webp"),
    "TIFF": ("TIFF", "photo.tif"),
    "HEIC": ("HEIF", "photo.heic"),
}
ORIENTATION = 6
MODIFY_DATE = "2020:01:02 03:04:05"


def make_image(file_type: str, size: tuple[int, int] = (320, 240)) -> bytes:
    """A small gradient picture with a color profile, an orientation and a modify date."""
    width, height = size
    image = Image.new("RGB", size)
    image.putdata([(x * 255 // width, y * 255 // height, (x + y) % 256) for y in range(height) for x in range(width)])
    tags = Image.Exif()
    tags[0x0112] = ORIENTATION
    tags[0x0132] = MODIFY_DATE
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    out = io.BytesIO()
    image.save(out, FORMATS[file_type][0], icc_profile=profile, exif=tags)
    return out.getvalue()


def read_tags(data: bytes, tmp_path: Path, name: str = "check.bin") -> dict:
    """Read every tag of a file with exiftool, numbers as numbers, keys with their group."""
    path = tmp_path / name
    path.write_bytes(data)
    result = subprocess.run(
        [exif.binary(), "-j", "-n", "-a", "-G1", str(path)], capture_output=True, timeout=30, check=True
    )
    return json.loads(result.stdout)[0]


def pixels(data: bytes) -> bytes:
    """The decoded picture data of a file, with its size in front."""
    with Image.open(io.BytesIO(data)) as image:
        return repr(image.size).encode() + image.convert("RGB").tobytes()


def upload(client: TestClient, data: bytes, name: str = "photo.jpg", last_modified: str = "1764580364000"):
    """Post a file to the upload route."""
    return client.post("/api/upload", files={"file": (name, data)}, data={"last_modified": last_modified})


@pytest.fixture
def client(monkeypatch, tmp_path_factory):
    """A test client with its own upload folder, so a running server is not disturbed."""
    monkeypatch.setattr(main, "PASSWORD", "")
    monkeypatch.setattr(store, "ROOT", tmp_path_factory.mktemp("uploads") / "image-metadata-editor")
    limits.reset()
    with TestClient(main.app) as test_client:
        yield test_client
    limits.reset()


@pytest.fixture(scope="session")
def images() -> dict[str, bytes]:
    """One generated picture per format."""
    return {file_type: make_image(file_type) for file_type in FORMATS}
