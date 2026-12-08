#!/usr/bin/env bash
# Plaksha HPC MCP - macOS / Linux uninstaller: removes this computer's access to the cluster.
# Run from this folder:  bash uninstall.sh
set -euo pipefail
cd "$(dirname "$0")"
VENV_PY="$(pwd)/.venv/bin/python"
[ -x "$VENV_PY" ] || { echo "Not installed in this folder (no .venv)."; exit 1; }

"$VENV_PY" setup.py --uninstall "$@"

if command -v claude >/dev/null; then
  claude mcp remove plaksha-hpc -s user >/dev/null 2>&1 || true
fi
echo "Done. Remove 'plaksha-hpc' from any other agent's settings, then delete this folder."
