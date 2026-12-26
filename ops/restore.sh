#!/usr/bin/env bash
# Только для нового изолированного проекта Compose с пустыми томами.
set -euo pipefail
umask 077
: "${COMPOSE_PROJECT_NAME:?Укажите имя нового стенда}"
: "${BACKUP_KEY_FILE:?Укажите отдельный файл с паролем}"
test "$COMPOSE_PROJECT_NAME" != employee-photo-web
test -s "$1"
test -f "$2"
if [[ -n $(docker compose ps -aq) ]]; then echo 'Нужен новый пустой стенд'; exit 1; fi
mkdir -p backups
dir=$(mktemp -d backups/.restore.XXXXXXXX)
trap 'rm -rf -- "$dir"' EXIT
gpg --batch --pinentry-mode loopback --passphrase-file "$BACKUP_KEY_FILE" --decrypt "$1" | tar xf - -C "$dir"
(cd "$dir" && sha256sum -c checksums)
docker compose up -d --wait db
test "$(docker compose exec -T db psql -XAt -U postgres archive -c "SELECT count(*) FROM pg_tables WHERE schemaname='public'")" = 0
docker compose run --rm --no-deps -T api sh -c 'test -z "$(ls -A /private)" && test -z "$(ls -A /journal)"'
docker compose exec -T db pg_restore --exit-on-error --no-comments --no-owner --no-acl --role=archive_app -U postgres -d archive < "$dir/database.dump"
docker compose run --rm --no-deps -T api tar xf - --no-same-owner --no-overwrite-dir -C / < "$dir/files.tar"
docker compose run --rm --no-deps -T api sh -c 'cat > /journal/deletions.jsonl && python manage.py cleanup --replay /journal/deletions.jsonl' < "$2"
docker compose run --rm --no-deps -T api python manage.py verify_storage
echo 'Стенд восстановлен. Веб-доступ остаётся закрытым.'
