#!/usr/bin/env bash
# Plaksha HPC MCP - macOS / Linux installer (safe to run again; it updates what is there)
# Run from this folder:  bash install.sh
set -euo pipefail
cd "$(dirname "$0")"
HERE="$(pwd)"

# 1. Find Python 3.10+
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3,10))'; then PY="$c"; break; fi
done
[ -z "$PY" ] && { echo "Python 3.10+ not found. Install it and re-run."; exit 1; }

# 2. Virtual environment + dependencies (exact versions, verified by hash)
[ -d .venv ] || "$PY" -m venv .venv
VENV_PY="$HERE/.venv/bin/python"
"$VENV_PY" -m pip install --quiet --require-hashes -r requirements.lock
echo "Dependencies installed."

# 3. Sign in (asks for your password the first time only; it is not saved)
"$VENV_PY" setup.py "$@"

# 4. Register with Claude Code for all projects
if command -v claude >/dev/null; then
  claude mcp remove plaksha-hpc -s user >/dev/null 2>&1 || true
  claude mcp add --scope user plaksha-hpc -- "$VENV_PY" "$HERE/server.py"
  echo; echo "Done! Restart Claude Code, then try: 'check my HPC jobs'."
else
  echo; echo "Claude Code CLI not found. Register manually later with:"
  echo "  claude mcp add --scope user plaksha-hpc -- \"$VENV_PY\" \"$HERE/server.py\""
fi
echo "For other agents, see 'Other agents' in README.md."
