#!/usr/bin/env bash
# Выполнять из корня проекта в согласованное окно обслуживания.
set -euo pipefail
umask 077
exec 9<.
flock -n 9 || { echo "Другая операция обслуживания уже выполняется." >&2; exit 1; }
: "${BACKUP_KEY_FILE:?Укажите отдельный файл с паролем}"
test -s "$BACKUP_KEY_FILE"
command -v gpg >/dev/null
mkdir -p backups
dir=$(mktemp -d backups/.snapshot.XXXXXXXX)
trap 'rm -rf -- "$dir"; docker compose start api worker web' EXIT
docker compose stop web api worker
docker compose exec -T db pg_dump -U postgres --no-owner --no-acl -Fc archive > "$dir/database.dump"
docker compose run --rm --no-deps -T api tar cf - -C / private journal > "$dir/files.tar"
(cd "$dir" && sha256sum database.dump files.tar > checksums)
name="backups/archive-$(date -u +%Y%m%dT%H%M%SZ).tar.gpg"
tar cf - -C "$dir" . | gpg --batch --pinentry-mode loopback --passphrase-file "$BACKUP_KEY_FILE" --symmetric --cipher-algo AES256 -o "$name.part"
mv "$name.part" "$name"
days=$(docker compose exec -T db psql -XAt -U postgres archive -c 'SELECT CASE WHEN count(*)=count(backup_days) THEN max(backup_days) END FROM archives')
if [[ $days =~ ^[1-9][0-9]*$ ]]; then
  find backups -maxdepth 1 -name 'archive-????????T??????Z.tar.gpg' -type f -mtime "+$days" -delete
fi
printf 'Готово %s\n' "$name"
