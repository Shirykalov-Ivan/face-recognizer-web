#!/usr/bin/env bash
# Isolated test bench for Ubuntu 24.04 / Mint 22 with PostgreSQL 16 and local Chrome.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
umask 077
mkdir -p .qa-cache
exec > >(tee .qa-cache/check.log) 2>&1
work=$(mktemp -d /tmp/photo-qa.XXXXXXXX)
bin="$work/usr/lib/postgresql/16/bin"
export PATH="$root/.venv/bin:$bin:$PATH" PYTHONPATH="$root/backend"
export PGHOST="$work" PGPORT=54981 PGUSER=postgres PGDATABASE=postgres
unset PGSERVICE PGOPTIONS PGHOSTADDR PGSSLMODE PGPASSWORD CALIBRATION INSECURE_DEV
export POSTGRES_HOST="$PGHOST" POSTGRES_PORT="$PGPORT" POSTGRES_USER=archive_app POSTGRES_DB=archive_test
export MEDIA_ROOT="$work/media" DELETIONS="$work/journal.jsonl" INTEGRATION=1 CONCURRENT_TESTS=1
export ALLOWED_HOSTS=127.0.0.1,localhost,testserver OPENBLAS_NUM_THREADS=1
export SECRET_KEY="$(openssl rand -hex 48)" ACCOUNT_PASSWORD="$(openssl rand -hex 22)" POSTGRES_PASSWORD="$(openssl rand -hex 22)"
pids=()
stop_apps() {
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
  pids=()
}
cleanup() {
  rc=$?
  trap - EXIT
  stop_apps
  if [[ -f $work/db/postmaster.pid ]]; then "$bin/pg_ctl" -D "$work/db" -m fast -w stop || return 1; fi
  rm -rf -- "$work"
  echo "Завершено. Код $rc"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT TERM
echo "Проверка изолированной копии $(date -Iseconds)"
command -v google-chrome
test -x .venv/bin/python && test -x frontend/node_modules/.bin/playwright || { echo 'Сначала нужны зависимости ops/prepare.sh'; exit 1; }
sha256sum -c manifest.sha256
# Only signed repository metadata already installed on this machine is trusted.
unpack_ubuntu() {
  local name=$1 hash rel dest base
  read -r hash rel < <(apt-cache show "$name" | awk '/^Filename:/{f=$2} /^SHA256:/ && f {print $2, f;exit}') || return 1
  [[ $hash =~ ^[0-9a-f]{64}$ && $rel == pool/* ]] || return 1
  dest="$root/.qa-cache/$name.deb"
  for base in archive.ubuntu.com security.ubuntu.com; do
    if [[ ! -f $dest ]] || ! echo "$hash  $dest" | sha256sum --status -c -; then
      curl -fsSL --connect-timeout 8 --max-time 35 "https://$base/ubuntu/$rel" -o "$dest.part" || continue
      echo "$hash  $dest.part" | sha256sum --status -c - || continue
      mv "$dest.part" "$dest"
    fi
    dpkg-deb -x "$dest" "$work/deb-$name" || return 1
    cp -a "$work/deb-$name/usr/." "$work/usr/" || return 1
    return 0
  done
  return 1
}
mkdir -p "$work/usr/lib/postgresql" "$work/usr/share/postgresql"
cp -a /usr/lib/postgresql/16 "$work/usr/lib/postgresql/"
cp -a /usr/share/postgresql/16 "$work/usr/share/postgresql/"
if [[ ! -f $work/usr/lib/postgresql/16/lib/vector.so ]]; then
  unpack_ubuntu postgresql-16-pgvector || { echo 'Не удалось получить пакет pgvector'; exit 1; }
fi
"$bin/initdb" -D "$work/db" -U postgres --locale=C.UTF-8 -A trust --no-sync >/dev/null
"$bin/pg_ctl" -D "$work/db" -l "$work/pg.log" -o "-h '' -p $PGPORT -k $work" -w start
newdb() {
  "$bin/createdb" "$1"
  if [[ $1 == archive_test ]]; then
    POSTGRES_DB="$1" POSTGRES_USER=postgres APP_PASSWORD="$POSTGRES_PASSWORD" bash ops/init-db.sh
  else
    "$bin/psql" -X -v ON_ERROR_STOP=1 -d "$1" -c 'CREATE EXTENSION vector; GRANT USAGE,CREATE ON SCHEMA public TO archive_app'
  fi
  "$bin/psql" -XAt -d "$1" -c "select version(),extversion from pg_extension where extname='vector'"
}
newdb archive_test
python backend/manage.py migrate --noinput
failed=0
python -m unittest discover -s backend/tests -v || failed=1
echo 'Замер на синтетических кадрах'
newdb benchmark_test
POSTGRES_DB=benchmark_test python backend/manage.py migrate --noinput >/dev/null
POSTGRES_DB=benchmark_test python backend/manage.py create_account bench
POSTGRES_DB=benchmark_test python backend/benchmark.py || failed=1
POSTGRES_DB=benchmark_test python backend/benchmark_catalog.py || failed=1
echo 'Сборка веб-клиента'
(cd frontend; node_modules/.bin/tsc --noEmit; node_modules/.bin/vite build --outDir "$work/site" --emptyOutDir; node --test tests/*.test.mjs)
export POSTGRES_DB=browser_test
newdb "$POSTGRES_DB"
unset INTEGRATION CONCURRENT_TESTS
export MEDIA_ROOT="$work/browser-media" DELETIONS="$work/browser-journal"
python backend/manage.py migrate --noinput >/dev/null
python backend/manage.py create_account browser --admin
python backend/manage.py create_account qa-password
export DISPOSABLE_ACCOUNT=1
freeport() { python -c "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1])"; }
port=$(freeport)
www=$(freeport)
export XDG_RUNTIME_DIR="$work"
export CHROME_PATH="$(command -v google-chrome)"
if unpack_ubuntu nginx; then
  echo 'Проверка HTTPS через Nginx'
  export WEB_URL="https://127.0.0.1:$www"
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=localhost' -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" -keyout "$work/key.pem" -out "$work/fullchain.pem" 2>/dev/null
  sed -e "s|user nginx;|pid $work/nginx.pid;|" -e 's/worker_processes auto/worker_processes 1/' \
    -e "s|include /etc/nginx/mime.types;|types { text/html html; text/css css; application/javascript js; } client_body_temp_path $work/client; proxy_temp_path $work/proxy; fastcgi_temp_path $work/fastcgi; uwsgi_temp_path $work/uwsgi; scgi_temp_path $work/scgi;|" \
    -e "s|listen 443 |listen 127.0.0.1:$www |;s|/certs/|$work/|g;s|/usr/share/nginx/html|$work/site|g;s|api:8000|127.0.0.1:$port|g" frontend/nginx.conf > "$work/nginx.conf"
  "$work/usr/sbin/nginx" -p "$work/" -c "$work/nginx.conf" -e stderr -g 'daemon off;' &
  pids+=("$!")
else
  echo 'Nginx недоступен. Проверка через Vite по HTTP'
  export INSECURE_DEV=1 WEB_URL="http://127.0.0.1:$www"
  (cd frontend; API_PORT="$port" exec node_modules/.bin/vite preview --port "$www" --strictPort --host 127.0.0.1 --outDir "$work/site") &
  pids+=("$!")
fi
python backend/manage.py worker &
pids+=("$!")
gunicorn config.wsgi:application --no-control-socket --bind "127.0.0.1:$port" --workers 2 --threads 3 --timeout 90 &
pids+=("$!")
for i in {1..30}; do curl -kfSs "$WEB_URL/api/v1/session" -o /dev/null 2>/dev/null && break; sleep 1; done
curl -kfSs "$WEB_URL/api/v1/session" -o /dev/null
(cd frontend; node_modules/.bin/playwright test --reporter=list --output "$work/results") || failed=1
stop_apps
echo 'Проверка дампа, восстановления и оригиналов'
python backend/manage.py verify_storage
"$bin/pg_dump" --no-owner --no-acl -Fc "$POSTGRES_DB" > "$work/test.dump"
newdb restored_test
"$bin/pg_restore" --exit-on-error --no-comments --no-owner --no-acl --role=archive_app -U postgres -d restored_test < "$work/test.dump"
mkdir "$work/restored"
python backend/manage.py verify_storage --copy-to "$work/restored"
export POSTGRES_DB=restored_test MEDIA_ROOT="$work/restored"
python backend/manage.py verify_storage
signed=$("$bin/psql" -XAt -d restored_test -c "SELECT count(*) FROM faces WHERE employee_id IS NOT NULL")
echo "Подтверждённых лиц после восстановления $signed"
[[ "$signed" == 1 ]] || failed=1
echo 'Повторное применение журнала удалений на копии'
"$bin/psql" -XAt -d restored_test -c "SELECT json_build_array(archive_id,'photo',id) FROM photos" > "$work/journal-copy"
echo '[999999999,"face",999999999]' >> "$work/journal-copy"
for pass in 1 2; do python backend/manage.py cleanup --replay "$work/journal-copy"; done
python backend/manage.py verify_storage
[[ $("$bin/psql" -XAt -d restored_test -c 'SELECT count(*) FROM photos') == 0 ]] || failed=1
[[ -z $(find "$work/restored" -type f -print -quit) ]] || failed=1
exit "$failed"
