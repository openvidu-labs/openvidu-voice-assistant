#!/usr/bin/env bash
# Manage the OpenVidu Local (Development) deployment used by Jarvis.
#
# The official openvidu-local-deployment repository is cloned at a release tag
# into .openvidu/ (ignored by git). Jarvis' own agent file is copied into its
# configuration folder so the OpenVidu operator launches the agent container.
#
#   scripts/openvidu.sh up        clone if needed and start OpenVidu
#   scripts/openvidu.sh down      stop OpenVidu
#   scripts/openvidu.sh logs [s]  follow logs (optionally of one service)
#   scripts/openvidu.sh agent on|off   enable or disable the containerised agent
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENVIDU_VERSION="${OPENVIDU_VERSION:-3.10.0}"
EDITION="community"
DEPLOY_DIR="$ROOT/.openvidu"
COMPOSE_DIR="$DEPLOY_DIR/$EDITION"

clone() {
  if [[ ! -d "$DEPLOY_DIR/.git" ]]; then
    git clone -q --depth 1 -b "$OPENVIDU_VERSION" \
      https://github.com/OpenVidu/openvidu-local-deployment "$DEPLOY_DIR"
  fi
  local current
  current="$(git -C "$DEPLOY_DIR" describe --tags 2>/dev/null || true)"
  if [[ "$current" != "$OPENVIDU_VERSION" ]]; then
    echo "warning: .openvidu is at '$current', expected '$OPENVIDU_VERSION'" >&2
  fi
}

agent() {
  local state="${1:-}"
  local target="$COMPOSE_DIR/agent-jarvis.yaml"
  case "$state" in
    on)
      clone
      # OpenVidu copies this file, mode included, into a root-owned volume and the
      # agent runs unprivileged: it must be world-readable, like the deployment's
      # own agent-speech-processing.yaml. .openvidu/ is ignored by git.
      "$ROOT/scripts/render-agent-config.sh" > "$target"
      chmod 644 "$target"
      echo "agent-jarvis.yaml installed; restart OpenVidu to apply"
      ;;
    off)
      rm -f "$target"
      echo "agent-jarvis.yaml removed; restart OpenVidu to apply"
      ;;
    *) echo "usage: $0 agent on|off" >&2; exit 2 ;;
  esac
}

cmd="${1:-up}"
shift || true
case "$cmd" in
  up)
    clone
    # Values in the environment take precedence over the deployment's own config
    # file. By default Jarvis runs on this machine only, over plain HTTP on
    # localhost; OPENVIDU_LAN_MODE=true keeps the deployment's LAN mode (HTTPS on
    # the LAN IP, for other devices) and expects LAN_PRIVATE_IP to be configured
    # with its configure_lan_private_ip script.
    if [[ "${OPENVIDU_LAN_MODE:-false}" != "true" ]]; then
      export LAN_MODE=false USE_HTTPS=false
    fi
    (cd "$COMPOSE_DIR" && docker compose up -d)
    echo "OpenVidu $OPENVIDU_VERSION starting: http://localhost:7880"
    ;;
  down) (cd "$COMPOSE_DIR" && docker compose down) ;;
  restart) (cd "$COMPOSE_DIR" && docker compose restart) ;;
  logs) (cd "$COMPOSE_DIR" && docker compose logs -f "$@") ;;
  agent) agent "$@" ;;
  *) echo "usage: $0 up|down|restart|logs|agent" >&2; exit 2 ;;
esac
