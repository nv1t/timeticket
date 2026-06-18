#!/usr/bin/env bash
#
# TimeTicket startup script.
#
#   ./start.sh                 start (build the image only if it's missing)
#   ./start.sh --rebuild       rebuild the image, then (re)start
#   ./start.sh --foreground    run attached (logs in the terminal, Ctrl-C to stop)
#   ./start.sh logs            follow the container logs
#   ./start.sh stop            stop and remove the container (data volume is kept)
#   ./start.sh --help          show this help
#
# Works with both Docker Compose v2 (`docker compose`) and the legacy v1
# (`docker-compose`). For v1 it removes the existing container before `up` to
# dodge the well-known `KeyError: 'ContainerConfig'` recreate bug. Your data
# lives in the named volume, so removing the container never loses it.

set -euo pipefail

cd "$(dirname "$0")"

SERVICE="timeticket"
PORT="${PORT:-8000}"

usage() {
  cat <<'EOF'
TimeTicket startup script.

  ./start.sh                 start (build the image only if it's missing)
  ./start.sh --rebuild       rebuild the image, then (re)start
  ./start.sh --foreground    run attached (logs in the terminal, Ctrl-C to stop)
  ./start.sh logs            follow the container logs
  ./start.sh stop            stop and remove the container (data volume is kept)
  ./start.sh --help          show this help

Works with both Docker Compose v2 (docker compose) and the legacy v1
(docker-compose). For v1 it removes the existing container before `up` to
dodge the KeyError: 'ContainerConfig' recreate bug. Data lives in a named
volume, so removing the container never loses it.
EOF
}

REBUILD=0
FOREGROUND=0
ACTION="up"

for arg in "$@"; do
  case "$arg" in
    -r|--rebuild|rebuild) REBUILD=1 ;;
    -f|--foreground|foreground) FOREGROUND=1 ;;
    logs) ACTION="logs" ;;
    stop|down) ACTION="down" ;;
    -h|--help|help) usage; exit 0 ;;
    *)
      echo "Unknown option: $arg (try --help)" >&2
      exit 2 ;;
  esac
done

# --- pick docker / compose, with sudo only if we can't reach the daemon ------
SUDO=""
if ! docker info >/dev/null 2>&1; then
  if sudo -n true 2>/dev/null || sudo true; then
    SUDO="sudo"
  fi
fi

LEGACY=0
if $SUDO docker compose version >/dev/null 2>&1; then
  COMPOSE="$SUDO docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE="$SUDO docker-compose"
  LEGACY=1
else
  echo "Error: neither 'docker compose' nor 'docker-compose' is available." >&2
  exit 1
fi

# --- first-run .env with a generated SECRET_KEY ------------------------------
if [ ! -f .env ]; then
  echo "→ No .env found; creating one from .env.example with a random SECRET_KEY."
  if command -v openssl >/dev/null 2>&1; then
    KEY="$(openssl rand -hex 32)"
  else
    KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  fi
  sed "s/^SECRET_KEY=.*/SECRET_KEY=${KEY}/" .env.example > .env
fi

# --- non-"up" actions --------------------------------------------------------
if [ "$ACTION" = "logs" ]; then
  exec $COMPOSE logs -f "$SERVICE"
fi

if [ "$ACTION" = "down" ]; then
  echo "→ Stopping and removing the container (named volume is preserved)…"
  $COMPOSE down
  exit 0
fi

# --- up ----------------------------------------------------------------------
if [ "$REBUILD" -eq 1 ]; then
  echo "→ Rebuilding the image…"
  $COMPOSE build
fi

# Legacy v1 crashes when it tries to *recreate* a container from a modern image
# (KeyError: 'ContainerConfig'). Removing it first turns the next `up` into a
# clean create. No-op if the container doesn't exist; the data volume stays.
if [ "$LEGACY" -eq 1 ]; then
  echo "→ (compose v1) clearing any existing container to avoid the recreate bug…"
  $COMPOSE rm -sf "$SERVICE" >/dev/null 2>&1 || true
fi

if [ "$FOREGROUND" -eq 1 ]; then
  echo "→ Starting in the foreground (Ctrl-C to stop)…"
  exec $COMPOSE up
fi

echo "→ Starting in the background…"
$COMPOSE up -d

# --- wait for health ---------------------------------------------------------
echo -n "→ Waiting for the app to become healthy"
for _ in $(seq 1 20); do
  if curl -fsS "http://localhost:${PORT}/healthz" >/dev/null 2>&1; then
    echo
    echo "✓ TimeTicket is up at http://localhost:${PORT}"
    echo "  Logs:  ./start.sh logs      Stop:  ./start.sh stop"
    exit 0
  fi
  echo -n "."
  sleep 1
done

echo
echo "⚠ App did not answer on /healthz yet. Recent logs:" >&2
$COMPOSE logs --tail 20 "$SERVICE" >&2
exit 1
