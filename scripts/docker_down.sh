#!/usr/bin/env bash
# DeltaForge - stop and remove the Docker stack.
set -euo pipefail
case "${1:-}" in
    -h | --help)
        cat <<'EOF'
Usage: scripts/docker_down.sh [-h|--help] [compose down args]

Stop and remove the Docker stack. Extra arguments are passed to
"docker compose down" (for example: -v).
EOF
        exit 0
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

docker compose -f infrastructure/docker/docker-compose.yml down "$@"
echo "[DeltaForge] Stack stopped."
