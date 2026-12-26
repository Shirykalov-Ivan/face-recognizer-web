#!/usr/bin/env bash
# Локальная среда разработки. Для запуска через Docker этот шаг не нужен.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r backend/requirements.txt
(cd frontend && npm ci --no-audit --no-fund --ignore-scripts)
echo 'Зависимости подготовлены'
