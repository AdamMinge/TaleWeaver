#!/usr/bin/env bash
# A compressed pg_dump of the TaleWeaver database, from the production Compose stack.
# Run from anywhere; keeps KEEP_DAYS days (14) of dumps in BACKUP_DIR (backups/).
#   deploy/backup.sh            # prints the new file's path
set -euo pipefail
umask 077  # dumps hold every account and game: readable by this user only
cd "$(dirname "$0")/.."

keep_days="${KEEP_DAYS:-14}"
out="${BACKUP_DIR:-backups}"
mkdir -p "$out"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$out/taleweaver-$stamp.dump"

# Written under a temporary name first: a failed dump never looks like a good one, and
# is removed rather than left behind.
trap 'rm -f "$target.partial"' EXIT
docker compose --env-file .env -f deploy/compose.prod.yml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$target.partial"
mv "$target.partial" "$target"

find "$out" -name 'taleweaver-*.dump' -mtime "+$keep_days" -delete
echo "$target"
