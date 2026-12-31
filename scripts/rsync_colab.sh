#!/usr/bin/env bash
# Stream large files/directories to or from a Google Colab runtime via rsync over
# `colab ssh --proxy-mode` (avoids `colab download` RAM buffering on multi-GB files).
#
# Usage:
#   rsync_colab.sh pull <session> <remote_path> <local_path> [--force]
#   rsync_colab.sh push <session> <local_path> <remote_path> [--force]
#
# Examples:
#   rsync_colab.sh pull mygpu /content/out/model.gguf ./model.gguf
#   rsync_colab.sh push mygpu ./dataset.tar /content/dataset.tar
#   rsync_colab.sh pull mygpu /content/ckpt/ ./ckpt/ --force   # clears stale HTTP 429 SSH lock

set -euo pipefail

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-2}"
}

if [[ $# -lt 4 ]]; then
  usage 2
fi

DIRECTION="$1"
SESSION="$2"
SRC="$3"
DST="$4"
shift 4

FORCE_FLAG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --force)
      FORCE_FLAG=" --force"
      shift
      ;;
    -h|--help)
      usage 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage 2
      ;;
  esac
done

for cmd in colab rsync ssh; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Missing required command: $cmd" >&2
    exit 1
  fi
done

PROXY_CMD="colab ssh --proxy-mode -s ${SESSION}${FORCE_FLAG}"
SSH_OPTS="ssh -o ProxyCommand='${PROXY_CMD}' -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ServerAliveInterval=30 -o ServerAliveCountMax=6"

case "$DIRECTION" in
  pull)
    rsync -avP --partial --append-verify -e "$SSH_OPTS" "root@colab:${SRC}" "$DST"
    echo
    echo "Done. Verify integrity before running 'colab stop -s ${SESSION}':"
    echo "  sha256sum ${DST}"
    ;;
  push)
    rsync -avP --partial --append-verify -e "$SSH_OPTS" "$SRC" "root@colab:${DST}"
    ;;
  *)
    echo "Direction must be 'pull' or 'push', got: $DIRECTION" >&2
    usage 2
    ;;
esac
