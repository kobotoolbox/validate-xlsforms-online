FROM python:3.13.14-alpine AS build
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

 
FROM python:3.13.14-alpine AS runtime
WORKDIR /usr/src/app
# ODK Validate 2 needs Java 17 or newer; use the newest LTS release.
RUN apk --update --no-cache add openjdk25-jre-headless
COPY --from=build /usr/local /usr/local
COPY . .
RUN DJANGO_SECRET_KEY=collectstatic DJANGO_TMP_HOME=/tmp python manage.py collectstatic --noinput
EXPOSE 8000
VOLUME ["/tmp_home"]
ENV DJANGO_TMP_HOME="/tmp_home"
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "5", "--timeout", "600", "--max-requests", "25", "--max-requests-jitter", "5", "xlsform_prj.wsgi:application"]
