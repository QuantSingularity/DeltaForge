#!/usr/bin/env bash
# DeltaForge - run the full backend + AI test suite.
set -euo pipefail
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/test.sh [-h|--help] [pytest args]

Run the backend and AI model test suites. Extra arguments are passed to
pytest (for example: -k risk).
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

command -v pytest >/dev/null 2>&1 || { echo "pytest not found. Run ./scripts/setup.sh first."; exit 1; }

# pytest.ini sets pythonpath = code automatically.
echo "[DeltaForge] Running test suite..."
pytest "$@"
