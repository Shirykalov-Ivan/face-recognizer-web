#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ ! -e .env ]]; then
  sed -e "s/^SECRET_KEY=.*/SECRET_KEY=$(openssl rand -hex 48)/" \
      -e "s/^DB_PASSWORD=.*/DB_PASSWORD=$(openssl rand -hex 32)/" \
      -e "s/^APP_PASSWORD=.*/APP_PASSWORD=$(openssl rand -hex 32)/" .env.example > .env
fi
mkdir -p certs
if [[ ! -e certs/key.pem && ! -e certs/fullchain.pem ]]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 90 -subj '/CN=localhost' \
   -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
   -keyout certs/key.pem -out certs/fullchain.pem
fi
docker compose config --quiet
media=$(docker compose config --environment | sed -n 's/^MEDIA_PATH=//p')
if [[ -n $media ]]; then
  if [[ $media != /* || ! -d $media || $media == *:* || $media == *$'\n'* ]]; then
    echo 'MEDIA_PATH должен указывать на существующий каталог по абсолютному пути.' >&2
    exit 1
  fi
  path=$(realpath -e -- "$media")
  if [[ $path == / || $path == "$PWD" || $path == "$PWD/"* ]]; then
    echo 'Выберите отдельный каталог для фото вне дерева проекта.' >&2
    exit 1
  fi
fi
