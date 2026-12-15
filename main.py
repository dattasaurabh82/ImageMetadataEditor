"""Image Metadata Editor: FastAPI app, routes, startup checks."""

import asyncio
import base64
import hmac
import ipaddress
import logging
import math
import os
import re
import secrets
import shutil
import urllib.parse
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator
from starlette.background import BackgroundTask
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException, MultiPartParser

import exif
import geocode
import limits
import preview
import store

log = logging.getLogger("ime")

# Settings, all optional environment variables (spec section 9). The ones for running in public are in limits.py.
HOST = os.environ.get("IME_HOST", "127.0.0.1")
PORT = limits.env_int("IME_PORT", 8017)
PASSWORD = os.environ.get("IME_PASSWORD", "")
MAX_UPLOAD_BYTES = limits.env_int("IME_MAX_UPLOAD_MB", 200) * 1024 * 1024

STATIC_DIR = Path(__file__).parent / "static"
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
    "img-src 'self' data: blob: https://tile.openstreetmap.org; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)
HSTS = "max-age=31536000"
# Routes that answer without the password.
OPEN_PATHS = {"/api/health"}
SAFE_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# File name endings that mean the same type as the one exiftool found.
SAME_TYPE_ENDINGS = {"JPEG": {"jpg", "jpeg"}, "TIFF": {"tif", "tiff"}, "HEIC": {"heic", "heif"}}
TEXT_LIMITS = {
    "title": 500, "description": 5000, "author": 500, "copyright": 500,
    "make": 200, "model": 200, "lens": 200,
}
FIELD_WORDS = {"taken": "date taken", "offset": "timezone", "strip": "remove option"}
MAX_KEYWORDS = 100
MAX_KEYWORD_LENGTH = 100


class ApiError(Exception):
    """An error with a status code and one plain sentence for the person using the tool."""

    def __init__(self, status: int, message: str, headers: dict | None = None):
        self.status = status
        self.message = message
        self.headers = headers


def _store_full() -> ApiError:
    return ApiError(503, "The tool is full right now. Try again in a few minutes.")


def _lookups_used_up() -> ApiError:
    return ApiError(503, "The place search is resting until tomorrow.")


# ---------- request models ----------


def _clean_text(value: str, limit: int, what: str) -> str:
    """Trim a text value and check its length and characters."""
    value = value.strip()
    if any(ord(char) < 32 and char not in "\n\r\t" for char in value):
        raise ValueError(f"The {what} contains characters that cannot be saved.")
    if len(value) > limit:
        raise ValueError(f"The {what} is too long. The limit is {limit} characters.")
    return value


class Fields(BaseModel):
    """The editable fields. Only the ones sent are changed, null removes a field."""

    model_config = ConfigDict(extra="forbid")

    taken: str | None = None
    offset: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    altitude: float | None = None
    title: str | None = None
    description: str | None = None
    keywords: list[str] | None = None
    author: str | None = None
    copyright: str | None = None
    make: str | None = None
    model: str | None = None
    lens: str | None = None

    @field_validator("taken")
    @classmethod
    def _check_taken(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?", value):
            raise ValueError("The date taken is not a valid date and time.")
        try:
            return datetime.fromisoformat(value).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            raise ValueError("The date taken is not a valid date and time.") from None

    @field_validator("offset")
    @classmethod
    def _check_offset(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[+-](0\d|1[0-4]):(00|15|30|45)", value):
            raise ValueError("The timezone must look like +02:00.")
        return value

    @field_validator("latitude", "longitude", "altitude")
    @classmethod
    def _check_number(cls, value: float | None, info: ValidationInfo) -> float | None:
        low, high = {"latitude": (-90, 90), "longitude": (-180, 180)}.get(info.field_name, (-11000, 100000))
        if value is not None and not (math.isfinite(value) and low <= value <= high):
            raise ValueError(f"The {info.field_name} must be between {low} and {high}.")
        return value

    @field_validator("title", "description", "author", "copyright", "make", "model", "lens")
    @classmethod
    def _check_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        return _clean_text(value, TEXT_LIMITS[info.field_name], info.field_name)

    @field_validator("keywords")
    @classmethod
    def _check_keywords(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(value) > MAX_KEYWORDS:
            raise ValueError(f"There are too many keywords. The limit is {MAX_KEYWORDS}.")
        words = [_clean_text(word, MAX_KEYWORD_LENGTH, "keyword") for word in value]
        return list(dict.fromkeys(word for word in words if word))


class ApplyBody(BaseModel):
    """Body of POST /api/apply."""

    model_config = ConfigDict(extra="forbid")

    fields: Fields | None = None
    strip: Literal["location", "all"] | None = None


# ---------- app, startup, middleware ----------


def check_bind() -> None:
    """Refuse a non-loopback address when no password is set."""
    try:
        loopback = HOST == "localhost" or ipaddress.ip_address(HOST).is_loopback
    except ValueError:
        loopback = False
    if not loopback and not PASSWORD:
        raise RuntimeError("IME_HOST is not a loopback address. Set IME_PASSWORD to start the server.")


async def _cleanup_loop() -> None:
    """Delete old uploads and forget idle visitor addresses once a minute."""
    while True:
        await asyncio.sleep(60)
        await asyncio.to_thread(store.cleanup)
        limits.limiter.sweep()


@asynccontextmanager
async def lifespan(_: FastAPI):
    check_bind()
    if exif.version() is None:
        raise RuntimeError("exiftool was not found. Install it or set IME_EXIFTOOL.")
    store.wipe()
    task = asyncio.create_task(_cleanup_loop())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    store.wipe()


app = FastAPI(title="Image Metadata Editor", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def _error(status: int, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers=headers)


def _authorized(header: str) -> bool:
    """Check HTTP Basic Auth. Any user name, the password compared in constant time."""
    if not PASSWORD:
        return True
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        decoded = base64.b64decode(token.strip(), validate=True).decode("utf-8")
    except ValueError:
        return False
    _, colon, given = decoded.partition(":")
    return bool(colon) and hmac.compare_digest(given.encode(), PASSWORD.encode())


@app.middleware("http")
async def guard(request: Request, call_next):
    """Password check, safe headers on every answer, and a plain sentence for any crash."""
    if request.url.path not in OPEN_PATHS and not _authorized(request.headers.get("authorization", "")):
        response = _error(401, "A password is needed.", {"WWW-Authenticate": 'Basic realm="Image Metadata Editor"'})
    else:
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error on %s", request.url.path)
            response = _error(500, "Something went wrong on the server.")
    response.headers.update(SAFE_HEADERS)
    if limits.BEHIND_PROXY:
        response.headers["Strict-Transport-Security"] = HSTS
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ApiError)
async def _on_api_error(_: Request, err: ApiError):
    return _error(err.status, err.message, err.headers)


@app.exception_handler(limits.Busy)
async def _on_busy(_: Request, __: limits.Busy):
    return _error(503, "The tool is busy right now. Try again in a moment.", {"Retry-After": "10"})


@app.exception_handler(RequestValidationError)
async def _on_validation_error(_: Request, err: RequestValidationError):
    first = err.errors()[0] if err.errors() else {}
    name = next((part for part in reversed(first.get("loc", ())) if isinstance(part, str)), "")
    if first.get("type") == "value_error" and first.get("ctx", {}).get("error"):
        message = str(first["ctx"]["error"])
    elif name in Fields.model_fields or name == "strip":
        message = f"The value for {FIELD_WORDS.get(name, name)} is not valid."
    else:
        message = "The request is not valid."
    return _error(422, message)


@app.exception_handler(StarletteHTTPException)
async def _on_http_error(_: Request, err: StarletteHTTPException):
    messages = {404: "This page was not found.", 405: "This action is not allowed here."}
    return _error(err.status_code, messages.get(err.status_code, "The request could not be handled."))


# ---------- helpers ----------


def _clean_name(name: str) -> str:
    """The user's file name without folders and control characters."""
    # Browsers send a double quote in a file name as %22.
    name = re.split(r"[/\\]", (name or "").replace("%22", '"'))[-1]
    name = "".join(char for char in name if char.isprintable()).strip()
    return name[:200] or "image"


def _download_name(upload: store.Upload) -> str:
    """<original stem>_edited.<ext>. The ending follows the real file type."""
    path = Path(upload.filename)
    ending = path.suffix[1:]
    same = SAME_TYPE_ENDINGS.get(upload.file_type, set()) | {upload.ext}
    if ending.lower() not in same:
        ending = upload.ext
    return f"{path.stem or 'image'}_edited.{ending}"


def _content_disposition(name: str) -> str:
    """Attachment header with a plain ASCII name and an RFC 5987 name for other characters."""
    plain = re.sub(r"[^A-Za-z0-9._ -]", "_", name)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"


def _find(upload_id: str) -> store.Upload:
    """The upload for an id, or a plain error."""
    if not store.valid_id(upload_id):
        raise ApiError(400, "This image id is not valid.")
    upload = store.get(upload_id)
    if upload is None:
        raise ApiError(404, "This image is no longer on the server. Please open it again.")
    return upload


def _address(request: Request) -> str:
    """The visitor's address, see limits.client_address."""
    peer = request.client.host if request.client else ""
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    return limits.client_address(peer, forwarded, limits.BEHIND_PROXY)


def _over_limit(request: Request, kind: str) -> ApiError | None:
    """Count one action for this visitor. An error to raise when the address is over its limit."""
    wait = limits.allow(_address(request), kind)
    if not wait:
        return None
    minutes = max(1, math.ceil(wait / 60))
    unit = "minute" if minutes == 1 else "minutes"
    message = f"Too many requests from your address. Try again in about {minutes} {unit}."
    return ApiError(429, message, {"Retry-After": str(wait)})


def _limit(request: Request, kind: str) -> None:
    """Refuse the action when this visitor's address is over its limit."""
    if err := _over_limit(request, kind):
        raise err


def _heavy(work, *args):
    """Run heavy work in a slot of the job queue."""
    with limits.jobs.slot():
        return work(*args)


async def _read_form(request: Request):
    """Read the multipart form. The size limit and the store cap are enforced while the body streams in."""
    too_large = ApiError(413, f"This file is too large. The limit is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise ApiError(400, "No file was sent.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise too_large
    room = limits.MAX_STORE_BYTES - await run_in_threadpool(store.used_bytes)
    if room <= 0 or (declared.isdigit() and int(declared) > room):
        raise _store_full()

    async def body():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                raise too_large
            if total > room:
                raise _store_full()
            yield chunk

    try:
        return await MultiPartParser(request.headers, body(), max_files=1, max_fields=4).parse()
    except MultiPartException:
        raise ApiError(400, "The upload could not be read.") from None


def _ingest(source, filename: str, last_modified: str) -> dict:
    """Store the upload, find its real type, read its metadata."""
    upload = store.create()
    try:
        incoming = upload.folder / "incoming"
        with incoming.open("wb") as target:
            shutil.copyfileobj(source, target)
        if incoming.stat().st_size == 0:
            raise ApiError(400, "This file is empty.")
        # Uploads that streamed in side by side can pass the first check together.
        if store.used_bytes() > limits.MAX_STORE_BYTES:
            raise _store_full()
        found = exif.detect(incoming)
        if found is None:
            raise ApiError(415, "This file type is not supported.")
        upload.file_type, upload.ext = found
        upload.filename = _clean_name(filename)
        upload.last_modified_ms = int(last_modified) if re.fullmatch(r"\d{1,15}", last_modified) else None
        incoming.rename(upload.original)
        fields, info = exif.read(upload.original, upload.last_modified_ms)
    except ApiError:
        store.remove(upload.id)
        raise
    except Exception:
        log.exception("upload %s could not be read", upload.id)
        store.remove(upload.id)
        raise ApiError(400, "This file could not be read.") from None
    writable = exif.is_writable(upload.ext)
    return {
        "id": upload.id,
        "filename": upload.filename,
        "format": upload.file_type,
        "writable": writable,
        "can_strip_all": exif.can_strip_all(upload.file_type, upload.ext),
        "fields": fields,
        "info": info,
    }


# ---------- routes ----------


@app.post("/api/upload")
async def upload_image(request: Request):
    _limit(request, "upload")
    if limits.jobs.full():
        # No point in taking the whole file when the line is full already.
        raise limits.Busy
    form = await _read_form(request)
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ApiError(400, "No file was sent.")
        last_modified = form.get("last_modified")
        last_modified = last_modified.strip() if isinstance(last_modified, str) else ""
        return await run_in_threadpool(_heavy, _ingest, file.file, file.filename or "", last_modified)
    finally:
        await form.close()


@app.get("/api/preview/{upload_id}")
def get_preview(upload_id: str, request: Request):
    _limit(request, "preview")
    upload = _find(upload_id)
    cached = upload.folder / "preview.jpg"
    if not cached.is_file():
        data = _heavy(preview.make, upload.original, upload.file_type)
        if data is None:
            raise ApiError(404, "No preview is available for this file.")
        cached.write_bytes(data)
    return Response(cached.read_bytes(), media_type="image/jpeg")


@app.post("/api/apply/{upload_id}")
def apply_changes(upload_id: str, body: ApplyBody, request: Request):
    _limit(request, "apply")
    upload = _find(upload_id)
    changes = body.fields.model_dump(include=body.fields.model_fields_set) if body.fields else {}
    if (changes or body.strip) and not exif.is_writable(upload.ext):
        raise ApiError(400, "This file type cannot be edited.")
    if body.strip == "all" and not exif.can_strip_all(upload.file_type, upload.ext):
        raise ApiError(400, "Remove all is not available for RAW files.")
    # Every apply starts again from the untouched upload.
    copy = upload.folder / f"edited-{secrets.token_hex(8)}.{upload.ext}"
    try:
        _heavy(exif.apply, upload.original, copy, changes, body.strip, upload.file_type)
    except exif.ExifError:
        copy.unlink(missing_ok=True)
        raise ApiError(500, "The changes could not be saved to this file.") from None
    return FileResponse(
        copy,
        media_type="application/octet-stream",
        headers={"Content-Disposition": _content_disposition(_download_name(upload))},
        background=BackgroundTask(copy.unlink, missing_ok=True),
    )


@app.get("/api/geocode")
def geocode_search(request: Request, q: str = ""):
    _limit(request, "geocode")
    query = q.strip()
    if not query:
        raise ApiError(422, "Type a place to search for.")
    if len(query) > 200:
        raise ApiError(422, "The search text is too long.")
    try:
        return geocode.search(query)
    except geocode.LookupsUsedUp:
        raise _lookups_used_up() from None
    except geocode.GeocodeError:
        raise ApiError(502, "The place search is not reachable right now.") from None


@app.get("/api/suggest")
def geocode_suggest(request: Request, q: str = ""):
    """Places while typing. Typing must not show errors: an unreachable service, a visitor over
    the limit and a used up daily cap all give an empty list."""
    query = q.strip()
    if len(query) < 3 or len(query) > 200 or _over_limit(request, "suggest"):
        return []
    try:
        return geocode.suggest(query)
    except geocode.GeocodeError:
        return []


@app.get("/api/reverse")
def geocode_reverse(request: Request, lat: float, lon: float):
    _limit(request, "reverse")
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ApiError(422, "The position is not valid.")
    try:
        return {"name": geocode.reverse(lat, lon)}
    except geocode.LookupsUsedUp:
        raise _lookups_used_up() from None
    except geocode.GeocodeError:
        raise ApiError(502, "The place search is not reachable right now.") from None


# Pages a search engine should know. The legal page is left out on purpose.
SITEMAP_PAGES = [
    "",
    "change-photo-date.html",
    "remove-photo-location.html",
    "add-photo-location.html",
    "edit-heic-metadata.html",
]


def _site_root(request: Request) -> str:
    """The address the visitor used, so the same code works on any host."""
    scheme = "https" if limits.BEHIND_PROXY else request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    host = host if re.fullmatch(r"[A-Za-z0-9.\-:\[\]]{1,255}", host) else request.url.netloc
    return f"{scheme}://{host}/"


@app.get("/robots.txt")
def robots(request: Request):
    lines = ["User-agent: *", "Allow: /", "Disallow: /api/", f"Sitemap: {_site_root(request)}sitemap.xml", ""]
    return Response("\n".join(lines), media_type="text/plain")


@app.get("/sitemap.xml")
def sitemap(request: Request):
    root = _site_root(request)
    urls = "".join(f"<url><loc>{root}{page}</loc></url>" for page in SITEMAP_PAGES)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return Response(xml, media_type="application/xml")


@app.get("/api/health")
def health():
    found = exif.version()
    return JSONResponse({"ok": found is not None, "exiftool": found}, status_code=200 if found else 503)


@app.get("/api/busy")
async def busy():
    """How many heavy requests wait in line right now. Never waits itself."""
    return {"waiting": limits.jobs.waiting}


if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


def main() -> None:
    """Start the server on IME_HOST and IME_PORT."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        check_bind()
    except RuntimeError as err:
        raise SystemExit(str(err)) from None
    uvicorn.run(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
