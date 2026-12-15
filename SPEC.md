# Image Metadata Editor: Spec

We build a small local web tool: drop one image, see its metadata the way Finder's Get Info shows it, change a few fields with friendly controls, download the edited copy.

The original file is never changed. All reading and writing of metadata is done by **exiftool**.

---

## 1. Scope

In scope:

1. **One image at a time**, uploaded in the browser.
2. **Preview** of the image for every supported format.
3. **Info panel** with the facts a person cares about, in plain words.
4. **Editing** of date taken, location, description fields, credit fields and camera fields.
5. **Remove actions**: strip location only, strip all metadata.
6. **Download** of the edited copy.

Out of scope:

1. Batch editing.
2. Editing files in place on disk.
3. Video files.
4. Accounts, a database, any stored history.

---

## 2. Stack

| Part | Choice | Why |
| --- | --- | --- |
| Language | Python `3.13` | uv managed, wheels exist for every dependency |
| Server | FastAPI on uvicorn | small, typed request validation, streaming uploads and downloads |
| Metadata | exiftool as a subprocess | one tool for all formats, already on the Mac, one `apt` package on Linux |
| Previews | Pillow plus pillow-heif | decodes JPEG, PNG, WebP, TIFF and HEIC on macOS and Linux alike |
| Frontend | plain HTML, CSS, JS | no build step, three static files |
| Map | Leaflet with OpenStreetMap tiles, darkened in CSS | free, no key, no second tile provider |
| Place search | Photon while typing, Nominatim on Enter, both called by our server | free, no key |
| Icons | Font Awesome, our own copy | named in one place in `app.js` |
| Libraries | Leaflet, Font Awesome and the font live in `static/vendor/` | nothing is loaded from a CDN, see `static/vendor/README.md` |
| Look | CAN design language, terminal theme | `can-tokens.css` and `can-components.css` copied into `static/can/` |
| Hosting | Dockerfile | same image runs on any Linux server |

> [!Important]
> Nominatim's usage policy forbids search-as-you-type. So suggestions while typing come from **Photon** (photon.komoot.io), which is built for that and uses the same OpenStreetMap data. Nominatim is used for the full search on Enter or the search button, and for the place name under the pin.

Both services are free and need no key. Both are shared public servers with fair-use rules and no promise to be up, so we stay polite: every call goes through our server with a proper `User-Agent`, answers are cached in memory, Nominatim gets at most one request per second and Photon one per half second. Typing starts a lookup only after three letters and a short pause.

Verified on the Mac on `2026-12-15`: exiftool `13.68`, uv `0.7.19`, git `2.56.1`.

---

## 3. Layout of the repo

```text
ImageMetadataEditor/
├── main.py            FastAPI app, routes, startup checks
├── exif.py            the only place that runs exiftool
├── preview.py         makes the JPEG preview
├── store.py           temp folders per upload, cleanup
├── geocode.py         Photon and Nominatim
├── limits.py          queue, limits per visitor, daily lookup cap
├── static/
│   ├── index.html
│   ├── app.css
│   ├── app.js
│   ├── can/           the CAN design language css
│   └── vendor/        our copies of Leaflet, Font Awesome, the font
├── tests/
├── pyproject.toml
├── README.md
├── DEPLOY.md
└── SPEC.md
```

---

## 4. Flow

```mermaid
flowchart LR
    A["Browser<br/>drop image"] --> B["POST /api/upload"]
    B --> C["store.py<br/>temp folder"]
    C --> D["exif.py<br/>read tags"]
    C --> E["preview.py<br/>JPEG preview"]
    D --> F["Browser<br/>info panel"]
    E --> F
    F --> G["POST /api/apply"]
    G --> H["exif.py<br/>write to a copy"]
    H --> I["Browser<br/>download"]
```

---

## 5. API

All routes answer JSON unless noted. Errors answer `{"error": "plain sentence"}` with a fitting status code.

### `POST /api/upload`

Multipart form: `file`, and `last_modified` (milliseconds, from the browser's `File.lastModified`).

```json
{
  "id": "b3f1...",
  "filename": "IMG_2041.HEIC",
  "format": "HEIC",
  "writable": true,
  "can_strip_all": true,
  "fields": {
    "taken": "2026-07-14T18:32:10",
    "offset": "+02:00",
    "latitude": 52.5586,
    "longitude": 13.3893,
    "altitude": 48.2,
    "title": "",
    "description": "",
    "keywords": ["berlin", "summer"],
    "author": "",
    "copyright": "",
    "make": "Apple",
    "model": "iPhone 15 Pro",
    "lens": "iPhone 15 Pro back triple camera 6.765mm f/1.78"
  },
  "info": {
    "file_modified": "2026-12-01T09:12:44",
    "size_bytes": 2412331,
    "width": 4032,
    "height": 3024,
    "color_profile": "Display P3",
    "exposure": "1/120 s, f/1.8, ISO 64",
    "focal_length": "24 mm",
    "software": "17.5.1"
  }
}
```

A field that the file does not have is `null`.

### `GET /api/preview/{id}`

Answers a JPEG, longest side `1600` px, rotated upright.

### `POST /api/apply/{id}`

Body: only the fields that changed, plus an optional `strip`.

```json
{
  "fields": {
    "taken": "2026-07-14T18:32:10",
    "offset": "+02:00",
    "latitude": 48.7758,
    "longitude": 9.1829
  },
  "strip": null
}
```

`strip` is `null`, `"location"` or `"all"`. A field set to `null` is removed from the file.

Answers the edited file as a download named `<original name>_edited.<ext>`. Every apply starts again from the untouched upload, so the user can change their mind and download again.

### `GET /api/geocode?q=`

Answers up to five places: `[{"name": "...", "latitude": 0, "longitude": 0}]`.

### `GET /api/suggest?q=`

Places while the user types, same shape as `/api/geocode`. Text under three letters gives an empty list. If Photon cannot be reached the answer is an empty list too, typing never shows an error.

### `GET /api/reverse?lat=&lon=`

Answers `{"name": "Pankow, Berlin, Germany"}` for the label under the map.

### `GET /api/health`

Answers `{"ok": true, "exiftool": "13.68"}`.

Status codes: `400` for a malformed id, `404` for an unknown or expired id, `413` for a file over the limit, `415` for a type we do not support, `422` for a bad value, `502` when the place search cannot be reached.

`format` is exiftool's file type, with one exception: a WebP is always `"WEBP"`. The download keeps the user's file ending, unless the real type differs from it.

When a password is set, every route asks for it, except `/api/health`.

### `GET /robots.txt` and `GET /sitemap.xml`

For search engines. Both are built for the address the visitor used, so they are right on any host. The sitemap lists the start page and the guide pages, not the legal page. `robots.txt` keeps crawlers out of `/api/`.

### `GET /api/busy`

Answers `{"waiting": 2}`: how many heavy requests wait in line right now. It never waits itself. The page asks it every 1.5 seconds while an upload or a download is pending, and shows "waiting in line, others are ahead" when the number is above zero.

### Answers when the tool protects itself

| Case | Status | Sentence |
| --- | --- | --- |
| The line is full, or a request waited over 60 seconds | `503`, `Retry-After: 10` | The tool is busy right now. Try again in a moment. |
| One address asks too often | `429`, `Retry-After` in seconds | Too many requests from your address. Try again in about N minutes. |
| All kept uploads together are over the store cap | `503` | The tool is full right now. Try again in a few minutes. |
| The daily number of outside place lookups is used up | `503` | The place search is resting until tomorrow. |

`/api/suggest` never shows these: over its limit or with lookups used up it answers an empty list.

---

## 6. Fields and tags

| Field | Control | Written to |
| --- | --- | --- |
| Date taken | date and time picker | `DateTimeOriginal`, `CreateDate`, `XMP:DateTimeOriginal` |
| Timezone | offset dropdown | `OffsetTimeOriginal`, `OffsetTimeDigitized` |
| Location | map pin, search, lat / long fields | `GPSLatitude`, `GPSLongitude` and their `Ref` tags |
| Altitude | number, metres | `GPSAltitude`, `GPSAltitudeRef` |
| Title | text | `XMP-dc:Title` |
| Description | text | `MWG:Description` |
| Keywords | chips | `MWG:Keywords` |
| Author | text | `MWG:Creator` |
| Copyright | text | `MWG:Copyright` |
| Camera make | text | `Make` |
| Camera model | text | `Model` |
| Lens | text | `LensModel` |

> [!Note]
> The `MWG` tags are exiftool's own way to keep the EXIF, IPTC and XMP copies of one fact in step. We let exiftool do that and do not write the three copies ourselves.

Rules:

1. **File modified** is read-only. It comes from the browser, a browser upload does not carry Finder's created date.
2. **`ModifyDate`** in the file is left alone.
3. **Strip location** removes the whole GPS group and the XMP GPS tags.
4. **Strip all** removes everything except the color profile and the orientation, so the picture looks the same afterwards.
5. **RAW files**: strip all is switched off, because camera maker notes are needed to develop the file. `can_strip_all` is `false`.
6. **Not writable**: when exiftool cannot write a format, `writable` is `false`, the fields are shown read-only and the screen says so in one line.

7. **TIFF and strip all**: exiftool keeps the first directory of a TIFF, because it holds the picture. There we remove a fixed list of personal tags by name. An unusual tag outside that list can survive.
8. **Strip all also keeps the color space tags**, so a file that names its color space without a profile looks the same afterwards.
9. **Date taken** also lands in `XMP-photoshop:DateCreated` and `XMP-xmp:CreateDate`. That is exiftool's MWG behavior and keeps the copies in step.
10. **Empty text removes the tag.** An empty string or an empty keyword list reads back as `null`.
11. **Changing the location** also removes the facts that belonged to the old position: GPS time and date, compass direction, bearing, speed and position error.

---

## 7. Formats

| Group | Types | Preview from |
| --- | --- | --- |
| Common | JPEG, PNG, WebP, TIFF | Pillow |
| iPhone | HEIC, HEIF | pillow-heif |
| RAW | DNG, CR2, CR3, NEF, ARW, RAF, ORF, RW2 | the JPEG preview embedded in the file, taken out by exiftool |

The file type is decided by exiftool's `FileType`, never by the file name. A type outside this table is refused with a clear sentence.

If a RAW file has no embedded preview, the preview area shows a neutral placeholder and editing still works.

---

## 8. Screen

The look is the **CAN design language** in its dark **terminal** theme: mono type, greyscale windows titled `~/path/` on a dotted desk, one accent color, lowercase labels. The user's image is the only colorful thing.

> [!Note]
> Two things differ from CAN's own rules. Type is one step larger than CAN's sizes, because this is a form that is read and typed in. And we use no em dash in the wordmark and no middle dot in hints.

One page, two columns, stacked on a narrow window.

1. **Top bar**: wordmark `IMAGE-METADATA-EDITOR`, then `~/<file name>`. At the end: `open image`, `reset`, `download edited copy`, the status dot.
2. **Empty state**: one drop zone on the desk, "drop an image here or choose a file", the list of formats below it.
3. **Left**: the image on the dotted desk. It stays in view while the right column scrolls.
4. **Right**: one window per group, in this order: `~/when/`, `~/where/`, `~/description/`, `~/credit/`, `~/camera/`, `~/more-info/` (read-only, minimised at start), `~/remove/`. Every window can be minimised.
5. **Status line**: type, size, dimensions, then the change count, separated by ` | `.
6. The top bar and the status line stay in view while the page scrolls.

Changes:

1. A changed field gets the accent caret before its label, and the label turns brighter.
2. The status dot is accent when nothing is pending and warn when there are changes not yet downloaded. The status line says the same in words.
3. `download edited copy` is off until something changed. After a download the status line says `downloaded <file name>`, the change count drops its "not downloaded", and the dot goes back to accent until the next edit.
4. The remove buttons turn to the danger color on hover only.

`~/where/` window:

1. Search box with a search button. Suggestions appear as a short list while typing, Enter or the button runs the full search.
2. Map, click or drag the pin to set the place. The pin is a small accent dot.
3. Lat and long fields under the map, in step with the pin in both directions.
4. Place name in the window bar, from the reverse lookup.
5. A file without location shows the map zoomed out with "no location in this file".

The map uses OpenStreetMap's own tiles with a CSS filter on the tile layer to make them dark. CARTO's dark tiles were tried and now ask for an API key.

Every screen text is checked against one question: does it help the person editing the photo. Paths, exiftool output and tag names stay in the server log.

---

## 9. Security

1. **No shell**: exiftool is started with an argument list. Each value is one argument of the form `-TAG=value`.
2. **No user file names on disk**: the upload is stored as `original.<ext>` in a folder named by a random id. The real name is only used, cleaned, in the download header.
3. **Ids**: 32 hex characters, checked by pattern before any path is built.
4. **Limits**: upload size `200` MB by default, exiftool and preview calls stop after `30` s.
5. **Validation**: dates, offsets, latitude `-90..90`, longitude `-180..180`, text length caps, all in typed request models.
6. **Cleanup**: an upload folder is deleted `30` minutes after its last use, and all of them at startup. Two servers on one machine share that folder, so starting the second one clears the first one's uploads.
7. **Bind**: `127.0.0.1` by default.
8. **Password**: HTTP Basic Auth when `IME_PASSWORD` is set. The server refuses to start on a non-loopback address without it.
9. **Headers**: a Content Security Policy that allows only our own files and the map tiles. No CDN. Behind a proxy we also send `Strict-Transport-Security`.
10. **Queue**: heavy work (reading tags, making a preview, writing a copy) runs a few jobs at a time. The rest waits in a short line.
11. **Limits per visitor address**, in memory: 12 uploads, 40 previews and 40 downloads per 10 minutes, 60 suggestions, 15 searches and 40 place names per minute.
12. **Real visitor address**: `X-Forwarded-For` counts only when `IME_BEHIND_PROXY` is on and the direct peer is on this machine. Otherwise the header is ignored, so nobody can fake an address.
13. **Caps**: a pixel cap for previews, a cap on the disk all uploads together may use, a daily cap on outside place lookups.

Settings, all optional environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `IME_HOST` | `127.0.0.1` | address to listen on |
| `IME_PORT` | `8017` | port |
| `IME_PASSWORD` | not set | turns on Basic Auth |
| `IME_MAX_UPLOAD_MB` | `200` | upload limit |
| `IME_TTL_MINUTES` | `30` | life of an upload |
| `IME_EXIFTOOL` | `exiftool` | path to the binary |
| `IME_MAX_JOBS` | `2` | heavy jobs at the same time |
| `IME_MAX_WAITING` | `10` | heavy requests allowed to wait in line |
| `IME_RATE_LIMITS` | `on` | `off` switches the limits per address off |
| `IME_BEHIND_PROXY` | `off` | `on` when a proxy on the same machine stands in front |
| `IME_MAX_MEGAPIXELS` | `120` | largest picture we make a preview of |
| `IME_MAX_STORE_MB` | `2000` | most disk all kept uploads together may use |
| `IME_MAX_LOOKUPS_PER_DAY` | `5000` | outside place lookups per day |

---

## 10. Tests

1. **Fixtures** are made in the test run with Pillow: JPEG, PNG, WebP, TIFF, HEIC. No image files in the repo.
2. **Round trip** per format: upload, apply every field, read the download back with exiftool, compare.
3. **Strip** tests: location only, all, and that the color profile and orientation survive.
4. **Refusals**: wrong type, too large, bad id, bad coordinates, text file renamed to `.jpg`.
5. **Pixels untouched**: the image data hash of the download equals the upload's.
6. **RAW**: tested by hand with real camera files, listed in `LOG.md` with the result per type.
7. **Browser check**: the page is opened and walked through once per build step.

---

## 11. Build steps

1. Project skeleton, uv env, git.
2. `store.py` and `exif.py` with tests.
3. `preview.py` with tests.
4. Routes in `main.py`, `geocode.py`, security rules, tests.
5. Frontend.
6. Dockerfile and README.
7. Full test run, RAW check by hand, cleanup.
