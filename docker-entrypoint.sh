#!/bin/sh
set -e

# The data dir is a bind mount whose ownership comes from the host, not the
# image. On a fresh host it's typically created as root:root, which the
# non-root app user can't write to ("unable to open database file"). Fix it
# here while we're still root; gunicorn then drops to appuser via --user.
DATA_DIR="${DATA_DIR:-/data}"
mkdir -p "$DATA_DIR"
chown -R appuser:appuser "$DATA_DIR"

exec "$@"
