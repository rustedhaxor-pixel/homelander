#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

FLAKE_DIR="${HOME}/nix-config"
TARGET="${USER:-$(id -un)}@$(hostname)"
MODE="dry-run"

usage() {
  cat <<'EOF'
Usage: bootstrap-hm.sh [OPTIONS]
  --flake-dir <path>    Path to Nix Home Manager flake repo (default: ~/nix-config)
  --target <user@host>  homeConfigurations target attribute (default: $USER@$HOSTNAME)
  --dry-run             Print actions without executing (default)
  --apply               Back up dotfiles and run Home Manager bootstrap switch
  -h, --help            Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --flake-dir)
      FLAKE_DIR="${2:-}"
      shift 2
      ;;
    --target)
      TARGET="${2:-}"
      shift 2
      ;;
    --dry-run)
      MODE="dry-run"
      shift
      ;;
    --apply)
      MODE="apply"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

HOMELANDER_BIN="${REPO_ROOT}/bin/homelander"

if [[ "$MODE" == "dry-run" ]]; then
  "$HOMELANDER_BIN" backup
  printf '[dry-run] nix run home-manager/master -- switch --flake %s#%s -b hm-backup\n' "$FLAKE_DIR" "$TARGET"
  exit 0
fi

"$HOMELANDER_BIN" backup --apply
nix run home-manager/master -- switch --flake "${FLAKE_DIR}#${TARGET}" -b hm-backup
