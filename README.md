# Image Metadata Editor

A small web tool to see and change what a photo says about itself: when it was taken, where, by whom, with which camera.

![Python](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/server-FastAPI-009688?logo=fastapi&logoColor=white)
![exiftool](https://img.shields.io/badge/metadata-exiftool-555555)
![uv](https://img.shields.io/badge/env-uv-DE5FE9)
![License](https://img.shields.io/badge/license-LGPL--2.1-blue)

https://github.com/user-attachments/assets/9a51800f-6474-46b0-b5ee-97597f8511a4

---

## Contents

- [Image Metadata Editor](#image-metadata-editor)
  - [Contents](#contents)
  - [At a glance](#at-a-glance)
  - [Where this comes from](#where-this-comes-from)
  - [How it works](#how-it-works)
    - [The parts](#the-parts)
    - [One edit, start to end](#one-edit-start-to-end)
  - [What you can change](#what-you-can-change)
  - [Why we chose what we chose](#why-we-chose-what-we-chose)
  - [Setup](#setup)
    - [What you need](#what-you-need)
    - [Install](#install)
    - [Run](#run)
    - [Use](#use)
  - [Settings](#settings)
  - [Privacy and security](#privacy-and-security)
  - [Limits for a public site](#limits-for-a-public-site)
  - [Outside services](#outside-services)
  - [Tests](#tests)
  - [Folder layout](#folder-layout)
  - [Reading paths](#reading-paths)
  - [Limits we know](#limits-we-know)
  - [Hosting](#hosting)
  - [License](#license)

---

## At a glance

- **One image at a time.** Drop it in, edit, download the edited copy.
- **The original is never changed.** Every edit is written to a copy.
- **The pixels are never touched.** Only the metadata changes.
- **Pick a place on a map**, or search for it, instead of typing coordinates.
- **Formats**: JPEG, PNG, WebP, TIFF, HEIC and camera RAW.
- **exiftool does the reading and writing.** We only give it a friendly face.
- **Runs on your own machine.** No account, no database, nothing stored.

---

## Where this comes from

Finder's Get Info shows when a photo was taken and where. It shows it, but we cannot change it there.

**exiftool** can change all of it, and more. But it speaks in tag names. To move a photo to another place we would have to know that latitude and longitude are two tags, each with a second tag for north or south, east or west, and that the date sits in three places that should agree.

So we wanted something in between. As easy to read as Get Info, with the power of exiftool behind it, and with controls a person would expect: a date picker for the date, a map for the place.

> _We do not write metadata ourselves. We translate a few friendly controls into the right exiftool call._

---

## How it works

### The parts

Three files in the browser, five small Python modules on the server, exiftool next to them. The server is the only thing that talks to the outside place search.

```mermaid
flowchart LR
    subgraph B["Your browser"]
        UI["static/<br/>page, map, form"]
    end

    subgraph S["Our server (FastAPI)"]
        MAIN["main.py<br/>routes and rules"]
        STORE["store.py<br/>temp folder per upload"]
        EXIF["exif.py<br/>the only door to exiftool"]
        PREV["preview.py<br/>JPEG preview"]
        GEO["geocode.py<br/>place search"]
    end

    TOOL["exiftool"]

    subgraph O["Outside services"]
        TILES["OpenStreetMap<br/>map tiles"]
        PHOTON["Photon<br/>suggestions while typing"]
        NOM["Nominatim<br/>full search, place names"]
    end

    UI -- "upload, apply, search" --> MAIN
    MAIN --> STORE
    MAIN --> EXIF
    MAIN --> PREV
    MAIN --> GEO
    EXIF --> TOOL
    PREV --> EXIF
    GEO --> PHOTON
    GEO --> NOM
    UI -- "map pictures" --> TILES
```

What each part is for:

- [`main.py`](main.py): the routes, the checks on every value that comes in, the size limit, the optional password, the safety headers.
- [`store.py`](store.py): one temp folder per upload, named by a random id, deleted after 30 minutes.
- [`exif.py`](exif.py): the only module that runs exiftool. It reads the tags, and writes changes to a copy.
- [`preview.py`](preview.py): makes the JPEG preview, also for HEIC and RAW, which browsers cannot show.
- [`geocode.py`](geocode.py): asks Photon and Nominatim for places, politely and with a cache.
- [`static/`](static/): the page. Plain HTML, CSS and JavaScript, no build step.

### One edit, start to end

```mermaid
sequenceDiagram
    actor P as Person
    participant B as Browser
    participant S as Server
    participant E as exiftool

    P->>B: drops an image
    B->>S: POST /api/upload
    S->>S: store as original, random id
    S->>E: read tags
    E-->>S: tags as JSON
    S-->>B: fields and info
    B->>S: GET /api/preview
    S-->>B: JPEG preview
    P->>B: changes date, place, title
    P->>B: download edited copy
    B->>S: POST /api/apply (only the changed fields)
    S->>S: copy the original
    S->>E: write tags to the copy
    S-->>B: the edited file
    B-->>P: saved as name_edited
    Note over S: the upload is deleted 30 minutes after its last use
```

Every download starts again from the untouched upload. So we can change our mind, edit more and download again, and never stack edits on edits.

---

## What you can change

- **When**: date and time taken, with its timezone offset.
- **Where**: latitude and longitude by map pin, by search or by typing, plus altitude.
- **Description**: title, description, keywords.
- **Credit**: author, copyright.
- **Camera**: make, model, lens.

And two remove actions:

- **Remove location**: takes out everything GPS.
- **Remove all metadata**: takes out everything except the color profile and the orientation, so the picture looks the same afterwards.

Read-only, for information: file modified date, size, dimensions, color profile, exposure, focal length, software.

> [!NOTE]
> When the location changes, we also remove the facts that belonged to the old place: GPS time and date, compass direction, bearing, speed and position error. A photo that claims a new place should not keep the old compass reading.

---

## Why we chose what we chose

- **Upload and download a copy, not edit in place.** The original stays safe whatever happens. And the same flow works later on a server, where there is no "my Pictures folder".
- **exiftool, not a Python metadata library.** One tool covers every format we care about, including HEIC and RAW, and it already knows the hundred small rules of where a fact lives in which format. We call it with a list of arguments, never through a shell.
- **exiftool's MWG tags for description, keywords, author and copyright.** These facts live in up to three places in a file. MWG is exiftool's own way to keep them in step, so we do not do that by hand.
- **FastAPI with uv.** Small, typed checks on every incoming value, and it streams uploads and downloads. uv gives one command to install and one to run.
- **Pillow with pillow-heif for previews.** It decodes HEIC on macOS and Linux alike, with no system library to install. For RAW we take the JPEG preview the camera already put inside the file.
- **Plain HTML, CSS and JavaScript.** Three files, no build step, nothing to compile before it runs.
- **Our own copies of the libraries.** Leaflet, Font Awesome and the font sit in the repo, not on a CDN.
- **Leaflet with OpenStreetMap.** Free, no key, no account. The dark map is the normal OpenStreetMap tiles with a CSS filter, so there is no second map provider.
- **Two place search services.** Nominatim's rules forbid search while typing. Photon is built for exactly that and uses the same OpenStreetMap data. So Photon answers while we type, Nominatim answers on Enter and names the place under the pin.
- **The CAN design language, terminal theme.** Mono type, grey windows on a dotted desk, one accent color. The photo is the only colorful thing on the screen, which is the point.
- **Spec first.** [SPEC.md](SPEC.md) was written before the code and is kept in step with it.

---

## Setup

### What you need

- **exiftool**
- **uv**
- **git**

On macOS with Homebrew:

```bash
brew install exiftool uv
```

On Debian or Ubuntu:

```bash
sudo apt install libimage-exiftool-perl
curl -LsSf https://astral.sh/uv/install.sh | sh
```

> [!TIP]
> uv installs the right Python (3.13) by itself. We do not need to install Python first.

### Install

1. **Clone** the repo and go into it.

```bash
git clone git@github.com:dattasaurabh82/ImageMetadataEditor.git
cd ImageMetadataEditor
```

2. **Install** the dependencies into the project's own environment.

```bash
uv sync
```

### Run

```bash
uv run main.py
```

Then open `http://localhost:8017` in the browser.

To use another port:

```bash
env IME_PORT=8020 uv run main.py
```

That line works the same in bash, zsh and fish.

### Use

1. **Drop** an image on the page, or press `open image`.
2. **Edit** what you want. A changed field gets a green mark before its label.
3. **Search** for a place by typing, or click on the map, or drag the pin.
4. **Press** `download edited copy`. The file is saved as `<name>_edited.<ending>`.
5. **Press** `reset` to go back to what the file said when you opened it.

---

## Settings

All settings are optional environment variables.

- `IME_HOST`: address to listen on. Default `127.0.0.1`, which means this machine only.
- `IME_PORT`: port. Default `8017`.
- `IME_PASSWORD`: turns on a login when set. Default: not set, no login.
- `IME_MAX_UPLOAD_MB`: largest upload. Default `200`.
- `IME_TTL_MINUTES`: how long an upload is kept after its last use. Default `30`.
- `IME_EXIFTOOL`: path to exiftool, if it is not on the `PATH`.

For a public site, see [Limits for a public site](#limits-for-a-public-site):

- `IME_MAX_JOBS`: heavy jobs at the same time. Default `2`.
- `IME_MAX_WAITING`: how many may wait in line. Default `10`.
- `IME_RATE_LIMITS`: `off` switches the limits per visitor off. Default `on`.
- `IME_BEHIND_PROXY`: `on` when a proxy on the same machine stands in front. Default `off`.
- `IME_MAX_MEGAPIXELS`: largest picture we make a preview of. Default `120`.
- `IME_MAX_STORE_MB`: most disk all kept uploads together may use. Default `2000`.
- `IME_MAX_LOOKUPS_PER_DAY`: outside place lookups per day. Default `5000`.

> [!IMPORTANT]
> The server refuses to start on a public address without a password. On `127.0.0.1` no password is needed, because nothing outside the machine can reach it.

---

## Privacy and security

- **The image never leaves the server it was uploaded to.** No outside service sees it.
- **What does leave**: the place text we search for and the position of the pin, to the place search services. And the browser fetches map pictures for the area we look at.
- **No shell.** exiftool gets a list of arguments. A title like `-all=` is just a title.
- **No user file names on disk.** An upload is stored as `original.<ending>` in a folder with a random name.
- **The file type is decided by exiftool**, not by the file ending. A text file renamed to `.jpg` is refused.
- **Uploads are deleted** 30 minutes after their last use, and all of them when the server starts.
- **Limits**: upload size, and a 30 second stop on every exiftool call.
- **Strict browser rules**: the page may load scripts, styles and fonts only from itself, and images only from itself and the map tile server.
- **No CDN.** Leaflet, Font Awesome and the font are our own copies in [`static/vendor/`](static/vendor/README.md). Nobody outside can change them, and a visitor's address is not handed to a CDN company.

There is no password in this repo. The login reads its password from `IME_PASSWORD` when the server starts.

### Limits for a public site

A site without a login has to protect itself. These are always on, with defaults that one person on their own machine never notices.

- **A queue.** Heavy work runs a few jobs at a time. The rest waits, and the page says "waiting in line, others are ahead".
- **Limits per visitor address.** 12 uploads and 40 downloads per 10 minutes, and limits on the place search.
- **Caps.** On upload size, on pixel count, on the disk all uploads together may use, and on outside place lookups per day.
- **Plain answers.** When a limit is hit, the status line says so in one sentence, for example "the tool is busy right now, try again in a moment".

> [!WARNING]
> These limits stop one visitor from hogging the tool. They do not stop a real flood from many addresses. For that a service in front of the server would be needed.

---

## Outside services

All free, no account, no key. All are shared public servers with fair-use rules, so we stay polite.

- **OpenStreetMap tile server**: the map pictures. Fetched by the browser.
- **Photon** (photon.komoot.io): places while typing. Asked by our server, at most one request per half second, after three letters and a short pause.
- **Nominatim** (nominatim.openstreetmap.org): the full search on Enter, and the place name under the pin. Asked by our server, at most one request per second.

Answers are cached in memory. If a service is down, the rest of the tool works as before: we can still type coordinates or click on the map.

> [!WARNING]
> These services promise no uptime and are meant for light use. For one person editing photos that is fine. For many users at once we would need our own place search.

---

## Tests

```bash
uv run pytest -q
```

```text
130 passed
```

What the tests cover:

- **Round trips** per format: upload, change every field, read the download back with exiftool, compare.
- **Pixels untouched**: the decoded picture of the download equals the upload's.
- **Remove actions**: location only, and all, with color profile and orientation surviving.
- **Refusals**: wrong type, too large, bad id, bad coordinates, values that look like exiftool options.
- **Security rules**: password, headers, the refusal to start on a public address without a password.
- **Public-site limits**: the queue, the limits per address, the caps, the real visitor address behind a proxy.
- **Place search** with the outside calls replaced, so the tests need no network.

The test images are made during the test run. There are no image files in the repo.

If the folder `samples/` holds images, [`tests/test_samples.py`](tests/test_samples.py) also runs a round trip on each of them. It only reads them.

---

## Folder layout

```text
ImageMetadataEditor/
├── main.py            routes, checks, password, headers
├── exif.py            the only place that runs exiftool
├── preview.py         JPEG preview for every format
├── store.py           temp folder per upload, cleanup
├── geocode.py         Photon and Nominatim
├── limits.py          queue, limits per visitor, daily lookup cap
├── static/
│   ├── index.html
│   ├── app.css
│   ├── app.js
│   ├── legal.html     imprint and privacy note
│   ├── favicon.svg, favicon.ico, apple-touch-icon.png   the site icon, light and dark
│   ├── *-photo-*.html, edit-heic-metadata.html   four short guide pages, one task each
│   ├── can/           the CAN design language css
│   └── vendor/        our copies of Leaflet, Font Awesome, the font, the icon the site icon is made from
├── deploy/            files that go onto the server
├── tests/
├── mock/              the first UI mock, kept as a reference
├── assets/            pictures for this README
├── SPEC.md
├── DEPLOY.md          how we put it on a server
├── pyproject.toml
├── uv.lock
└── LICENSE
```

---

## Reading paths

- **To use it**: [Setup](#setup), then [Use](#use).
- **To understand it**: [How it works](#how-it-works), then [SPEC.md](SPEC.md).
- **To change the look**: [`static/app.css`](static/app.css) and the icon names at the top of [`static/app.js`](static/app.js). The first sketch is in [`mock/index.html`](mock/index.html).
- **To change which tags are written**: the tag lists at the top of [`exif.py`](exif.py), and the fields table in [SPEC.md](SPEC.md#6-fields-and-tags).
- **To check the API**: [SPEC.md, section 5](SPEC.md#5-api).
- **To put it on a server**: [DEPLOY.md](DEPLOY.md).

---

## Limits we know

- [ ] **RAW files are not tested with real camera files yet.** The code path is there and tested with stand-ins.
- [ ] **Only Chrome was used** for the walk-through. Safari and Firefox are not checked.
- [ ] **Remove all metadata is switched off for RAW**, on purpose: the camera's own notes are needed to develop the file.
- [ ] **TIFF and remove all**: a few unusual tags in the first directory of a TIFF can survive.
- [ ] **Two servers on one machine share the upload folder.** Starting the second one clears the first one's uploads.
- [ ] **Finder's "created" date cannot be shown.** A browser upload does not carry it.

---

## Hosting

The tool is on its way to a small Linux server, as a public website without a login.

How we run it is in [DEPLOY.md](DEPLOY.md). It starts with the [day to day](DEPLOY.md#day-to-day) part: what to do after a change, and how to start, stop and look. Below that is how the server was set up: its own user, its own folder under `/opt`, HTTPS in front. The guide is written for any Ubuntu server.

What is decided:

- **No Docker on a small box.** One process as a systemd service is enough.
- **The tool listens on `127.0.0.1` only.** Caddy stands in front and does HTTPS.
- **It runs as its own user** without login or sudo, because it opens image files from strangers.
- **People may wait.** Heavy work is done one job at a time.
- **An imprint and a privacy note** are part of the page ([`static/legal.html`](static/legal.html)), linked from the status line. They name who runs the site and say what happens to an uploaded image.

---

## License

[LGPL-2.1](LICENSE)
