#!/usr/bin/env bash
# DeltaForge - run walk-forward backtest on all configured pairs
set -e
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/run_backtest.sh [-h|--help] [backend args]

Run a walk-forward backtest on all configured pairs.
Extra arguments are passed to "python3 -m backend".

Environment:
  DELTAFORGE_EXCHANGE  Override the configured exchange
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

EXCHANGE="${DELTAFORGE_EXCHANGE:-}"
EXCHANGE_ARG=()
if [ -n "$EXCHANGE" ]; then
    EXCHANGE_ARG=(--exchange "$EXCHANGE")
fi

echo "[DeltaForge] Running walk-forward backtest..."
PYTHONPATH=code python3 -m backend --backtest "${EXCHANGE_ARG[@]}" "$@"
