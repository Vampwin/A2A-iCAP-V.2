#!/usr/bin/env sh
# Uses an existing environment; never installs software silently.
set -eu
DEMO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -n "${A2A_PYTHON:-}" ]; then
    DEMO_PYTHON=$A2A_PYTHON
elif [ -x "$DEMO_ROOT/.venv/bin/python" ]; then
    DEMO_PYTHON="$DEMO_ROOT/.venv/bin/python"
else
    DEMO_PYTHON=python3
fi
exec "$DEMO_PYTHON" "$DEMO_ROOT/launch_demo.py" "$@"
