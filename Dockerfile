FROM python:3.13.14-alpine AS build
COPY --from=ghcr.io/astral-sh/uv:0.10.6 /uv /bin/
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache


FROM python:3.13.14-alpine AS runtime
WORKDIR /usr/src/app
# ODK Validate 2 needs Java 17 or newer; use the newest LTS release.
RUN apk --update --no-cache add openjdk25-jre-headless
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY . .
RUN DJANGO_SECRET_KEY=collectstatic DJANGO_TMP_HOME=/tmp python manage.py collectstatic --noinput
EXPOSE 8000
VOLUME ["/tmp_home"]
ENV DJANGO_TMP_HOME="/tmp_home"
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "5", "--timeout", "600", "--max-requests", "25", "--max-requests-jitter", "5", "xlsform_prj.wsgi:application"]
