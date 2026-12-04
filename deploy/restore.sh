#!/usr/bin/env bash
# Restore a dump made by backup.sh into the production Compose stack's database.
# The api and worker are stopped meanwhile; everything in the database is replaced.
#   deploy/restore.sh backups/taleweaver-20261204T030000Z.dump
set -euo pipefail
cd "$(dirname "$0")/.."

dump="${1:?usage: deploy/restore.sh <dump file>}"
[ -f "$dump" ] || { echo "no such dump: $dump" >&2; exit 1; }
compose=(docker compose --env-file .env -f deploy/compose.prod.yml)

read -r -p "Replace the TaleWeaver database with $dump? Type yes: " answer
[ "$answer" = "yes" ] || { echo "Nothing changed."; exit 1; }

"${compose[@]}" stop api worker
"${compose[@]}" exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$dump"
"${compose[@]}" start api worker
echo "Restored $dump."
