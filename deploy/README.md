# deploy

Files that go onto the server. How and when to use them is in [DEPLOY.md](../DEPLOY.md).

- [`image-metadata-editor.service`](image-metadata-editor.service): the systemd service. Runs the tool as the user `ime` on `127.0.0.1:8017`, with the public-site settings and the sandbox. Used in [part 4](../DEPLOY.md#part-4-run-it-as-a-service).
- [`Caddyfile`](Caddyfile): the Caddy config. HTTPS in front of the tool, upload cap, access log kept 14 days. Used in [part 5](../DEPLOY.md#part-5-https-and-the-open-door).

After editing one of them, copy it to the server again and restart or reload its service. The commands are in the two parts linked above.
