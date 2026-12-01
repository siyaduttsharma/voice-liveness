#!/usr/bin/env bash
# Single build + run script for local use and Render's free Web Service.
#
#   ./build.sh build   install frontend deps, build React, copy dist -> backend/static,
#                      install Python deps, train + verify the model
#   ./build.sh start   start Uvicorn on $PORT (one worker: fits Render's 512 MB)
#   ./build.sh         build, then start (handy locally)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NODE_FALLBACK_VERSION="${NODE_FALLBACK_VERSION:-20.18.0}"

log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

ensure_node() {
  if command -v npm >/dev/null 2>&1; then return; fi
  # Render's Python runtime normally ships Node; if not, fetch a portable copy into the build cache.
  log "npm not found - downloading Node ${NODE_FALLBACK_VERSION}"
  local dir="$ROOT/.render-node"
  mkdir -p "$dir"
  curl -fsSL "https://nodejs.org/dist/v${NODE_FALLBACK_VERSION}/node-v${NODE_FALLBACK_VERSION}-linux-x64.tar.xz" \
    | tar -xJ -C "$dir" --strip-components=1
  export PATH="$dir/bin:$PATH"
}

build() {
  ensure_node
  log "Frontend: install + build"
  cd "$ROOT/frontend"
  if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
  npm run build

  log "Copy frontend/dist -> backend/static"
  rm -rf "$ROOT/backend/static"
  cp -r "$ROOT/frontend/dist" "$ROOT/backend/static"

  log "Backend: install Python deps"
  cd "$ROOT/backend"
  python -m pip install --upgrade pip >/dev/null 2>&1 || true
  python -m pip install -r requirements.txt

  log "Train + verify liveness model"
  python -m ml.train
  python -m ml.train --verify-only
}

start() {
  cd "$ROOT/backend"
  log "Starting Uvicorn on 0.0.0.0:${PORT:-8000}"
  exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
    --workers 1 --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 20 --ws-ping-timeout 20
}

case "${1:-all}" in
  build) build ;;
  start) start ;;
  all) build; start ;;
  *) echo "usage: $0 [build|start|all]"; exit 1 ;;
esac
