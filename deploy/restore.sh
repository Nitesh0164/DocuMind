#!/bin/sh
# Put a backup of deploy/backup.sh back: the database, the vectors and the uploaded files,
# all three from the same moment. EVERYTHING that the stack holds now is replaced.
#
#   make prod-restore from=backups/documind-20270101T120000Z
#   (or: RESTORE_CONFIRM=replace-everything sh deploy/restore.sh <folder>)
#
# The database is restored next to the old one and swapped in only when it is complete.
# The files and vectors are replaced after that. If a later step fails, run it again:
# every step can be repeated.
set -eu

export MSYS_NO_PATHCONV=1

SOURCE="${1:?usage: sh deploy/restore.sh <backup folder>}"
SOURCE="$(cd "$SOURCE" && pwd)"
cd "$(dirname "$0")/.."
ENV_FILE="${PROD_ENV_FILE:-.env.prod}"
[ -f "$ENV_FILE" ] || { echo "restore: $ENV_FILE not found" >&2; exit 1; }
# PROD_EXTRA_FILE: a second Compose file, as the demo server has one. Without it, the
# last "up" below would start nginx as the first file alone describes it.
compose() {
    docker compose --env-file "$ENV_FILE" -f docker-compose.prod.yml \
        ${PROD_EXTRA_FILE:+-f "$PROD_EXTRA_FILE"} "$@"
}
sql() { compose exec -T postgres psql -U documind -d postgres -v ON_ERROR_STOP=1 -q "$@"; }

if [ "${RESTORE_CONFIRM:-}" != "replace-everything" ]; then
    echo "restore: this replaces all data of the stack with $SOURCE" >&2
    echo "restore: set RESTORE_CONFIRM=replace-everything to go on" >&2
    exit 1
fi

echo "restore: checking the files of the backup"
# A damaged or half-copied backup must stop here, before anything is replaced.
(cd "$SOURCE" && grep -E '^[0-9a-f]{64} ' MANIFEST | sha256sum -c -)

echo "restore: stopping everything that can read or write"
compose stop frontend api worker chroma
compose up --detach --wait --no-build postgres redis

echo "restore: database"
sql -c 'DROP DATABASE IF EXISTS documind_restore WITH (FORCE)' \
    -c 'CREATE DATABASE documind_restore OWNER documind'
# --exit-on-error: a broken backup must not become a half-filled database.
compose exec -T postgres pg_restore -U documind -d documind_restore \
    --no-owner --exit-on-error < "$SOURCE/postgres.dump"
# Only now is the old database touched: two renames, then it is dropped.
sql -c 'DROP DATABASE IF EXISTS documind_old WITH (FORCE)' \
    -c 'ALTER DATABASE documind RENAME TO documind_old' \
    -c 'ALTER DATABASE documind_restore RENAME TO documind' \
    -c 'DROP DATABASE documind_old WITH (FORCE)'

echo "restore: vectors"
compose run --rm --no-deps -T --entrypoint sh chroma -c \
    'find /data -mindepth 1 -delete && tar -xzf - -C /data' < "$SOURCE/chroma.tar.gz"

echo "restore: uploaded files"
compose run --rm --no-deps -T --entrypoint sh api -c \
    'find /app/uploads -mindepth 1 -delete && tar -xzf - -C /app/uploads' < "$SOURCE/uploads.tar.gz"

echo "restore: forgetting saved answers, counters and queued jobs"
# They belong to the data that was just replaced. The app queues waiting work again
# from the database.
compose exec -T redis sh -c \
    'REDISCLI_AUTH="$(cat /run/secrets/redis_password)" redis-cli FLUSHALL' > /dev/null

echo "restore: starting the app (the migrations bring an older backup up to date)"
compose up --detach --wait --no-build

echo "restore: done"
