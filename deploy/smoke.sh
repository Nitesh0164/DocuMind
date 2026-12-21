#!/bin/sh
# A short check of the production stack while it runs: does the whole chain answer, and
# is it locked down? It makes no account, uploads nothing and costs nothing.
#
#   make prod-smoke                      (or: sh deploy/smoke.sh [address])
#
# The address is where nginx is published. Default: http://127.0.0.1:8080
set -eu

# Git Bash on Windows would turn /api into C:/Program Files/Git/api.
export MSYS_NO_PATHCONV=1

BASE="${1:-http://127.0.0.1:8080}"
cd "$(dirname "$0")/.."
ENV_FILE="${PROD_ENV_FILE:-.env.prod}"
[ -f "$ENV_FILE" ] || { echo "smoke: $ENV_FILE not found" >&2; exit 1; }
# PROD_EXTRA_FILE: a second Compose file. The demo server has one, with Caddy in it.
compose() {
    docker compose --env-file "$ENV_FILE" -f docker-compose.prod.yml \
        ${PROD_EXTRA_FILE:+-f "$PROD_EXTRA_FILE"} "$@"
}
# On the demo server Caddy is checked like the others, and its two ports are meant to
# be open.
EDGE=""
[ -z "${PROD_EXTRA_FILE:-}" ] || EDGE="caddy"

ok() { echo "smoke: ok    $1"; }
fail() { echo "smoke: FAIL  $1" >&2; exit 1; }
# The status code of a request, and nothing else: curl prints it on a last line of its
# own. Not "-o /dev/null": the curl of Windows does not know that file.
status() { curl -s -w '\n%{http_code}' --max-time 20 "$@" | tail -n 1; }

# --- From outside, through nginx ---
[ "$(status "$BASE/healthz")" = 200 ] || fail "nginx does not answer on $BASE"
ok "nginx answers"

health="$(curl -s --max-time 20 "$BASE/api/v1/health")"
case "$health" in
    *'"status":"ok"'*'"database":"ok"'*'"redis":"ok"'*) ok "the API answers through nginx, with database and Redis" ;;
    *) fail "the API is not healthy: $health" ;;
esac

curl -s --max-time 20 "$BASE/documents" | grep -q 'id="root"' || fail "an address of the app does not get the page"
ok "an address of the app gets the page"

# -D - prints the headers before the page. A header line never starts a line of HTML.
headers="$(curl -s -D - --max-time 20 "$BASE/" | tr -d '\r')"
echo "$headers" | grep -qi '^content-security-policy: ' || fail "the page has no Content-Security-Policy"
ok "the page has its security headers"
# This check asks over plain HTTP, and HSTS must only be sent to visitors on HTTPS.
case "$BASE" in
    http://*)
        if echo "$headers" | grep -qi '^strict-transport-security:'; then fail "HSTS is sent over plain HTTP"; fi
        ok "no HSTS over plain HTTP"
        ;;
esac

[ "$(status "$BASE/api/v1/docs")" = 404 ] || fail "the API docs are public"
ok "the API docs are off"

# A wrong login goes through nginx, the rate limit (Redis), the API and the database.
code="$(status -H 'Content-Type: application/json' \
    -d '{"email":"nobody@example.com","password":"wrong-password-1"}' "$BASE/api/v1/auth/login")"
[ "$code" = 401 ] || fail "a wrong login got $code, not 401"
ok "a wrong login is refused with 401"

# --- From inside ---
state="$(compose ps --all --format '{{.State}} {{.ExitCode}}' migrate | tr -d '\r')"
[ "$state" = "exited 0" ] || fail "the migrations did not end well: $state"
ok "the migrations ended without an error"

for service in postgres redis chroma api worker frontend $EDGE; do
    user="$(compose exec -T "$service" id -u | tr -d '\r')"
    [ -n "$user" ] && [ "$user" != 0 ] || fail "$service runs as user '$user'"
    if compose exec -T "$service" sh -c 'touch /etc/smoke-check' 2>/dev/null; then
        fail "$service can write to its own image"
    fi
done
ok "no container is root, and none can write to its image"

# A published port shows as "127.0.0.1:8080->8080/tcp". Only nginx may have one.
published="$(compose ps --format '{{.Service}} {{.Ports}}' | grep -- '->' \
    | grep -v -e '^frontend ' ${EDGE:+-e "^$EDGE "} || true)"
[ -z "$published" ] || fail "a port besides the one of nginx is open on the machine: $published"
ok "only nginx${EDGE:+ and Caddy} has a port on the machine"

if [ -n "$EDGE" ]; then
    # What makes the demo a closed one. Asked with GET: it makes no account.
    offers="$(curl -s --max-time 20 "$BASE/api/v1/auth/providers")"
    case "$offers" in
        *'"registration":false'*) ok "nobody can make an account" ;;
        *) fail "registration is open on the demo server: $offers" ;;
    esac
    case "$BASE" in
        https://*)
            echo "$headers" | grep -qi '^strict-transport-security: ' || fail "no HSTS over HTTPS"
            ok "HSTS is sent over HTTPS"
            ;;
    esac
fi

echo "smoke: all checks passed"
