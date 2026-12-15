"""The only module that runs exiftool. Reads tags, writes tags to a copy."""

import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("ime.exif")

TIMEOUT_SECONDS = 30
RAW_TYPES = {"DNG", "CR2", "CR3", "NEF", "ARW", "RAF", "ORF", "RW2"}
SUPPORTED_TYPES = {"JPEG", "PNG", "WEBP", "TIFF", "HEIC", "HEIF"} | RAW_TYPES

# Tags asked for in one read. A trailing # asks for the plain number.
READ_TAGS = [
    "-EXIF:DateTimeOriginal", "-XMP:DateTimeOriginal", "-EXIF:OffsetTimeOriginal",
    "-Composite:GPSLatitude#", "-Composite:GPSLongitude#", "-Composite:GPSAltitude#",
    "-XMP:GPSLatitude#", "-XMP:GPSLongitude#", "-XMP:GPSAltitude#",
    "-XMP-dc:Title", "-MWG:Description", "-MWG:Keywords", "-MWG:Creator", "-MWG:Copyright",
    "-Make", "-Model", "-LensModel",
    "-ImageWidth", "-ImageHeight", "-ICC_Profile:ProfileDescription", "-EXIF:ColorSpace",
    "-ExposureTime", "-FNumber", "-ISO", "-FocalLength", "-FocalLengthIn35mmFormat", "-Software",
]

# Field name to the tags it is written to (spec section 6).
TEXT_TAGS = {
    "title": ["XMP-dc:Title"],
    "description": ["MWG:Description"],
    "author": ["MWG:Creator"],
    "copyright": ["MWG:Copyright"],
    "make": ["Make"],
    "model": ["Model"],
    "lens": ["LensModel"],
    "offset": ["OffsetTimeOriginal", "OffsetTimeDigitized"],
}
DATE_TAGS = ["DateTimeOriginal", "CreateDate", "XMP:DateTimeOriginal"]
# Facts about the old position. They are removed when the location is changed.
STALE_GPS_TAGS = [
    "GPSTimeStamp", "GPSDateStamp", "GPSImgDirection", "GPSImgDirectionRef",
    "GPSDestBearing", "GPSDestBearingRef", "GPSSpeed", "GPSSpeedRef", "GPSHPositioningError",
]
TIFF_IFD0_TAGS = [
    "ImageDescription", "Make", "Model", "Software", "ModifyDate", "Artist", "Copyright",
    "HostComputer", "DocumentName", "PageName", "ProcessingSoftware", "Rating", "RatingPercent",
    "XPTitle", "XPComment", "XPAuthor", "XPKeywords", "XPSubject",
]


class ExifError(Exception):
    """exiftool failed. The message is for the server log only."""


def binary() -> str:
    """Path to exiftool, from IME_EXIFTOOL."""
    return os.environ.get("IME_EXIFTOOL", "exiftool")


def _run(args: list[str]) -> subprocess.CompletedProcess:
    """Run exiftool with an argument list. Never through a shell."""
    try:
        return subprocess.run(
            [binary(), *args], capture_output=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise ExifError(f"exiftool did not run: {err}") from err


def version() -> str | None:
    """exiftool version, or None when it cannot be run."""
    try:
        result = _run(["-ver"])
    except ExifError:
        return None
    return result.stdout.decode().strip() if result.returncode == 0 else None


@lru_cache(maxsize=1)
def _writable_extensions() -> frozenset[str]:
    """File extensions this exiftool can write, asked from exiftool itself."""
    lines = _run(["-listwf"]).stdout.decode().splitlines()[1:]
    return frozenset(" ".join(lines).split())


def _read_json(path: Path, tags: list[str]) -> dict:
    """Read tags as one JSON object with group names in the keys."""
    result = _run(["-j", "-G0", "-use", "MWG", *tags, str(path)])
    try:
        data = json.loads(result.stdout)[0]
    except (ValueError, IndexError, KeyError) as err:
        log.warning("exiftool read failed: %s", result.stderr.decode(errors="replace").strip())
        raise ExifError("exiftool gave no readable answer") from err
    return {key.rstrip("#"): value for key, value in data.items()}


def detect(path: Path) -> tuple[str, str] | None:
    """File type and extension as exiftool sees them. None for a type we do not support."""
    try:
        data = _read_json(path, ["-FileType", "-FileTypeExtension"])
    except ExifError:
        return None
    # exiftool calls a WebP with extra chunks "Extended WEBP". We keep the last word.
    file_type = str(data.get("File:FileType", "")).upper().split(" ")[-1]
    ext = str(data.get("File:FileTypeExtension", "")).lower()
    if file_type not in SUPPORTED_TYPES or not re.fullmatch(r"[a-z0-9]{1,5}", ext):
        return None
    return file_type, ext


def is_writable(ext: str) -> bool:
    """True when exiftool can write this kind of file."""
    return ext.upper() in _writable_extensions()


def can_strip_all(file_type: str, ext: str) -> bool:
    """Strip all is off for RAW files and for files that cannot be written."""
    return file_type not in RAW_TYPES and is_writable(ext)


def _get(data: dict, name: str, *groups: str):
    """Value of a tag. Looks in the given groups in order, or in any group."""
    for group in groups:
        if f"{group}:{name}" in data:
            return data[f"{group}:{name}"]
    if not groups:
        for key, value in data.items():
            if key.split(":")[-1] == name:
                return value
    return None


def _text(value) -> str | None:
    """A tag value as text. Lists are joined, empty becomes None."""
    if value is None:
        return None
    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)
    return str(value).strip() or None


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _split_date(value) -> tuple[str | None, str | None]:
    """Split an exiftool date into ISO date time and UTC offset."""
    match = re.match(r"(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2})(?::(\d{2}))?", str(value or ""))
    if not match:
        return None, None
    year, month, day, hour, minute, second = match.groups()
    offset = re.search(r"([+-]\d{2}:\d{2})$", str(value))
    taken = f"{year}-{month}-{day}T{hour}:{minute}:{second or '00'}"
    return taken, offset.group(1) if offset else None


def _exposure(data: dict) -> str | None:
    """Exposure in one line, for example 1/120 s, f/1.8, ISO 64."""
    parts = []
    if (time_value := _get(data, "ExposureTime")) is not None:
        parts.append(f"{time_value} s")
    if (f_number := _get(data, "FNumber")) is not None:
        parts.append(f"f/{f_number}")
    if (iso := _get(data, "ISO")) is not None:
        parts.append(f"ISO {iso}")
    return ", ".join(parts) or None


def read(path: Path, last_modified_ms: int | None = None) -> tuple[dict, dict]:
    """Read the editable fields and the read-only info of a file."""
    data = _read_json(path, READ_TAGS)
    taken, offset = _split_date(_get(data, "DateTimeOriginal", "EXIF"))
    xmp_taken, xmp_offset = _split_date(_get(data, "DateTimeOriginal", "XMP"))
    keywords = _get(data, "Keywords")
    if keywords is not None and not isinstance(keywords, list):
        keywords = [keywords]
    fields = {
        "taken": taken or xmp_taken,
        "offset": _text(_get(data, "OffsetTimeOriginal")) or offset or xmp_offset,
        "latitude": _number(_get(data, "GPSLatitude", "Composite", "XMP")),
        "longitude": _number(_get(data, "GPSLongitude", "Composite", "XMP")),
        "altitude": _number(_get(data, "GPSAltitude", "Composite", "XMP")),
        "title": _text(_get(data, "Title")),
        "description": _text(_get(data, "Description")),
        "keywords": [str(k) for k in keywords] if keywords else None,
        "author": _text(_get(data, "Creator")),
        "copyright": _text(_get(data, "Copyright")),
        "make": _text(_get(data, "Make")),
        "model": _text(_get(data, "Model")),
        "lens": _text(_get(data, "LensModel")),
    }
    modified = None
    if last_modified_ms is not None:
        try:
            stamp = datetime.fromtimestamp(last_modified_ms / 1000)
            modified = stamp.replace(microsecond=0).isoformat()
        except (OverflowError, OSError, ValueError):
            modified = None
    info = {
        "file_modified": modified,
        "size_bytes": path.stat().st_size,
        "width": _get(data, "ImageWidth"),
        "height": _get(data, "ImageHeight"),
        "color_profile": _text(_get(data, "ProfileDescription")) or _text(_get(data, "ColorSpace")),
        "exposure": _exposure(data),
        "focal_length": _text(_get(data, "FocalLengthIn35mmFormat")) or _text(_get(data, "FocalLength")),
        "software": _text(_get(data, "Software")),
    }
    return fields, info


def _strip_args(strip: str | None, file_type: str) -> list[str]:
    """Arguments for the remove actions (spec section 6, rules 3 and 4)."""
    if strip == "location":
        return ["-GPS:all=", "-XMP-exif:GPS*="]
    if strip == "all":
        # In a TIFF the first directory also holds the picture, so exiftool keeps it on -all=.
        # There we remove the personal tags in it by name.
        extra = [f"-IFD0:{tag}=" for tag in TIFF_IFD0_TAGS] if file_type == "TIFF" else []
        return ["-all=", *extra, "-tagsFromFile", "@", "-ICC_Profile", "-ColorSpaceTags", "-Orientation"]
    return []


def _field_args(changes: dict) -> list[str]:
    """One -TAG=value argument per tag. A value of None removes the tag."""
    args: list[str] = []
    for name, value in changes.items():
        if name == "taken":
            stamp = "" if value is None else value.replace("-", ":").replace("T", " ")
            args += [f"-{tag}={stamp}" for tag in DATE_TAGS]
        elif name in ("latitude", "longitude"):
            tag = "GPSLatitude" if name == "latitude" else "GPSLongitude"
            letters = "NS" if name == "latitude" else "EW"
            if value is None:
                args += [f"-{tag}=", f"-{tag}Ref="]
            else:
                args += [f"-{tag}={value}", f"-{tag}Ref={letters[0] if value >= 0 else letters[1]}"]
        elif name == "altitude":
            if value is None:
                args += ["-GPSAltitude=", "-GPSAltitudeRef="]
            else:
                args += [f"-GPSAltitude={abs(value)}", f"-GPSAltitudeRef#={0 if value >= 0 else 1}"]
        elif name == "keywords":
            args += [f"-MWG:Keywords={word}" for word in value or []] or ["-MWG:Keywords="]
        elif name in TEXT_TAGS:
            args += [f"-{tag}={'' if value is None else value}" for tag in TEXT_TAGS[name]]
    if "latitude" in changes or "longitude" in changes:
        args += [f"-GPS:{tag}=" for tag in STALE_GPS_TAGS]
    return args


def apply(original: Path, copy: Path, changes: dict, strip: str | None, file_type: str) -> None:
    """Copy the upload and write the changes to the copy. The upload itself is never touched."""
    if strip == "all" and file_type in RAW_TYPES:
        raise ExifError("strip all is refused for RAW files")
    shutil.copyfile(original, copy)
    args = _strip_args(strip, file_type) + _field_args(changes)
    if not args:
        return
    result = _run(["-use", "MWG", "-m", "-overwrite_original", *args, str(copy)])
    output = (result.stdout + result.stderr).decode(errors="replace").strip()
    if result.returncode != 0:
        log.warning("exiftool write failed: %s", output)
        raise ExifError("exiftool could not write the file")
    if output:
        log.info("exiftool: %s", output)


def orientation(path: Path) -> int:
    """EXIF orientation as a number from 1 to 8. 1 when the file has none."""
    try:
        value = _get(_read_json(path, ["-Orientation#"]), "Orientation")
        return int(value) if value is not None and 1 <= int(value) <= 8 else 1
    except (ExifError, TypeError, ValueError):
        return 1


def embedded_jpeg(path: Path) -> bytes | None:
    """The JPEG preview stored inside a RAW file, or None when there is none."""
    for tag in ("-PreviewImage", "-JpgFromRaw", "-ThumbnailImage"):
        try:
            result = _run(["-b", tag, str(path)])
        except ExifError:
            return None
        if result.returncode == 0 and result.stdout[:2] == b"\xff\xd8":
            return result.stdout
    return None
