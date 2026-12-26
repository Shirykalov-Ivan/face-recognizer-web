#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
project=archive-tests-$(date +%s)-$$
tmp=$(mktemp -d)
cleanup() {
  docker compose -p "$project" -f compose.test.yaml down -v --remove-orphans
  rm -rf "$tmp"
}
trap cleanup EXIT
export SECRET_KEY=$(openssl rand -hex 48)
export POSTGRES_PASSWORD=$(openssl rand -hex 24)
docker compose -p "$project" -f compose.test.yaml up -d --wait db
docker compose -p "$project" -f compose.test.yaml build test client
docker compose -p "$project" -f compose.test.yaml run --rm test
docker compose -p "$project" -f compose.test.yaml run --rm client npm test
if [[ -n ${1:-} ]]; then
  gzip -dc "$1" | tar -xf - -C "$tmp" orl_faces/s1/1.pgm
  chmod 644 "$tmp/orl_faces/s1/1.pgm"
  docker run --rm --network none --read-only -v "$PWD/models:/app/models:ro" -v "$tmp/orl_faces/s1/1.pgm:/sample.pgm:ro" "$project-test" python evaluate.py /sample.pgm
fi
