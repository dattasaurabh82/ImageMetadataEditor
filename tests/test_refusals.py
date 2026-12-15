"""Refusals and security rules: wrong type, too large, bad id, bad values, password, headers."""

import io

import pytest
from PIL import Image

import limits
import main
import store
from conftest import upload


def is_plain_error(answer) -> bool:
    """True when the body is exactly one plain sentence under the key error."""
    body = answer.json()
    return list(body) == ["error"] and isinstance(body["error"], str) and "/" not in body["error"]


def test_wrong_type_is_refused(client):
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "GIF")
    answer = upload(client, out.getvalue(), "animation.gif")
    assert answer.status_code == 415
    assert answer.json() == {"error": "This file type is not supported."}


def test_text_file_renamed_to_jpg_is_refused(client):
    answer = upload(client, b"just some words, not a picture\n" * 20, "holiday.jpg")
    assert answer.status_code == 415
    assert is_plain_error(answer)
    assert list(store.ROOT.iterdir()) == []


def test_empty_and_missing_file(client):
    assert upload(client, b"", "empty.jpg").status_code == 400
    answer = client.post("/api/upload", data={"last_modified": "1"})
    assert answer.status_code == 400 and is_plain_error(answer)


def test_too_large_by_declared_size(client, images, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)
    answer = upload(client, images["JPEG"])
    assert answer.status_code == 413
    assert is_plain_error(answer)


def test_too_large_while_streaming(client, images, monkeypatch):
    """Without a declared size the limit still stops the upload while it is read."""
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)
    head = b'--xyz\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n\r\n'
    body = head + images["JPEG"] + b"\r\n--xyz--\r\n"

    def chunks():
        for start in range(0, len(body), 500):
            yield body[start:start + 500]

    answer = client.post(
        "/api/upload", content=chunks(), headers={"Content-Type": "multipart/form-data; boundary=xyz"}
    )
    assert "content-length" not in answer.request.headers
    assert answer.status_code == 413
    assert list(store.ROOT.iterdir()) == []


@pytest.mark.parametrize("bad_id", ["abc", "g" * 32, "A" * 32, "0" * 31, "0" * 33, "0" * 31 + "%0A"])
def test_bad_id_is_refused(client, bad_id):
    for answer in (client.get(f"/api/preview/{bad_id}"), client.post(f"/api/apply/{bad_id}", json={})):
        assert answer.status_code in (400, 404)
        assert is_plain_error(answer)


def test_unknown_id_is_not_found(client):
    assert client.get(f"/api/preview/{'0' * 32}").status_code == 404
    assert client.post(f"/api/apply/{'0' * 32}", json={}).status_code == 404


@pytest.mark.parametrize("fields", [
    {"latitude": 90.01},
    {"latitude": -91},
    {"longitude": 180.5},
    {"longitude": "east"},
    {"altitude": 1e9},
    {"taken": "2026-13-40T25:00:00"},
    {"taken": "yesterday"},
    {"offset": "+2"},
    {"offset": "+15:00"},
    {"title": "x" * 501},
    {"title": "bad\x00byte"},
    {"keywords": ["k"] * 101},
    {"keywords": "not a list"},
    {"unknown_field": 1},
])
def test_bad_values_are_refused(client, images, fields):
    upload_id = upload(client, images["JPEG"]).json()["id"]
    answer = client.post(f"/api/apply/{upload_id}", json={"fields": fields})
    assert answer.status_code == 422
    assert is_plain_error(answer)


def test_bad_strip_and_bad_body(client, images):
    upload_id = upload(client, images["JPEG"]).json()["id"]
    assert client.post(f"/api/apply/{upload_id}", json={"strip": "everything"}).status_code == 422
    answer = client.post(f"/api/apply/{upload_id}", content=b"{not json", headers={"Content-Type": "application/json"})
    assert answer.status_code == 422 and is_plain_error(answer)


def test_values_cannot_become_exiftool_options(client, images, tmp_path):
    """A value is always one -TAG=value argument, whatever it starts with."""
    from conftest import read_tags

    upload_id = upload(client, images["JPEG"]).json()["id"]
    tricky = {"title": "-all= -o /tmp/x", "author": "<=/etc/passwd", "keywords": ["-Make=evil", "a; rm -rf ~"]}
    tags = read_tags(client.post(f"/api/apply/{upload_id}", json={"fields": tricky}).content, tmp_path, "out.jpg")
    assert tags["XMP-dc:Title"] == tricky["title"]
    assert tags["XMP-dc:Creator"] == tricky["author"]
    assert tags["XMP-dc:Subject"] == tricky["keywords"]
    assert "IFD0:Make" not in tags


def test_errors_and_pages_carry_safe_headers(client, images):
    for answer in (client.get("/api/health"), client.get("/api/preview/nope"), upload(client, images["JPEG"])):
        assert answer.headers["content-security-policy"] == main.CSP
        assert answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["x-frame-options"] == "DENY"
        assert answer.headers["cache-control"] == "no-store"
        assert "strict-transport-security" not in answer.headers


def test_csp_is_the_agreed_text():
    assert main.CSP == (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
        "img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )


def test_https_only_header_behind_a_proxy(client, monkeypatch):
    monkeypatch.setattr(limits, "BEHIND_PROXY", True)
    for answer in (client.get("/api/busy"), client.get("/api/preview/nope")):
        assert answer.headers["strict-transport-security"] == "max-age=31536000"


def test_health(client):
    body = client.get("/api/health").json()
    assert body["ok"] is True
    assert body["exiftool"][0].isdigit()


def test_unknown_api_route_answers_json(client):
    answer = client.get("/api/nothing-here")
    assert answer.status_code == 404 and is_plain_error(answer)


def test_password(client, monkeypatch):
    monkeypatch.setattr(main, "PASSWORD", "s3cret pass")
    denied = client.get("/api/busy")
    assert denied.status_code == 401
    assert denied.headers["www-authenticate"].startswith("Basic")
    assert is_plain_error(denied)
    assert denied.headers["content-security-policy"] == main.CSP
    assert client.get("/api/busy", auth=("anyone", "wrong")).status_code == 401
    assert client.get("/api/busy", headers={"Authorization": "Basic !!!"}).status_code == 401
    assert client.get("/api/busy", auth=("anyone", "s3cret pass")).status_code == 200
    assert client.get("/api/busy", auth=("", "s3cret pass")).status_code == 200
    assert client.get("/").status_code == 401
    assert client.get(f"/api/preview/{'0' * 32}").status_code == 401


def test_health_answers_without_the_password(client, monkeypatch):
    monkeypatch.setattr(main, "PASSWORD", "s3cret pass")
    answer = client.get("/api/health")
    assert answer.status_code == 200
    assert sorted(answer.json()) == ["exiftool", "ok"]


def test_open_address_needs_a_password(monkeypatch):
    monkeypatch.setattr(main, "PASSWORD", "")
    for host in ("0.0.0.0", "192.168.1.20", "::", "example.org"):
        monkeypatch.setattr(main, "HOST", host)
        with pytest.raises(RuntimeError):
            main.check_bind()
    for host in ("127.0.0.1", "localhost", "::1"):
        monkeypatch.setattr(main, "HOST", host)
        main.check_bind()
    monkeypatch.setattr(main, "HOST", "0.0.0.0")
    monkeypatch.setattr(main, "PASSWORD", "set")
    main.check_bind()
