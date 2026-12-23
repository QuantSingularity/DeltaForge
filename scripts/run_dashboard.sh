#!/usr/bin/env bash
# DeltaForge - run the web dashboard API (serves the built frontend if present)
set -e
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/run_dashboard.sh [-h|--help] [uvicorn args]

Serve the dashboard API (and the built frontend if present).
Extra arguments are passed to uvicorn.

Environment:
  DELTAFORGE_PORT      Port to listen on (default: 8000)
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

PORT="${DELTAFORGE_PORT:-8000}"
echo "[DeltaForge] Starting dashboard API on http://localhost:${PORT}"
PYTHONPATH=code python3 -m uvicorn backend.api.server:app --host 0.0.0.0 --port "$PORT" "$@"
