#!/usr/bin/env bash
# DeltaForge - run in sandbox (paper trading) mode
set -e
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/run_sandbox.sh [-h|--help] [backend args]

Run the bot in sandbox (paper trading) mode.
Extra arguments are passed to "python3 -m backend".
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

echo "[DeltaForge] Starting sandbox (paper trading) mode..."
PYTHONPATH=code python3 -m backend --sandbox "$@"
