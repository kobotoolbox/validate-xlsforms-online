# Standalone deployment

A Docker Compose stack that runs Validate XLSForms Online with everything it needs on one machine:

| Service | Image | Role |
|---|---|---|
| `caddy` | `caddy:2` | TLS (automatic Let's Encrypt certificates) and routing for both hostnames |
| `xlsform` | built from this repository | The app (gunicorn), storing converted forms in Garage |
| `enketo` | `ghcr.io/kobotoolbox/ee-extra-widgets:latest` | Enketo Express, for "Preview in browser" |
| `redis-main`, `redis-cache` | `redis:7-alpine` | Enketo's databases |
| `garage` | `dxflrs/garage:v2.6.0` | Single-node S3-compatible storage for converted forms |

Only Caddy is exposed (ports 80 and 443). Converted forms are served from Garage through Caddy at `https://<XLSFORM_HOST>/<S3_BUCKET>/...` with presigned, expiring links, so Enketo only ever fetches from the XLSForm hostname. Caddy passes only reads through to Garage; the app uploads to Garage directly on the internal network.

## Requirements

* Docker with the Compose plugin.
* Two DNS names pointing at the machine, e.g. `xlsform.example.org` and `enketo.example.org`.
* Ports 80 and 443 reachable from the internet, for Let's Encrypt and for users.
* 1–2 GB of memory. The stack idles at about 400 MB, and ODK Validate starts a Java process for each conversion that is in progress.

## Setup

```sh
cd deploy
cp .env.example .env
$EDITOR .env        # set XLSFORM_HOST and ENKETO_HOST
./setup.sh
```

`setup.sh` is safe to re-run. It:

1. fills every empty secret in `.env` with a random value (keep `.env` private, and back it up),
2. starts Garage and, if needed, assigns its storage layout, creates the bucket and imports the app's access key (read and write on the bucket only),
3. builds the app image,
4. sets the bucket's CORS rule (GET and HEAD from the Enketo origin) and lifecycle rule (delete objects after `S3_RETENTION_DAYS`), using a temporary owner key that it deletes afterwards,
5. starts the stack.

For a local trial, set `XLSFORM_HOST=xlsform.localhost` and `ENKETO_HOST=enketo.localhost`. Caddy then issues certificates from its own local CA, which browsers will warn about.

## Retention

Uploaded files are never stored. Converted forms are kept in Garage until the lifecycle rule deletes them (`S3_RETENTION_DAYS`, default 1; Garage runs expiration once a day). Their links stop working after `S3_URL_EXPIRY` seconds (default 24 hours) regardless. The app signs links with a static Garage key, so links last for the full `S3_URL_EXPIRY`.

Garage's data is therefore disposable; only `.env` needs a backup.

## Enketo

Only Enketo's unauthenticated preview-by-URL (`/preview?form=<XForm URL>`) is used. The linked-server settings and API key are required by Enketo but unused; the key is random and not shared with anything.

Enketo's Content Security Policy is enabled. Its `connect-src` allows the XLSForm hostname, which is where the browser fetches XForms from; Enketo's built-in default policy would block that fetch. Set `ENKETO_IMAGE` to use a different Enketo image, and `ENKETO_MAX_PROCESSES` (default 2) to change its number of worker processes.

To use an existing Enketo instead, remove the `enketo` and Redis services and the Enketo site from `Caddyfile`, set `ENKETO_HOST` to that Enketo's hostname and re-run `setup.sh` to update the bucket's CORS rule. That Enketo's CSP, if enabled, must allow `connect-src https://<XLSFORM_HOST>`, and it must include Enketo's fix for browsers without native XSLT (enketo/enketo#1645).

## Operations

```sh
docker compose ps                     # status
docker compose logs -f xlsform        # logs for one service
docker compose pull && ./setup.sh     # update images, rebuild the app and restart
docker compose down                   # stop (data volumes are kept)
```
