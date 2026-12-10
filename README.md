# Overview
Validate XLSForms Online is a Django-based web application that uses pyxform to convert an XLSForm to an ODK XForm, checks it with ODK Validate, and shows a preview of the form in Enketo Express.

# Run in production
[`deploy/`](deploy/README.md) runs the complete stack (the app, Enketo, Garage for storage, and Caddy for TLS) on a single machine with Docker Compose. Start there unless you are integrating the app into your own infrastructure, in which case the rest of this file describes each piece.

# Run locally

## Install requirements
* [uv](https://docs.astral.sh/uv/), which installs Python 3.13 if needed
* Java 17 or newer (the Docker image uses Java 25)

```
uv sync
export DJANGO_SECRET_KEY=<secret value>
export DJANGO_TMP_HOME=<location for converted Forms>  # or DJANGO_S3_BUCKET, see Storage
export DJANGO_HTTPS=false  # plain HTTP is for local use only; see Security
uv run manage.py runserver
```

Run the tests with `DJANGO_SECRET_KEY=test DJANGO_TMP_HOME=/tmp uv run manage.py test`.

Dependencies are declared in `pyproject.toml` and pinned, along with everything they depend on, in `uv.lock`. To change one, run `uv add <package>==<version>` (or `uv lock --upgrade-package <package>`) and commit both files.

# Run in Docker
```
docker build --tag validate-xlsforms-online .
export DJANGO_SECRET_KEY=<secret value>
export DJANGO_TMP_HOME=<location for converted Forms>
docker run -e DJANGO_SECRET_KEY=$DJANGO_SECRET_KEY -v $DJANGO_TMP_HOME:/tmp_home -p 8000:8000 validate-xlsforms-online
```

The app runs as user `10001` in the image, so a directory mounted at `/tmp_home` must be writable by that user (`chown 10001 $DJANGO_TMP_HOME`). It writes nowhere else but `/tmp`, so the container can run with a read-only root filesystem, as the Compose files here do. Serve it behind a proxy that terminates TLS; see Security.

# Storage

Uploaded forms are never kept: each upload is converted in a scratch directory that is deleted when the request finishes. Only the converted XForm (and `itemsets.csv`, for forms with external choices) is kept, for as long as its download and preview links need to work. There are two ways to keep them.

## S3 (recommended)

Set `DJANGO_S3_BUCKET`. Converted files are uploaded to the bucket and linked with presigned URLs, so the app keeps nothing on disk and can run as several instances.

* `DJANGO_S3_BUCKET`: bucket name. Takes precedence over `DJANGO_TMP_HOME`.
* `DJANGO_S3_REGION`: the bucket's region. Falls back to `AWS_REGION` / `AWS_DEFAULT_REGION`.
* `DJANGO_S3_URL_EXPIRY`: link lifetime in seconds; defaults to `86400` (24 hours).
* `DJANGO_S3_ENDPOINT_URL`: for S3-compatible servers such as Garage or MinIO, the endpoint the app uploads to, e.g. `http://garage:3900`. Path-style URLs are used when this is set.
* `DJANGO_S3_PUBLIC_ENDPOINT_URL`: the endpoint browsers reach the same server at, if different, e.g. `https://validate.example.org`. Links are signed for this endpoint, so a reverse proxy in front of it must pass the `Host` header through unchanged.

[`deploy/`](deploy/README.md) runs a complete single-machine stack with Garage, Enketo and Caddy.


Credentials come from the usual AWS sources (instance profile, ECS task role, environment). A presigned URL signed with temporary credentials, such as an instance profile's or task role's, stops working when those credentials expire, even if `DJANGO_S3_URL_EXPIRY` has not passed. That can be well under 24 hours, which is fine for links people use right after converting.

Set up the bucket with the AWS CLI:

```sh
BUCKET=validate-xlsforms-online-example
REGION=eu-west-1
ENKETO_ORIGIN=https://enketo.example.org   # scheme and host of DJANGO_ENKETO_URL

# Create a private bucket. (In us-east-1, omit --create-bucket-configuration.)
aws s3api create-bucket --bucket "$BUCKET" --region "$REGION" \
    --create-bucket-configuration LocationConstraint="$REGION"
aws s3api put-public-access-block --bucket "$BUCKET" \
    --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

# Retention: delete converted forms after 1 day. S3 runs expiration once a
# day, so objects can linger up to about a day longer, but their links have
# already expired by then.
aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" \
    --lifecycle-configuration '{
      "Rules": [{
        "ID": "expire-converted-forms",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "Expiration": {"Days": 1}
      }]
    }'

# CORS: Enketo's preview fetches the XForm from the user's browser.
aws s3api put-bucket-cors --bucket "$BUCKET" \
    --cors-configuration "{
      \"CORSRules\": [{
        \"AllowedOrigins\": [\"$ENKETO_ORIGIN\"],
        \"AllowedMethods\": [\"GET\", \"HEAD\"],
        \"MaxAgeSeconds\": 3600
      }]
    }"
```

The app needs to upload objects and to sign links for reading them:

```sh
ROLE=validate-xlsforms-online   # the instance profile's or task's IAM role
aws iam put-role-policy --role-name "$ROLE" --policy-name validate-xlsforms-online-s3 \
    --policy-document "{
      \"Version\": \"2012-10-17\",
      \"Statement\": [{
        \"Effect\": \"Allow\",
        \"Action\": [\"s3:PutObject\", \"s3:GetObject\"],
        \"Resource\": \"arn:aws:s3:::$BUCKET/*\"
      }]
    }"
```

If Enketo sends a Content Security Policy, its `connect-src` must allow `https://<bucket>.s3.<region>.amazonaws.com`.

## Local disk

Otherwise, set `DJANGO_TMP_HOME` to a directory. Converted files are written there and served from `/downloads/`. Each upload first deletes the converted files older than `DJANGO_TMP_RETENTION` seconds (default `86400`, 24 hours), so nothing else needs to clean up. Only directories the app created are deleted.

Local disk only works for a single instance, because a file can only be downloaded from the instance that converted it.

# Hostnames

Set `DJANGO_ALLOWED_HOSTS` to the comma-separated hostnames the app is served as, e.g. `validate.example.org`. Download and preview links are built from the request's `Host` header, and requests for other hosts are refused. Defaults to `localhost,127.0.0.1,[::1]`.

Put the app, and the Enketo that previews its forms, on a domain of their own: not a subdomain of a site that people log in to. Both show content that strangers upload. A page on `tool.example.org` can set cookies for all of `example.org`, and receives any cookies that `app.example.org` has scoped to `example.org`, so a flaw here would reach the sessions of the site next to it.

Behind a TLS-terminating proxy, links are only built with `https://` if gunicorn trusts the proxy's `X-Forwarded-Proto` header: set `FORWARDED_ALLOW_IPS` to the proxy's address (or `*` if nothing but the proxy can reach the app).

# Security

The app takes files from anyone and runs a spreadsheet parser and a Java validator on them, so treat it as exposed and give it nothing worth taking. [`deploy/`](deploy/README.md) applies everything below; for another setup, this is the checklist.

**In the app**

* XForm (`.xml`) uploads with a `DOCTYPE` are refused; no XForm needs one. The image also starts Java with external DTDs, entities and schemas turned off (`docker/java`); outside the image, do the same if you can.
* Uploads over `DJANGO_MAX_UPLOAD_MB` (default `5`) are refused, as are `.xlsx` files whose contents unzip to more than `DJANGO_MAX_UNCOMPRESSED_MB` (default `50`). A conversion uses far more memory and time than the size of the file suggests: a 3 MB workbook can take 250 MB and 15 seconds.
* Messages about the form are shown to the user. Any other failure is logged, and the page says only that conversion failed.
* Pages are sent with a Content-Security-Policy that allows the app's own stylesheet and script and nothing inline. Converted files are sent as downloads, with a sandboxing policy, so a browser never renders one as a page of this site.
* HTTPS is assumed: the CSRF cookie is `Secure` and responses carry `Strict-Transport-Security`. `DJANGO_HTTPS=false` turns both off for plain-HTTP local use.

**Around the app**

* Limit request bodies in the proxy to a little over the app's limit, and have the proxy read the whole upload before passing it on. The app has a handful of workers (`WEB_CONCURRENCY`, default `5`), each converting one form at a time, so slow uploads would otherwise occupy them.
* Limit how many conversions each visitor can start. The app does not do this itself.
* Give the container no privileges, a read-only filesystem, and limits on memory and processes. Allow about 500 MB per worker.
* Give the container no route to anything but its storage. It needs neither the internet nor other internal services.
* Converted files hold whatever was uploaded. If they are served from the app's own hostname, as with an S3-compatible server behind the same proxy, have the proxy add `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox; default-src 'none'` to them.
* An Enketo that serves only previews needs little of what Enketo offers. Expose only what previews use: block `/submission/` and `/api/`, and give it no route to anything but its databases.
* Use hostnames on a domain that hosts nothing people log in to; see Hostnames.

# Framing

The app is meant to be served on its own hostname. Every response carries `X-Frame-Options: DENY`, so other sites cannot embed it in an iframe.

# Enketo preview

Set `DJANGO_ENKETO_URL` to an Enketo Express base URL (e.g. `https://enketo.example.org`) to show a "Preview in browser" button after conversion. It links to Enketo's `/preview?form=<XForm URL>`, which needs no API key. Enketo downloads the XForm from the user's browser, so this server must be reachable at the URL users see, and XForm downloads allow the Enketo origin (and only that origin) via CORS. If unset, the button is hidden.

# Branding, legal links and analytics

These optional environment variables customize the page. Anything left unset is omitted.

* `DJANGO_SITE_TITLE`: page title; defaults to `Validate XLSForms Online`.
* `DJANGO_TERMS_OF_SERVICE_URL`, `DJANGO_PRIVACY_POLICY_URL`: linked from a footer ("By using this web app, you agree to our..."). The footer is shown only if at least one is set.
* `DJANGO_CLOUDFLARE_ANALYTICS_TOKEN`: Cloudflare Web Analytics site token. The Cloudflare beacon script is loaded only when this is set, and the Content-Security-Policy then also allows that script and its reports. Cloudflare does not version the script, so its content cannot be pinned.

# Credits

Based upon https://github.com/getodk/xlsform-online.
