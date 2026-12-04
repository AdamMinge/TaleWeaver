#!/usr/bin/env bash
# Restore a dump made by backup.sh into the production Compose stack's database.
# A safety dump of the current database is made first. The api and worker are stopped
# meanwhile and always started again, however the restore ends.
#   deploy/restore.sh backups/taleweaver-20261204T030000Z.dump
set -euo pipefail
cd "$(dirname "$0")/.."

dump="${1:?usage: deploy/restore.sh <dump file>}"
[ -f "$dump" ] || { echo "no such dump: $dump" >&2; exit 1; }
compose=(docker compose --env-file .env -f deploy/compose.prod.yml)

read -r -p "Replace the TaleWeaver database with $dump? Type yes: " answer
[ "$answer" = "yes" ] || { echo "Nothing changed."; exit 1; }

echo "Safety dump of the current database first:"
deploy/backup.sh

"${compose[@]}" stop api worker
trap '"${compose[@]}" start api worker' EXIT

# An empty schema, then the dump in one transaction: it applies whole or not at all, and
# nothing newer than the dump (a table a later migration added) survives to clash.
"${compose[@]}" exec -T db sh -c \
  'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'
"${compose[@]}" exec -T db sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error --single-transaction' < "$dump"
echo "Restored $dump."
