#!/usr/bin/env bash
# DeltaForge - build the dashboard for production into frontend/dist.
# Once built, the FastAPI server serves it directly at its root.
set -euo pipefail
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/build_frontend.sh [-h|--help]

Install frontend dependencies and build the dashboard into frontend/dist.
Requires npm (Node 20+).
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT/frontend"

command -v npm >/dev/null 2>&1 || { echo "ERROR: npm (Node 20+) required"; exit 1; }

echo "[DeltaForge] Installing frontend dependencies..."
npm install --silent
echo "[DeltaForge] Building dashboard..."
npm run build
echo "[DeltaForge] Build complete -> frontend/dist"
echo "Serve it with:  ./scripts/run_dashboard.sh"
