#!/bin/bash
set -eu
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set ON_ERROR_STOP=1 --set password="$APP_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE archive_app LOGIN PASSWORD :'password';
GRANT USAGE,CREATE ON SCHEMA public TO archive_app;
SQL
