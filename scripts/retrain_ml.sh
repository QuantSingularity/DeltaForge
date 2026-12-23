#!/usr/bin/env bash
# DeltaForge - retrain ML model from saved trade history
set -e
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/retrain_ml.sh [-h|--help] [backend args]

Retrain the ML signal scorer from saved trade history.
Extra arguments are passed to "python3 -m backend".
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

echo "[DeltaForge] Retraining ML model from trade history..."
PYTHONPATH=code python3 -m backend --retrain "$@"
