#!/usr/bin/env bash
set -euo pipefail

MODE="dry-run"

usage() {
  cat <<'EOF'
Usage: uninstall-nix.sh [OPTIONS]
  --dry-run    Show what would be removed without making changes (default)
  --apply      Remove user Home Manager symlinks/caches and system Nix installation
  -h, --help   Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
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

run_or_echo() {
  if [[ "$MODE" == "dry-run" ]]; then
    printf '[dry-run] %s\n' "$*"
  else
    "$@"
  fi
}

# 1. Restore Fish config backup if Home Manager created one
if [[ -f "${HOME}/.config/fish/config.fish.backup" ]]; then
  run_or_echo mv -f "${HOME}/.config/fish/config.fish.backup" "${HOME}/.config/fish/config.fish"
elif [[ -L "${HOME}/.config/fish/config.fish" ]] && [[ "$(readlink "${HOME}/.config/fish/config.fish")" == /nix/store/* ]]; then
  run_or_echo rm -f "${HOME}/.config/fish/config.fish"
fi

# 2. Remove user Home Manager and Nix state/symlinks
user_paths=(
  "${HOME}/.local/state/home-manager"
  "${HOME}/.local/share/home-manager"
  "${HOME}/.local/share/fish/home-manager"
  "${HOME}/.local/state/nix"
  "${HOME}/.local/share/nix"
  "${HOME}/.cache/nix"
  "${HOME}/.nix-profile"
  "${HOME}/.nix-defexpr"
  "${HOME}/.nix-channels"
  "${HOME}/.config/fish/conf.d/10-home-manager.fish"
  "${HOME}/.config/environment.d/10-home-manager.conf"
  "${HOME}/.config/systemd/user/nh-clean.timer"
  "${HOME}/.config/systemd/user/nh-clean.service"
  "${HOME}/.config/systemd/user/flatpak-managed-install.service"
  "${HOME}/.config/systemd/user/tray.target"
)

for p in "${user_paths[@]}"; do
  if [[ -e "$p" || -L "$p" ]]; then
    run_or_echo rm -rf "$p"
  fi
done

if command -v systemctl >/dev/null 2>&1; then
  if systemctl --user show-environment >/dev/null 2>&1; then
    run_or_echo systemctl --user unset-environment LOCALE_ARCHIVE_2_27 || true
    run_or_echo systemctl --user daemon-reload || true
  fi
fi

# 3. System-level uninstall (Determinate Nix receipt vs pacman Nix vs manual)
if [[ -x "/nix/nix-installer" ]]; then
  run_or_echo sudo /nix/nix-installer uninstall --no-confirm
elif command -v pacman >/dev/null 2>&1 && pacman -Q nix >/dev/null 2>&1; then
  run_or_echo sudo systemctl disable --now nix-daemon.socket nix-daemon.service || true
  run_or_echo sudo pacman -Rns --noconfirm nix
  run_or_echo sudo rm -rf /nix /etc/nix
  for i in $(seq -w 1 10); do
    if id "nixbld${i}" >/dev/null 2>&1; then
      run_or_echo sudo userdel "nixbld${i}"
    fi
  done
  if getent group nixbld >/dev/null 2>&1; then
    run_or_echo sudo groupdel nixbld
  fi
else
  if [[ -d /nix || -d /etc/nix ]]; then
    run_or_echo sudo rm -rf /nix /etc/nix
  fi
fi
