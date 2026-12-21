#!/bin/sh
# Back up the production stack: the database, the vectors and the uploaded files, taken
# together while nothing can write. A backup of only one of them is worth little: a row
# without its file, or vectors of a document that the database no longer knows.
#
#   make prod-backup                     (or: sh deploy/backup.sh [folder])
#
# The app is down for the time of the backup (a few seconds for a small one).
# Writes <folder>/documind-<UTC time>/ with postgres.dump, chroma.tar.gz, uploads.tar.gz
# and MANIFEST. Redis is not saved: it holds only counters, caches and the job queue, and
# the app builds the queue again from the database.
set -eu

# Git Bash on Windows would turn /data into C:/Program Files/Git/data.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
ENV_FILE="${PROD_ENV_FILE:-.env.prod}"
[ -f "$ENV_FILE" ] || { echo "backup: $ENV_FILE not found" >&2; exit 1; }
# PROD_EXTRA_FILE: a second Compose file, as the demo server has one. Without it, the
# last "up" below would start nginx as the first file alone describes it.
compose() {
    docker compose --env-file "$ENV_FILE" -f docker-compose.prod.yml \
        ${PROD_EXTRA_FILE:+-f "$PROD_EXTRA_FILE"} "$@"
}

TARGET="${1:-backups}/documind-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$TARGET"
# A backup holds everything that the app holds. Nobody else may read it.
chmod 700 "$TARGET"

# Whatever happens below, start the app again.
trap 'echo "backup: starting the app again"; compose up --detach --wait --no-build' EXIT

echo "backup: stopping everything that can write"
compose stop frontend api worker

echo "backup: database"
# Custom format (-Fc): compressed, and pg_restore can check and reorder it.
compose exec -T postgres pg_dump -U documind -d documind -Fc > "$TARGET/postgres.dump"
VERSION="$(compose exec -T postgres psql -U documind -d documind -At \
    -c 'SELECT version_num FROM alembic_version' | tr -d '\r')"

echo "backup: vectors"
# ChromaDB must not write while its files are copied.
compose stop chroma
compose run --rm --no-deps -T --entrypoint tar chroma -czf - -C /data . > "$TARGET/chroma.tar.gz"

echo "backup: uploaded files"
compose run --rm --no-deps -T --entrypoint tar api -czf - -C /app/uploads . > "$TARGET/uploads.tar.gz"

{
    echo "created_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "migration=$VERSION"
    (cd "$TARGET" && sha256sum postgres.dump chroma.tar.gz uploads.tar.gz)
} > "$TARGET/MANIFEST"

echo "backup: done: $TARGET"
