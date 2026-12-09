"""Where converted forms are kept for their download and preview links.

Two backends:

- S3 (DJANGO_S3_BUCKET set): files are uploaded to the bucket and linked
  with presigned URLs that expire after DJANGO_S3_URL_EXPIRY seconds. A
  bucket lifecycle rule deletes the objects; see the README.
- Local (otherwise): files are copied under DJANGO_TMP_HOME and served by
  the app's /downloads/ view. Something outside the app must delete them.
"""
import os
import shutil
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


def _publish_local(request, directory, paths):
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
def _s3_client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        's3',
        region_name=settings.S3_REGION or None,
        config=Config(signature_version='s3v4', s3={'addressing_style': 'virtual'}),
    )


def _publish_s3(directory, paths):
    client = _s3_client()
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
        urls[name] = client.generate_presigned_url(
            'get_object',
            Params={'Bucket': settings.S3_BUCKET, 'Key': key},
            ExpiresIn=settings.S3_URL_EXPIRY,
        )
    return urls
