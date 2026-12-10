#!/bin/sh
# Prepare and start the stack. Safe to re-run: it only generates secrets that
# are still empty and only creates Garage resources that are missing.
set -eu
cd "$(dirname "$0")"

if [ ! -f .env ]; then
    echo "Copy .env.example to .env and set XLSFORM_HOST and ENKETO_HOST first." >&2
    exit 1
fi

hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

# Fill in empty secrets in .env.
fill() {
    if grep -q "^$1=\$" .env; then
        sed -i "s|^$1=\$|$1=$2|" .env
        echo "Generated $1"
    fi
}
fill DJANGO_SECRET_KEY "$(hex 32)"
fill ENKETO_API_KEY "$(hex 32)"
fill ENKETO_ENCRYPTION_KEY "$(hex 32)"
fill ENKETO_LESS_SECURE_ENCRYPTION_KEY "$(hex 32)"
fill GARAGE_RPC_SECRET "$(hex 32)"
# Garage key IDs are "GK" followed by 24 hex digits; secrets are 64 hex digits.
fill S3_ACCESS_KEY_ID "GK$(hex 12)"
fill S3_SECRET_ACCESS_KEY "$(hex 32)"

set -a
. ./.env
set +a
S3_BUCKET=${S3_BUCKET:-xlsform-files}

garage() { docker compose exec -T -e RUST_LOG=warn garage /garage "$@"; }

echo "Starting Garage..."
docker compose up -d --wait garage

if garage status | grep -q 'NO ROLE ASSIGNED'; then
    node_id=$(garage node id -q | cut -d@ -f1)
    garage layout assign -z dc1 -c "${GARAGE_CAPACITY:-10G}" "$node_id" >/dev/null
    garage layout apply --version 1 >/dev/null
    echo "Assigned Garage storage layout"
fi

if ! garage bucket info "$S3_BUCKET" >/dev/null 2>&1; then
    garage bucket create "$S3_BUCKET" >/dev/null
    echo "Created bucket $S3_BUCKET"
fi

if ! garage key info "$S3_ACCESS_KEY_ID" >/dev/null 2>&1; then
    garage key import --yes -n xlsform "$S3_ACCESS_KEY_ID" "$S3_SECRET_ACCESS_KEY" >/dev/null
    echo "Imported the app's access key"
fi
# The app may read and write objects, but not change bucket settings.
garage bucket allow --read --write "$S3_BUCKET" --key "$S3_ACCESS_KEY_ID" >/dev/null

echo "Building the app and Caddy..."
docker compose build xlsform caddy

# Bucket CORS and lifecycle need an owner key, so use a temporary one.
setup_key="GK$(hex 12)"
setup_secret="$(hex 32)"
garage key import --yes -n setup "$setup_key" "$setup_secret" >/dev/null
trap 'garage key delete --yes "$setup_key" >/dev/null' EXIT
garage bucket allow --owner "$S3_BUCKET" --key "$setup_key" >/dev/null

docker compose run --rm --no-deps -T \
    -e AWS_ACCESS_KEY_ID="$setup_key" \
    -e AWS_SECRET_ACCESS_KEY="$setup_secret" \
    -e ENKETO_ORIGIN="https://$ENKETO_HOST" \
    -e S3_RETENTION_DAYS="${S3_RETENTION_DAYS:-1}" \
    xlsform python - <<'EOF'
import os
import boto3
from botocore.config import Config

s3 = boto3.client(
    's3',
    endpoint_url=os.environ['DJANGO_S3_ENDPOINT_URL'],
    region_name=os.environ['DJANGO_S3_REGION'],
    config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}),
)
bucket = os.environ['DJANGO_S3_BUCKET']
# Enketo's preview fetches the XForm from the user's browser.
s3.put_bucket_cors(Bucket=bucket, CORSConfiguration={'CORSRules': [{
    'AllowedOrigins': [os.environ['ENKETO_ORIGIN']],
    'AllowedMethods': ['GET', 'HEAD'],
    'MaxAgeSeconds': 3600,
}]})
days = int(os.environ['S3_RETENTION_DAYS'])
s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={'Rules': [{
    'ID': 'expire-converted-forms',
    'Status': 'Enabled',
    'Filter': {'Prefix': ''},
    'Expiration': {'Days': days},
}]})
print(f"Bucket {bucket}: CORS for {os.environ['ENKETO_ORIGIN']}, objects expire after {days} day(s)")
EOF

echo "Starting the stack..."
docker compose up -d
docker compose ps --format 'table {{.Service}}\t{{.Status}}'
echo "Validate XLSForms Online: https://$XLSFORM_HOST/"
