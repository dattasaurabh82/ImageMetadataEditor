# deploy

Files that go onto the server. How and when to use them is in [DEPLOY.md](../DEPLOY.md).

- [`image-metadata-editor.service`](image-metadata-editor.service): the systemd service. Runs the tool as the user `ime` on `127.0.0.1:8017`, with the public-site settings and the sandbox. Used in [part 4](../DEPLOY.md#part-4-run-it-as-a-service).
- [`Caddyfile`](Caddyfile): the main Caddy config of the server. Only what all sites share, plus the line that loads every file in `/etc/caddy/sites/`. Used in [part 5](../DEPLOY.md#part-5-https-and-the-open-door).
- [`image-metadata-editor.caddy`](image-metadata-editor.caddy): the tool's site file for a server with a domain. HTTPS in front of the tool, upload cap, access log kept 14 days, and the bare IP address sent on to the name. Goes into `/etc/caddy/sites/`.
- [`image-metadata-editor.ip.caddy`](image-metadata-editor.ip.caddy): the same for a server without a domain, with a short-lived certificate for the bare IP address.

After editing one of them, copy it to the server again and restart or reload its service. The commands are in the two parts linked above.
