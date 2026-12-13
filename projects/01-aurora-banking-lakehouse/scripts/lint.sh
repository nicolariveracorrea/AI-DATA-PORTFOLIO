#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PYTHON="${PYTHON:-python}"

echo "[lint] compileall"
"$PYTHON" -m compileall -q aurora tests aws/glue scripts

echo "[lint] ruff check"
"$PYTHON" -m ruff check --no-cache aurora tests aws/glue scripts

echo "[lint] ruff format --check"
"$PYTHON" -m ruff format --check --no-cache aurora tests aws/glue scripts

echo "[lint] bash syntax"
for file in scripts/*.sh; do
    bash -n "$file"
done

echo "[lint] non-empty SQL files"
for file in sql/*.sql; do
    test -s "$file"
done

if command -v terraform >/dev/null 2>&1; then
    echo "[lint] terraform fmt -check"
    terraform fmt -check -recursive aws/terraform
else
    echo "[lint] terraform not installed; skipping terraform fmt (validated separately with terraform CLI)"
fi

echo "[lint] OK"
