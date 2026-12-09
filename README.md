# Overview
XLSForm Online is a Django-based web application that uses pyxform to convert a XLSForm to an ODK XForm and shows the preview of the Form in Enketo Express.

# Run locally

## Install requirements
* Python 3
* Java 17

```
pip install --requirement requirements.txt
export DJANGO_SECRET_KEY=<secret value>
export DJANGO_TMP_HOME=<location for temporary Forms>
export DJANGO_PERSISTENT_HOME=<location for permanent Forms>
python3 manage.py runserver
```

# Run in Docker
```
docker build --tag xlsform-online .
docker run --detach --publish 5001:80 xlsform-online
export DJANGO_SECRET_KEY=<secret value>
export DJANGO_TMP_HOME=<location for temporary Forms>
export DJANGO_PERSISTENT_HOME=<location for permanent Forms>
docker run -e DJANGO_SECRET_KEY=$DJANGO_SECRET_KEY -v $DJANGO_TMP_HOME:/tmp_home -v $DJANGO_PERSISTENT_HOME:/persistent_home -p 8000:8000 xlsform-online
```

# Framing

The app is meant to be served on its own hostname. Every response carries `X-Frame-Options: DENY`, so other sites cannot embed it in an iframe.

# CORS

If you want to call `api/xlsform` from another application, please set the `DJANGO_CORS_ALLOWED_ORIGIN` environment variable. You can provide a comma-separated list of allowed origins, e.g. `https://example.org, http://localhost:5173`. The origin of `DJANGO_ENKETO_URL` is always allowed.

# Enketo preview

Set `DJANGO_ENKETO_URL` to an Enketo Express base URL (e.g. `https://enketo.example.org`) to show a "Preview in browser" button after conversion. It links to Enketo's `/preview?form=<XForm URL>`, which needs no API key. Enketo downloads the XForm from the user's browser, so this server must be reachable at the URL users see, and the Enketo origin is added to the CORS allowlist automatically. If unset, the button is hidden.
# Branding, legal links and analytics

These optional environment variables customize the page. Anything left unset is omitted.

* `DJANGO_SITE_TITLE`: page title; defaults to `XLSForm Online`.
* `DJANGO_TERMS_OF_SERVICE_URL`, `DJANGO_PRIVACY_POLICY_URL`: linked from a footer ("By using this web app, you agree to our..."). The footer is shown only if at least one is set.
* `DJANGO_CLOUDFLARE_ANALYTICS_TOKEN`: Cloudflare Web Analytics site token. The Cloudflare beacon script is loaded only when this is set.
