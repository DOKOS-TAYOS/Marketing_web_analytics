#!/usr/bin/env bash
# Launch from the installed virtual environment without activating the shell.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python="$root/.venv/bin/python"
if [[ ! -x "$python" ]]; then
  printf '%s\n' 'Create .venv and install the server extras first.' >&2
  exit 2
fi
exec "$python" -m marketing_web_analytics.server.app "$@"
