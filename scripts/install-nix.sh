#!/usr/bin/env bash
set -euo pipefail

INSTALLER="determinate"
TARGET_USER="${USER:-$(id -un)}"
INIT_MODE="systemd"
NO_CONFIRM="false"
MODE="dry-run"

usage() {
  cat <<'EOF'
Usage: install-nix.sh [OPTIONS]
  --installer <determinate|pacman|upstream>  Nix installation backend (default: determinate)
  --user <username>                          User added to trusted-users (default: current USER)
  --init <systemd|none>                      Daemon init mode (default: systemd)
  --no-confirm                               Pass non-interactive confirmation flag
  --dry-run                                  Print commands without executing (default)
  --apply                                    Execute installation
  -h, --help                                 Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --installer)
      INSTALLER="${2:-}"
      shift 2
      ;;
    --user)
      TARGET_USER="${2:-}"
      shift 2
      ;;
    --init)
      INIT_MODE="${2:-}"
      shift 2
      ;;
    --no-confirm)
      NO_CONFIRM="true"
      shift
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

if [[ "$INSTALLER" != "determinate" && "$INSTALLER" != "pacman" && "$INSTALLER" != "upstream" ]]; then
  echo "Invalid --installer: $INSTALLER (expected determinate, pacman, or upstream)" >&2
  exit 2
fi
if [[ "$INIT_MODE" != "systemd" && "$INIT_MODE" != "none" ]]; then
  echo "Invalid --init: $INIT_MODE (expected systemd or none)" >&2
  exit 2
fi

run_or_echo() {
  if [[ "$MODE" == "dry-run" ]]; then
    printf '[dry-run] %s\n' "$*"
  else
    "$@"
  fi
}

if [[ "$INSTALLER" == "determinate" ]]; then
  inst_args=(install linux --init "$INIT_MODE")
  if [[ "$NO_CONFIRM" == "true" ]]; then
    inst_args+=(--no-confirm)
  fi
  if [[ "$MODE" == "dry-run" ]]; then
    printf '[dry-run] curl --proto =https --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- %s\n' "${inst_args[*]}"
    printf '[dry-run] sudo tee /etc/nix/nix.custom.conf (trusted-users = root %s, auto-optimise-store = true)\n' "$TARGET_USER"
    if [[ "$INIT_MODE" == "systemd" ]]; then
      printf '[dry-run] sudo systemctl restart nix-daemon.service\n'
    fi
  else
    tmp_script="$(mktemp)"
    trap 'rm -f "$tmp_script"' EXIT
    curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix -o "$tmp_script"
    sh "$tmp_script" "${inst_args[@]}"
    sudo mkdir -p /etc/nix
    printf 'trusted-users = root %s\nauto-optimise-store = true\n' "$TARGET_USER" | sudo tee /etc/nix/nix.custom.conf >/dev/null
    if [[ "$INIT_MODE" == "systemd" ]]; then
      sudo systemctl restart nix-daemon.service
    fi
  fi
elif [[ "$INSTALLER" == "pacman" ]]; then
  run_or_echo sudo pacman -S --noconfirm nix
  if [[ "$MODE" == "dry-run" ]]; then
    printf '[dry-run] sudo tee -a /etc/nix/nix.conf (experimental-features = nix-command flakes, trusted-users = root %s, auto-optimise-store = true)\n' "$TARGET_USER"
  else
    sudo mkdir -p /etc/nix
    {
      echo "experimental-features = nix-command flakes"
      echo "trusted-users = root ${TARGET_USER}"
      echo "auto-optimise-store = true"
    } | sudo tee -a /etc/nix/nix.conf >/dev/null
  fi
  if [[ "$INIT_MODE" == "systemd" ]]; then
    run_or_echo sudo systemctl enable --now nix-daemon.socket
  fi
else
  if [[ "$MODE" == "dry-run" ]]; then
    printf '[dry-run] curl -L https://nixos.org/nix/install | sh -s -- --daemon\n'
    printf '[dry-run] sudo tee -a /etc/nix/nix.conf (experimental-features = nix-command flakes, trusted-users = root %s)\n' "$TARGET_USER"
  else
    tmp_script="$(mktemp)"
    trap 'rm -f "$tmp_script"' EXIT
    curl -L https://nixos.org/nix/install -o "$tmp_script"
    sh "$tmp_script" --daemon
    {
      echo "experimental-features = nix-command flakes"
      echo "trusted-users = root ${TARGET_USER}"
      echo "auto-optimise-store = true"
    } | sudo tee -a /etc/nix/nix.conf >/dev/null
  fi
fi
