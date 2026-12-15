#!/usr/bin/env bash
# Run npm inside a Node container (the host does not need npm installed).
#   ./npm.sh install | ./npm.sh run build | ./npm.sh run dev
set -euo pipefail
cd "$(dirname "$0")"
exec docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  --network host -v "$PWD:/app" -w /app node:26-slim npm "$@"
