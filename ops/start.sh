#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker info --format '{{.ServerVersion}}' >/dev/null || { echo "Проверьте доступ к Docker в обычном терминале"; exit 1; }
bash ops/init.sh
docker compose build api web
docker compose up -d --no-build
docker compose exec api python manage.py create_account admin --admin --if-no-admin
docker compose ps
