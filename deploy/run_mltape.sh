#!/usr/bin/env bash
# Smart Money tape for the Market Lab pages. Same interpreter pinning and .env
# handling as run_publisher.sh.
set -euo pipefail
cd /home/ubuntu

if   [ -x /home/ubuntu/venv/bin/python ];  then PY=/home/ubuntu/venv/bin/python
elif [ -x /home/ubuntu/.venv/bin/python ]; then PY=/home/ubuntu/.venv/bin/python
else PY="$(command -v python3)"; fi
echo "interpreter: $PY"

if [ -f /home/ubuntu/.env ]; then
    set +u; set -a; . /home/ubuntu/.env; set +a; set -u
fi
: "${FIREBASE_DB_URL:?FIREBASE_DB_URL is not set in /home/ubuntu/.env}"
export FIREBASE_DB_URL
export FIREBASE_CREDENTIALS="${FIREBASE_CREDENTIALS:-/home/ubuntu/.firebase-service-account.json}"

exec "$PY" ml_tape.py
