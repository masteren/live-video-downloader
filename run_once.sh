#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$PROJECT_DIR/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "Missing virtualenv. Run: $PROJECT_DIR/install.sh" >&2
  exit 1
fi

exec "$PYTHON" "$PROJECT_DIR/live_downloader.py" "$@"
