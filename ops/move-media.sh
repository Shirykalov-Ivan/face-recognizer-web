#!/usr/bin/env bash
# Перенос одной работающей установки. Исходные данные сохраняются.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
fail() { printf '%s\n' "$*" >&2; exit 1; }

[[ $# == 1 && $1 == /* && -d $1 ]] || fail 'Использование: bash ops/move-media.sh "/абсолютный/путь/к/пустой/папке"'
[[ -f .env && ! -L .env ]] || fail 'Нужен обычный файл .env работающей установки.'
[[ ! -v MEDIA_PATH && ! -v COMPOSE_ENV_FILES ]] || fail 'Уберите MEDIA_PATH и COMPOSE_ENV_FILES из окружения терминала.'
exec 9<.
flock -n 9 || fail 'Другая операция обслуживания уже выполняется.'
dest=$(realpath -e -- "$1")
[[ $dest != / && $dest != "$PWD" && $dest != "$PWD/"* ]] || fail 'Выберите отдельный каталог вне проекта.'
[[ $dest != *:* && $dest != *"'"* && $dest != *'$'* && $dest != *'\'* && $dest != *$'\n'* && $dest != *$'\r'* ]] || fail 'Недопустимый символ в пути.'
running=$(docker compose ps --status running --services)
for service in db api worker web; do
  grep -qx "$service" <<< "$running" || fail 'Сначала запустите обновлённую установку с прежним хранилищем.'
done
current=$(docker compose config --environment | sed -n 's/^MEDIA_PATH=//p')
if [[ -n $current ]]; then
  current=$(realpath -e -- "$current")
  [[ $dest != "$current" && $dest != "$current/"* && $current != "$dest/"* ]] || fail 'Исходный и целевой каталоги пересекаются.'
fi
# Сверяем источник в работающих контейнерах и в текущей конфигурации.
source_id=$(docker compose run --rm --no-deps -T api stat -c '%d:%i' /private)
for service in api worker; do
  active=$(docker compose exec -T "$service" stat -c '%d:%i' /private)
  [[ -n $source_id && $source_id == "$active" ]] || fail 'Текущее подключение отличается от .env. Верните прежний MEDIA_PATH.'
done

env_hash=$(sha256sum .env)
next=$(mktemp .env.move.XXXXXXXX)
state=preparing
finish() {
  local result=$?
  trap - EXIT
  if [[ $state == copying && -f $next ]]; then
    echo 'Перенос прерван. Запускаю прежние контейнеры. Проверьте неполную копию перед повтором.' >&2
    docker compose start api worker web || echo 'Проверьте docker compose ps и запустите bash ops/start.sh.' >&2
  elif [[ $state != preparing && $state != done ]]; then
    echo 'В .env уже выбран проверенный новый каталог. Завершите запуск через bash ops/start.sh.' >&2
  fi
  rm -f -- "$next"
  exit "$result"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
awk '!/^[[:space:]]*(export[[:space:]]+)?MEDIA_PATH[[:space:]]*=/' .env > "$next"
printf "MEDIA_PATH='%s'\n" "$dest" >> "$next"
docker compose --env-file "$next" config --quiet
resolved=$(docker compose --env-file "$next" config --environment | sed -n 's/^MEDIA_PATH=//p')
[[ $resolved == "$dest" ]] || fail 'Compose не смог прочитать новый путь.'

# Проверяем новое подключение до простоя и ещё раз перед копированием.
docker compose --env-file "$next" run --rm --no-deps -T api sh -ec '
  test -r /private && test -w /private && test -x /private
  files=$(ls -A /private)
  test -z "$files"
' || fail 'Нужен пустой каталог с доступом на запись для UID 12000. Приложение продолжает работать.'

echo 'Останавливаю веб-интерфейс и обработку. База остаётся запущенной.'
state=copying
docker compose stop -t 60 web api worker
docker compose run --rm --no-deps -T -v "$dest:/destination" api \
  python manage.py verify_storage --copy-to /destination
docker compose --env-file "$next" run --rm --no-deps -T api python manage.py verify_storage --startup
[[ $(sha256sum .env) == "$env_hash" ]] || fail 'Во время переноса файл .env изменился.'
mv -f -- "$next" .env
state=switched
docker compose up -d --no-build --no-deps --force-recreate api worker
docker compose up -d --no-build --no-deps --force-recreate web
state=done
printf 'Готово. Новое хранилище — %s. Прежнее хранилище сохранено (%s).\n' "$dest" "${current:-том media}"
