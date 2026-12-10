"""Where converted forms are kept for their download and preview links.

Two backends:

- S3 (DJANGO_S3_BUCKET set): files are uploaded to the bucket and linked
  with presigned URLs that expire after DJANGO_S3_URL_EXPIRY seconds. A
  bucket lifecycle rule deletes the objects; see the README.
- Local (otherwise): files are copied under DJANGO_TMP_HOME and served by
  the app's /downloads/ view. Each upload first deletes the files that are
  older than DJANGO_TMP_RETENTION seconds.
"""
import os
import re
import shutil
import time
import uuid
from functools import cache
from urllib.parse import quote

from django.conf import settings

CONTENT_TYPES = {
    '.xml': 'application/xml',
    '.csv': 'text/csv',
}


def content_type(name):
    return CONTENT_TYPES.get(os.path.splitext(name)[1], 'application/octet-stream')


def content_disposition(name):
    return "attachment; filename*=UTF-8''" + quote(name)


def publish(request, paths):
    """Store the files at `paths` and return {basename: download URL}."""
    # Unguessable, since anyone with a link can download the file.
    directory = uuid.uuid4().hex
    if settings.S3_BUCKET:
        return _publish_s3(directory, paths)
    return _publish_local(request, directory, paths)


def _prune_local():
    """Delete converted forms older than TMP_RETENTION.

    Only directories this module made (named with 32 hex digits) are touched,
    so nothing else is lost if DJANGO_TMP_HOME points at a shared directory.
    """
    cutoff = time.time() - settings.TMP_RETENTION
    try:
        entries = list(os.scandir(settings.TMP_HOME))
    except OSError:
        return
    for entry in entries:
        try:
            if (re.fullmatch('[0-9a-f]{32}', entry.name)
                    and entry.is_dir(follow_symlinks=False)
                    and entry.stat(follow_symlinks=False).st_mtime < cutoff):
                shutil.rmtree(entry.path, ignore_errors=True)
        except OSError:
            pass  # Another worker deleted it first.


def _publish_local(request, directory, paths):
    _prune_local()
    destination = os.path.join(settings.TMP_HOME, directory)
    os.makedirs(destination)
    base_url = request.build_absolute_uri('./downloads/') + directory + '/'
    urls = {}
    for path in paths:
        name = os.path.basename(path)
        shutil.copy(path, destination)
        urls[name] = base_url + quote(name)
    return urls


@cache
def _s3_client(endpoint_url):
    import boto3
    from botocore.config import Config

    # AWS: virtual-hosted URLs (https://<bucket>.s3.<region>.amazonaws.com/).
    # Other S3-compatible servers: path-style URLs (<endpoint>/<bucket>/).
    addressing_style = 'path' if endpoint_url else 'virtual'
    return boto3.client(
        's3',
        endpoint_url=endpoint_url or None,
        region_name=settings.S3_REGION or None,
        config=Config(signature_version='s3v4', s3={'addressing_style': addressing_style}),
    )


def _publish_s3(directory, paths):
    client = _s3_client(settings.S3_ENDPOINT_URL)
    # Signatures cover the host, so links are signed for the endpoint that
    # browsers use, which may differ from the one the app uploads to.
    signer = _s3_client(settings.S3_PUBLIC_ENDPOINT_URL or settings.S3_ENDPOINT_URL)
    urls = {}
    for path in paths:
        name = os.path.basename(path)
        key = f'{directory}/{name}'
        with open(path, 'rb') as body:
            client.put_object(
                Bucket=settings.S3_BUCKET,
                Key=key,
                Body=body,
                ContentType=content_type(name),
                ContentDisposition=content_disposition(name),
            )
        urls[name] = signer.generate_presigned_url(
            'get_object',
            Params={'Bucket': settings.S3_BUCKET, 'Key': key},
            ExpiresIn=settings.S3_URL_EXPIRY,
        )
    return urls
