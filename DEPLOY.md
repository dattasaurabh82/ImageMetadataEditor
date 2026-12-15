# Deploying the Image Metadata Editor

How we put the tool on a small Linux server as a public website: its own user, its own folder, HTTPS in front.

This guide is written for any Ubuntu server. It names no address and no account. Where a value is ours to choose, it stands in angle brackets, like `<repo-url>`.

> [!IMPORTANT]
> Parts 1 to 3 are done and checked on a real server on `2026-12-15`. Parts 4 and 5 are planned and not written yet. We add them only after they have run, so that nothing in here is a guess.

---

## Contents

- [What we are building](#what-we-are-building)
- [What the server needs](#what-the-server-needs)
- [Part 1: a user and a folder](#part-1-a-user-and-a-folder)
- [Part 2: the code and its dependencies](#part-2-the-code-and-its-dependencies)
- [Part 3: prove it works on this server](#part-3-prove-it-works-on-this-server)
- [Part 4: run it as a service](#part-4-run-it-as-a-service)
- [Part 5: HTTPS and the open door](#part-5-https-and-the-open-door)
- [Updating](#updating)
- [Undo](#undo)
- [Open items](#open-items)

---

## What we are building

```mermaid
flowchart LR
    V["Visitor's browser"]

    subgraph SRV["The server"]
        FW["Firewall<br/>only 22, 80, 443"]
        CADDY["Caddy<br/>HTTPS, port 443"]
        APP["The tool<br/>127.0.0.1:8017, user ime"]
        TOOL["exiftool"]
        CODE["/opt/image-metadata-editor<br/>read-only for ime"]
    end

    V -- "https" --> FW
    FW --> CADDY
    CADDY -- "local only" --> APP
    APP --> TOOL
    APP -. "reads" .-> CODE
```

The ideas behind it:

- **The tool never faces the internet directly.** It listens on `127.0.0.1` only. Caddy stands in front and does HTTPS.
- **The tool runs as its own user, `ime`.** That user has no login, no home folder and no sudo. It can read the code and nothing else of value.
- **The code belongs to the admin user**, who updates it with `git pull`. The service user cannot change it.

> [!NOTE]
> Why the own user matters: the tool opens image files from strangers, and image parsers are a classic way into a server. If someone ever breaks the tool, they land in a user that can do nothing.

---

## What the server needs

- **Ubuntu** with a user that has sudo. We call that user the **admin user**. Checked on Ubuntu `26.04`.
- **exiftool**. Checked with `13.50`.
- **uv**, installed for the admin user. Checked with `0.13.15`.
- **git**, and read access to the repo from the server. For a private repo that is an SSH key of the server, added to the repo host as a deploy key.

If exiftool or uv are missing:

```bash
sudo apt install libimage-exiftool-perl
curl -LsSf https://astral.sh/uv/install.sh | sh
```

All commands in this guide work in bash, zsh and fish.

---

## Part 1: a user and a folder

1. **Create** the service user. No home folder, no login shell.

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin ime
```

2. **Create** the folder for the code.

```bash
sudo mkdir -p /opt/image-metadata-editor
```

3. **Give** the folder to the admin user, so `git pull` works there without sudo.

```bash
sudo chown $USER:$USER /opt/image-metadata-editor
```

4. **Check.**

```bash
id ime; ls -ld /opt/image-metadata-editor
```

```text
uid=999(ime) gid=983(ime) groups=983(ime)
drwxr-xr-x 2 <admin> <admin> 4096 ... /opt/image-metadata-editor
```

The numbers after `uid=` and `gid=` can differ.

---

## Part 2: the code and its dependencies

1. **Clone** the repo into the folder.

```bash
git clone <repo-url> /opt/image-metadata-editor
```

2. **Go** into it.

```bash
cd /opt/image-metadata-editor
```

3. **Install** the dependencies, exactly the versions from the lock file, without the test tools.

```bash
uv sync --frozen --no-dev
```

4. **Check** which Python the environment uses.

```bash
ls -la .venv/bin/python
```

```text
.venv/bin/python -> /usr/bin/python3
```

> [!WARNING]
> The arrow must not point into a home folder. The service user cannot read home folders, and the service would not start.
>
> **If the server's own Python is 3.13 or newer**, uv uses it, as shown above, and all is well.
>
> **If it is older**, uv downloads a Python into the admin's home folder. Then run the install like this instead, so the Python lands next to the code: `env UV_PYTHON_INSTALL_DIR=/opt/ime-python uv sync --frozen --no-dev`, after `sudo mkdir -p /opt/ime-python` and `sudo chown $USER:$USER /opt/ime-python`.

---

## Part 3: prove it works on this server

A server rarely has the same Python and exiftool as the machine the tool was written on. So we run the real thing once, as the service user, and then the whole test suite.

1. **Load** the tool as `ime` and ask exiftool for its version.

```bash
sudo -u ime /opt/image-metadata-editor/.venv/bin/python -c "import main, PIL, pillow_heif; print('tool loads'); import exif; print('exiftool', exif.version())"
```

```text
tool loads
exiftool 13.50
```

2. **Install** the test tools for a moment.

```bash
uv sync --frozen
```

3. **Run** the tests. About a minute on one CPU.

```bash
uv run --frozen pytest -q
```

```text
92 passed, 1 skipped, 1 warning
```

The skipped one is the test on our own sample photos. The server has none.

4. **Remove** the test tools again.

```bash
uv sync --frozen --no-dev
```

> [!TIP]
> If a test fails here, stop. The most likely cause is a difference between exiftool versions. Fix it before the site goes public, not after.

---

## Part 4: run it as a service

Not written yet. What it will hold:

- [ ] A systemd service that starts the tool as `ime` on `127.0.0.1:8017`.
- [ ] A sandbox: read-only system, private temp folder, no new privileges, caps on memory and CPU.
- [ ] The settings for a public site: upload cap, queue, limits per visitor.
- [ ] A check that it answers on the server and is not reachable from outside.

---

## Part 5: HTTPS and the open door

Not written yet. What it will hold:

- [ ] Caddy in front, with a certificate. With a domain that is the usual Let's Encrypt certificate. Without a domain, Let's Encrypt can issue one for the bare IP address, valid about six days and renewed by Caddy itself.
- [ ] The firewall: open 80 and 443, nothing else.
- [ ] The checks from outside: valid certificate, `http` redirects to `https`, the tool's own port is closed.

---

## Updating

On the server, as the admin user:

```bash
cd /opt/image-metadata-editor
git pull
uv sync --frozen --no-dev
```

Once [Part 4](#part-4-run-it-as-a-service) exists, a restart of the service comes after these three.

---

## Undo

For the parts done so far:

```bash
sudo userdel ime
sudo rm -rf /opt/image-metadata-editor
```

> [!WARNING]
> The second command deletes the folder for good. A server has no trash.

---

## Open items

- [ ] Part 4: the service.
- [ ] Part 5: Caddy and the firewall.
- [ ] A privacy note and an imprint, if the site is announced to the public.
