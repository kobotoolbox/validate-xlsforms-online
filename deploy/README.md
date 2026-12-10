# Standalone deployment

A Docker Compose stack that runs Validate XLSForms Online with everything it needs on one machine:

| Service | Image | Role |
|---|---|---|
| `caddy` | built from `caddy/Dockerfile` | TLS (automatic Let's Encrypt certificates), routing for both hostnames, upload and rate limits |
| `validate` | built from this repository | The app (gunicorn), storing converted forms in Garage |
| `enketo` | `ghcr.io/kobotoolbox/ee-extra-widgets` | Enketo Express, for "Preview in browser" |
| `redis` | `redis:7.4.12-alpine` | Enketo's databases (main on 0, cache on 1); empty in practice, since previews by URL write nothing |
| `garage` | `dxflrs/garage:v2.6.0` | Single-node S3-compatible storage for converted forms |

Only Caddy is exposed (ports 80 and 443). Converted forms are served from Garage through Caddy at `https://<VALIDATE_HOST>/<S3_BUCKET>/...` with presigned, expiring links, so Enketo only ever fetches from the app's hostname. Caddy passes only reads through to Garage; the app uploads to Garage directly on the internal network.

## Requirements

* Docker with the Compose plugin, on x86-64: the Enketo image is published for `linux/amd64` only.
* Two DNS names pointing at the machine, e.g. `validate.example.org` and `enketo.example.org`.
* Ports 80 and 443 reachable from the internet, for Let's Encrypt and for users.
* 4 GB of memory. The stack idles at about 400 MB, but the app may use up to `VALIDATE_MEM_LIMIT` (default 2 GB) while converting: each of its `VALIDATE_WORKERS` (default 4) converts one form at a time, and a large form takes a few hundred MB plus a Java process for ODK Validate. On a smaller machine, lower both.
* Hostnames on a domain that hosts nothing people log in to; see Hostnames in the [main README](../README.md).

## Setup

```sh
cd deploy
cp .env.example .env
$EDITOR .env        # set VALIDATE_HOST and ENKETO_HOST
./setup.sh
```

`setup.sh` is safe to re-run. It:

1. fills every empty secret in `.env` with a random value (keep `.env` private, and back it up),
2. starts Garage and, if needed, assigns its storage layout, creates the bucket and imports the app's access key (read and write on the bucket only),
3. builds the app and Caddy images,
4. sets the bucket's CORS rule (GET and HEAD from the Enketo origin) and lifecycle rule (delete objects after `S3_RETENTION_DAYS`), using a temporary owner key that it deletes afterwards,
5. starts the stack.

For a local trial, set `VALIDATE_HOST=validate.localhost` and `ENKETO_HOST=enketo.localhost`. Caddy then issues certificates from its own local CA, which browsers will warn about.

## Hardening

* **Networks.** Only Caddy has a route to the internet. The app can reach Garage and Caddy and nothing else; Enketo can reach its Redis and Caddy and nothing else. Each service can reach only what it needs.
* **Containers.** The app runs as an unprivileged user with no capabilities and a read-only filesystem, with scratch space in memory at `/tmp`. Every container has a memory limit and may not gain privileges.
* **Uploads.** The app refuses files over `MAX_UPLOAD_MB` with a message. Caddy refuses requests over `MAX_BODY_SIZE` outright, reads each upload in full before passing it to the app, and drops clients that send too slowly.
* **Rate limit.** Each IP address may start `RATE_LIMIT_EVENTS` conversions per `RATE_LIMIT_WINDOW` (default 10 per minute); beyond that Caddy answers 429. Behind a CDN or another proxy, set `trusted_proxies` in `Caddyfile`, or every visitor shares the proxy's address and limit.
* **Converted files.** They share the app's hostname, so Caddy sends them with `nosniff` and a sandboxing Content-Security-Policy on top of Garage's `Content-Disposition: attachment`.
* **Enketo.** Only what previews need is exposed: Caddy answers 404 for `/submission/` and `/api/`.
* **Logs.** Caddy logs every request (`docker compose logs caddy`), with link signatures, preview addresses, cookies and referrers removed.

## Updating

Images are pinned by digest, so `docker compose pull` fetches nothing new until a digest in `docker-compose.yml`, `caddy/Dockerfile` or `../Dockerfile` changes. Dependabot (`.github/dependabot.yml`) proposes those changes, along with Python dependency and GitHub Actions updates. To find a digest by hand, run `docker buildx imagetools inspect <image>:<tag>`. After changing one, run `./setup.sh`.

## Retention

Uploaded files are never stored. Converted forms are kept in Garage until the lifecycle rule deletes them (`S3_RETENTION_DAYS`, default 1; Garage runs expiration once a day). Their links stop working after `S3_URL_EXPIRY` seconds (default 24 hours) regardless. The app signs links with a static Garage key, so links last for the full `S3_URL_EXPIRY`.

Garage's data is therefore disposable; only `.env` needs a backup.

## Enketo

Only Enketo's unauthenticated preview-by-URL (`/preview?form=<XForm URL>`) is used. The linked-server settings and API key are required by Enketo but unused; the key is random and not shared with anything.

Enketo's Content Security Policy is enabled. Its `connect-src` allows the app's hostname, which is where the browser fetches XForms from; Enketo's built-in default policy would block that fetch. Set `ENKETO_IMAGE` to use a different Enketo image, and `ENKETO_MAX_PROCESSES` (default 2) to change its number of worker processes.

To use an existing Enketo instead, remove the `enketo` and `redis` services and the Enketo site from `Caddyfile`, set `ENKETO_HOST` to that Enketo's hostname and re-run `setup.sh` to update the bucket's CORS rule. That Enketo's CSP, if enabled, must allow `connect-src https://<VALIDATE_HOST>`, and it must include Enketo's fix for browsers without native XSLT (enketo/enketo#1645).

## Operations

```sh
docker compose ps                        # status
docker compose logs -f validate          # logs for one service
./setup.sh                               # after an update: rebuild the app and Caddy, and restart
docker compose down                      # stop (data volumes are kept)
```
