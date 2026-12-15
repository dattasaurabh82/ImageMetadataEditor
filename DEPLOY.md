# Deploying the Image Metadata Editor

How we run the tool on a small Linux server as a public website, and how we put it there: its own user, its own folder, HTTPS in front.

The guide is layered. [Day to day](#day-to-day) comes first: what to do after a change, and how to start, stop and look. Below that is how the server was set up, part by part, and why.

This guide is written for any Ubuntu server. It names no address and no account. Where a value is ours to choose, it stands in angle brackets, like `<repo-url>`.

> [!IMPORTANT]
> All five setup parts are done and checked on a real server on `2026-12-15`. Every command in the setup parts has run, and the output shown is what we saw.

---

## Contents

- [Day to day](#day-to-day)
  - [After a change](#after-a-change)
  - [Start, stop, look](#start-stop-look)
  - [What runs by itself](#what-runs-by-itself)
- [What we are building](#what-we-are-building)
- [What the server needs](#what-the-server-needs)
- [Part 1: a user and a folder](#part-1-a-user-and-a-folder)
- [Part 2: the code and its dependencies](#part-2-the-code-and-its-dependencies)
- [Part 3: prove it works on this server](#part-3-prove-it-works-on-this-server)
- [Part 4: run it as a service](#part-4-run-it-as-a-service)
- [Part 5: HTTPS and the open door](#part-5-https-and-the-open-door)
- [Adding a domain](#adding-a-domain)
- [Undo](#undo)
- [Open items](#open-items)

---

## Day to day

Two things run on the server: the **tool** (the service `image-metadata-editor`) and **Caddy** in front of it (the service `caddy`). The code lives in `/opt/image-metadata-editor`.

### After a change

1. **On your computer**: run the tests, commit, push.

```bash
uv run pytest -q
git push
```

2. **On the server**: pull, and install what the lock file asks for.

```bash
cd /opt/image-metadata-editor
git pull
uv sync --frozen --no-dev
```

3. **Restart only what the change touched.**

- **Pages, styles, scripts under `static/`**: nothing. The next page load shows them.
- **Python files, `pyproject.toml`, `uv.lock`**: restart the tool.

```bash
sudo systemctl restart image-metadata-editor
```

- **[`deploy/image-metadata-editor.service`](deploy/image-metadata-editor.service)**: copy it again, then restart the tool.

```bash
sudo cp /opt/image-metadata-editor/deploy/image-metadata-editor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart image-metadata-editor
```

- **[`deploy/image-metadata-editor.caddy`](deploy/image-metadata-editor.caddy)**, the site file: copy it again with the address written in, check the whole config, reload Caddy. A reload does not drop visitors.

```bash
sed "s/SITE_NAME/<domain>/; s/SITE_IP/<server-ip>/" /opt/image-metadata-editor/deploy/image-metadata-editor.caddy | sudo tee /etc/caddy/sites/image-metadata-editor.caddy
sudo -u caddy caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Without a domain the file is [`deploy/image-metadata-editor.ip.caddy`](deploy/image-metadata-editor.ip.caddy) and the first line is the one in [part 5](#part-5-https-and-the-open-door).

- **[`deploy/Caddyfile`](deploy/Caddyfile)**, the main file that all sites on the server share: copy it, check, reload.

```bash
sudo cp /opt/image-metadata-editor/deploy/Caddyfile /etc/caddy/Caddyfile
sudo -u caddy caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

4. **Check** that the site answers. Run this from your computer.

```bash
curl -s https://<server-address>/api/health
```

```text
{"ok":true,"exiftool":"13.50"}
```

> [!NOTE]
> Restarting the tool clears all uploads that visitors have open. They have to upload again.

### Start, stop, look

The same words work for both services. Put `caddy` in place of `image-metadata-editor` for Caddy.

```bash
systemctl status image-metadata-editor
sudo systemctl stop image-metadata-editor
sudo systemctl start image-metadata-editor
sudo systemctl restart image-metadata-editor
sudo journalctl -u image-metadata-editor -n 50 --no-pager
```

- **Close the site for a while**: stop Caddy. The tool keeps running, nobody reaches it.
- **Who visited**: Caddy's access log is `/var/log/caddy/image-metadata-editor.log`.
- **Is someone waiting**: `curl -s 127.0.0.1:8017/api/busy` on the server.

### What runs by itself

- **Both services** start at boot. The tool is started again if it stops.
- **The certificate** is renewed by Caddy. Nothing to do.
- **Uploads** are deleted 30 minutes after their last use, and all of them at a restart of the tool.
- **The access log** is rolled at 10 MB and kept 14 days.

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

The service file is [`deploy/image-metadata-editor.service`](deploy/image-metadata-editor.service). It does three things:

- **Runs the tool as `ime`** on `127.0.0.1:8017`, and starts it again if it stops.
- **Sets the public-site settings**: one heavy job at a time, ten may wait, uploads up to 75 MB, uploads kept 30 minutes.
- **Locks it in a sandbox**: the whole system is read-only for it, it sees no home folders and no devices, it cannot gain privileges, and memory and CPU are capped.

> [!NOTE]
> Uploads are written to `/var/cache/image-metadata-editor`, which systemd creates for the service. We do not use `/tmp`: on many servers `/tmp` lives in memory, and uploads would eat the RAM.

1. **Copy** the service file into place.

```bash
sudo cp /opt/image-metadata-editor/deploy/image-metadata-editor.service /etc/systemd/system/
```

2. **Tell** systemd about it.

```bash
sudo systemctl daemon-reload
```

3. **Start** it, now and at every boot.

```bash
sudo systemctl enable --now image-metadata-editor
```

4. **Check** that it runs and answers.

```bash
systemctl is-active image-metadata-editor
curl -s 127.0.0.1:8017/api/health
```

```text
active
{"ok":true,"exiftool":"13.50"}
```

5. **Check** that it listens on this machine only.

```bash
ss -tln | grep 8017
```

```text
LISTEN 0      2048       127.0.0.1:8017 0.0.0.0:*
```

The address must start with `127.0.0.1`. If it shows `0.0.0.0:8017`, the tool is open to the network without HTTPS: stop it and check `IME_HOST` in the service file.

6. **Ask** systemd how tight the sandbox is.

```bash
systemd-analyze security image-metadata-editor | tail -1
```

```text
→ Overall exposure level for image-metadata-editor.service: 1.7 OK :-)
```

What we also tried on the server, through the running service: a JPEG and a HEIC uploaded with `curl`, preview made, date, place, title and keywords written, the download read back with exiftool. All correct. Memory at rest: about 50 MB.

To see what the service is doing:

```bash
journalctl -u image-metadata-editor -n 50
```

> [!TIP]
> After changing the service file in the repo, repeat steps 1 and 2 and then run `sudo systemctl restart image-metadata-editor`.

---

## Part 5: HTTPS and the open door

**Caddy** stands in front of the tool. It holds the certificate, speaks HTTPS to the visitor and passes each request on to `127.0.0.1:8017`.

The certificate comes from Let's Encrypt. With a domain it is the usual one. Without a domain it also works: Let's Encrypt issues a certificate for the bare IP address, valid about six days, and Caddy renews it by itself.

The config is split in two. [`deploy/Caddyfile`](deploy/Caddyfile) is the **main file**: it holds only what all sites on the server share, and loads every file in `/etc/caddy/sites/`. The tool brings its own **site file**: [`deploy/image-metadata-editor.caddy`](deploy/image-metadata-editor.caddy) with a domain, [`deploy/image-metadata-editor.ip.caddy`](deploy/image-metadata-editor.ip.caddy) without. Another project on the same server only adds its own file to `/etc/caddy/sites/` and never touches ours. We ran this part without a domain first and added the domain afterwards, see [Adding a domain](#adding-a-domain).

> [!IMPORTANT]
> Ubuntu's own Caddy package was too old for this when we looked (2.6). We install Caddy from its official package source and ran this part with `v2.11.9`.

1. **Install** Caddy from its own package source.

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl gnupg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
caddy version
```

```text
v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2332DTE=
```

After the install Caddy already runs, with a welcome page on port 80. Nobody sees it while the firewall is closed.

2. **Put** the main file and our site file in place, with the server's address written into the site file. Without a domain, `<server-address>` is the public IP address:

```bash
sudo mkdir -p /etc/caddy/sites
sudo cp /opt/image-metadata-editor/deploy/Caddyfile /etc/caddy/Caddyfile
sed "s/SITE_ADDRESS/<server-address>/" /opt/image-metadata-editor/deploy/image-metadata-editor.ip.caddy | sudo tee /etc/caddy/sites/image-metadata-editor.caddy
```

With a domain, the last line is:

```bash
sed "s/SITE_NAME/<domain>/; s/SITE_IP/<server-ip>/" /opt/image-metadata-editor/deploy/image-metadata-editor.caddy | sudo tee /etc/caddy/sites/image-metadata-editor.caddy
```

3. **Check** the config, as the `caddy` user.

```bash
sudo -u caddy caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile
```

```text
Valid configuration
```

> [!WARNING]
> Run the check with `-u caddy`. Run as root, it creates the log file as root, and the Caddy service can then not write to it.

4. **Open** the firewall for 80 and 443, nothing else.

```bash
sudo ufw allow 80,443/tcp
```

If the hosting provider has its own firewall in front of the server, 80 and 443 must be open there too.

5. **Load** the config. This is the moment the site becomes reachable.

```bash
sudo systemctl reload caddy
```

6. **Look** at Caddy's log. Within a minute it should say that it got a certificate.

```bash
sudo journalctl -u caddy -n 30 --no-pager
```

### The checks from outside

Run these from another computer, not from the server.

1. **The page** answers over HTTPS, and the certificate is accepted.

```bash
curl -s -o /dev/null -w "%{http_code} verify=%{ssl_verify_result}\n" https://<server-address>/
```

```text
200 verify=0
```

2. **The certificate** is from Let's Encrypt and names the address.

```bash
echo | openssl s_client -connect <server-address>:443 2>/dev/null | openssl x509 -noout -issuer -dates
```

```text
issuer= /C=US/O=Let's Encrypt/CN=YE1
notBefore=Dec 15 13:03:16 2026 GMT
notAfter=Dec 22 05:03:15 2026 GMT
```

3. **Plain http** is sent on to https.

```bash
curl -s -o /dev/null -w "%{http_code} -> %{redirect_url}\n" http://<server-address>/
```

```text
308 -> https://<server-address>/
```

4. **The tool's own port** is closed from outside. This one must time out.

```bash
curl -s -o /dev/null -w "%{http_code}\n" --max-time 6 http://<server-address>:8017/api/health
```

```text
000
```

5. **The tool** answers through Caddy.

```bash
curl -s https://<server-address>/api/health
```

```text
{"ok":true,"exiftool":"13.50"}
```

What we also tried from outside, on `2026-12-15`:

- **A full round**: a JPEG uploaded, preview fetched, date, place, title and keywords written, the download read back with exiftool. All correct.
- **Load**: four uploads of 23 MB at the same time. All four answered 200, in 16 to 19 seconds.
- **The limit per visitor**: 18 quick place searches. The first 15 were taken, the rest got `429` with `Retry-After`. A forged `X-Forwarded-For` header did not reset the count, so the tool sees the visitor's real address through Caddy.
- **A full line**: 24 edits of an 18 MB file at the same moment. One ran, ten waited, the other 13 were turned away with `503`. A second visitor got an upload and three edits through in the same seconds.
- **Two visitors**: when one address was over its limit, the other was still served.
- **The caps**: a file of 80 MB was refused with `413` and a plain sentence. An image of 132 megapixels was taken and could be edited, but got no preview. The 13th upload inside ten minutes was refused.
- **The security headers** arrive: `Strict-Transport-Security`, the content security policy, `X-Frame-Options: DENY`.
- **The other site** on the same server kept running.

> [!NOTE]
> With a short-lived certificate, a Caddy that is stopped for more than a few days comes back with an expired certificate. It fetches a new one at start, as long as ports 80 and 443 are open.

---

## Adding a domain

The site can start on a bare IP address and get a name later. Nothing in the tool changes, only DNS and the Caddy config.

1. **Add** an `A` record for the name at the DNS provider, pointing to the server's public IP address.

> [!IMPORTANT]
> If the DNS provider can also proxy the traffic (Cloudflare calls it "Proxied", the orange cloud), switch that off for this record: "DNS only". With the proxy on, every upload passes through the provider, the privacy note would have to say so, and all visitors would arrive from the provider's addresses, which breaks the limit per visitor.

2. **Check** that the name points to the server. Run this from your computer.

```bash
dig +short <domain>
```

```text
<server-ip>
```

3. **Switch** the site file to the one with a domain, check the config, load it.

```bash
sed "s/SITE_NAME/<domain>/; s/SITE_IP/<server-ip>/" /opt/image-metadata-editor/deploy/image-metadata-editor.caddy | sudo tee /etc/caddy/sites/image-metadata-editor.caddy
sudo -u caddy caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Caddy fetches a certificate for the name by itself. The bare IP address keeps its own certificate and sends visitors on to the name.

4. **Repeat** [the checks from outside](#the-checks-from-outside) with the name.

---

## Undo

To close the door again and keep everything else:

```bash
sudo ufw delete allow 80,443/tcp
```

To take all of it away:

```bash
sudo ufw delete allow 80,443/tcp
sudo apt remove -y caddy
sudo systemctl disable --now image-metadata-editor
sudo rm /etc/systemd/system/image-metadata-editor.service
sudo systemctl daemon-reload
sudo rm -rf /var/cache/image-metadata-editor
sudo userdel ime
sudo rm -rf /opt/image-metadata-editor
```

> [!WARNING]
> The `rm -rf` commands delete folders for good. A server has no trash.

---

## Open items

- [ ] Watch the first renewal of a short-lived certificate (after about four days) in `journalctl -u caddy`.
- [ ] Have the imprint and privacy page ([`static/legal.html`](static/legal.html)) read by someone who knows the law, before the site is announced.
