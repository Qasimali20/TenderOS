#!/usr/bin/env bash
# Start the API instance that the public demo reaches through a tunnel and the Vercel proxy.
#
#   PROXY_SHARED_SECRET=<same value as in Vercel> scripts/run_public_instance.sh
#
# It is a second copy of the same application (same database, same .env) on its own local port, with two
# differences: it runs as production (no API docs, no demo reset) and it refuses every request that does not
# carry the shared secret. Point the tunnel at this port, never at the development port.
set -euo pipefail
: "${PROXY_SHARED_SECRET:?Set PROXY_SHARED_SECRET to the value configured in Vercel}"
cd "$(dirname "$0")/../backend"
export APP_ENV=production
exec uv run uvicorn app.main:app --host 127.0.0.1 --port "${PUBLIC_PORT:-8411}" --proxy-headers
