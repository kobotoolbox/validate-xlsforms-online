FROM python:3.13.14-alpine@sha256:399babc8b49529dabfd9c922f2b5eea81d611e4512e3ed250d75bd2e7683f4b0 AS build
COPY --from=ghcr.io/astral-sh/uv:0.10.6@sha256:2f2ccd27bbf953ec7a9e3153a4563705e41c852a5e1912b438fc44d88d6cb52c /uv /bin/
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache


FROM python:3.13.14-alpine@sha256:399babc8b49529dabfd9c922f2b5eea81d611e4512e3ed250d75bd2e7683f4b0 AS runtime
WORKDIR /usr/src/app
# ODK Validate 2 needs Java 17 or newer; use the newest LTS release.
RUN apk --update --no-cache add openjdk25-jre-headless
# The app converts untrusted files, so it runs as an unprivileged user and
# needs to write only to /tmp and, with local storage, to /tmp_home.
RUN adduser -D -H -u 10001 app && mkdir /tmp_home && chown app:app /tmp_home
COPY --from=build /opt/venv /opt/venv
# /usr/local/bin comes before /usr/bin, so this wraps the real java.
COPY docker/java /usr/local/bin/java
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
COPY . .
RUN DJANGO_SECRET_KEY=collectstatic DJANGO_TMP_HOME=/tmp python manage.py collectstatic --noinput \
    && python -m compileall -q xlsform_app xlsform_prj
EXPOSE 8000
VOLUME ["/tmp_home"]
ENV DJANGO_TMP_HOME="/tmp_home"
# Number of gunicorn workers, which is also the number of forms converted at once.
ENV WEB_CONCURRENCY=5
USER app
# A conversion gets 120 seconds (ODK Validate stops itself after 100). Worker
# heartbeat files go to /dev/shm, so the root filesystem can be read-only.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--timeout", "120", "--worker-tmp-dir", "/dev/shm", "--max-requests", "25", "--max-requests-jitter", "5", "xlsform_prj.wsgi:application"]
