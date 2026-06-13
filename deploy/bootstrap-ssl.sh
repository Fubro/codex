#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT_DIR"

if [[ ! -f .env.production ]]; then
  echo ".env.production not found"
  exit 1
fi

set -a
. ./.env.production
set +a

if [[ -z "${SERVER_NAME:-}" ]]; then
  echo "SERVER_NAME is required"
  exit 1
fi

if [[ -z "${LETSENCRYPT_EMAIL:-}" ]]; then
  echo "LETSENCRYPT_EMAIL is required"
  exit 1
fi

mkdir -p deploy/letsencrypt/conf deploy/letsencrypt/www

docker run --rm \
  -p 80:80 \
  -v "$ROOT_DIR/deploy/letsencrypt/conf:/etc/letsencrypt" \
  -v "$ROOT_DIR/deploy/letsencrypt/www:/var/www/certbot" \
  certbot/certbot:latest certonly \
  --standalone \
  --preferred-challenges http \
  --agree-tos \
  --no-eff-email \
  --email "$LETSENCRYPT_EMAIL" \
  -d "$SERVER_NAME"

echo "certificate issued for $SERVER_NAME"
