#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
IMAGE="homelander-arch-sandbox:latest"
MODE="fast"

usage() {
  cat <<'EOF'
Usage: run-sandbox-tests.sh [OPTIONS]
  --mode <fast|full-nix>   fast: real Arch pacman/dotfiles/scaffold E2E without downloading Nix (default)
                           full-nix: also installs Determinate Nix & Home Manager in container
  -h, --help               Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode)
      MODE="${2:-}"
      shift 2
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

if [[ "$MODE" != "fast" && "$MODE" != "full-nix" ]]; then
  echo "Invalid --mode: $MODE (expected fast or full-nix)" >&2
  exit 2
fi

echo "==> Building Arch Linux sandbox image (${IMAGE})..."
docker build -t "$IMAGE" -f "${SCRIPT_DIR}/Dockerfile" "$SCRIPT_DIR"

if [[ "$MODE" == "fast" ]]; then
  echo "==> Running fast Arch sandbox E2E test suite..."
  docker run --rm --hostname arch-sandbox -v "${REPO_ROOT}:/workspace:ro" "$IMAGE" bash -euo pipefail -c '
    export PATH="/home/tester/.local/bin:$PATH"
    echo "[1/7] Running homelander audit..."
    /workspace/bin/homelander audit --write-report /tmp/audit.md --json /tmp/audit.json
    grep -q "htop" /tmp/audit.md
    grep -q "exclude-secrets" /tmp/audit.md

    echo "[2/7] Running homelander init..."
    /workspace/bin/homelander init --target /tmp/nix-config --gui-mode hybrid
    test -f /tmp/nix-config/flake.nix
    test -f /tmp/nix-config/hosts/arch-sandbox/home.nix
    test -f /tmp/nix-config/modules/home/core-cli.nix
    test -f /tmp/nix-config/modules/home/git.nix
    test -f /tmp/nix-config/modules/home/fish.nix
    test -f /tmp/nix-config/dotfiles/fish/config.fish
    test -f /tmp/nix-config/dotfiles/zed/settings.json
    test ! -e /tmp/nix-config/dotfiles/rclone
    grep -q "pkgs.delta" /tmp/nix-config/modules/home/git.nix
    if grep -q "programs.delta" /tmp/nix-config/modules/home/git.nix; then
      echo "ERROR: programs.delta would shadow ~/.local/bin/delta" >&2
      exit 1
    fi

    echo "[3/7] Testing backup and restore round-trip..."
    /workspace/bin/homelander backup --dest /tmp/bak --apply
    test -f /tmp/bak/.gitconfig
    test -f /tmp/bak/.config/fish/config.fish
    /workspace/bin/homelander restore /tmp/bak --apply

    echo "[4/7] Checking zero Arch drift..."
    /workspace/bin/homelander drift --manifest /tmp/nix-config/hosts/arch-sandbox/arch-packages.txt --strict

    echo "[5/7] Checking safe cleanup-arch dry-run (must skip all without Nix)..."
    out=$(/workspace/bin/homelander cleanup-arch --config-dir /tmp/nix-config)
    echo "$out"
    echo "$out" | grep -q "Nothing ready to remove yet."

    echo "[6/7] Checking install-nix dry-run and doctor..."
    /workspace/bin/homelander install-nix --installer determinate --init none
    /workspace/bin/homelander doctor --config-dir /tmp/nix-config

    echo "[7/8] Checking uninstall dry-run..."
    /workspace/bin/homelander uninstall

    echo "[8/8] Checking Textual TUI headless smoke test..."
    PYTHONPATH=/workspace/src python3 - <<PY
import asyncio
from pathlib import Path
from homelander.tui import HomelanderApp

async def check():
    app = HomelanderApp(
        settings_path=Path("/tmp/tui-settings.json"),
        config_dir_override="/tmp/nix-config",
    )
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("5")
        await pilot.click("#btn-save-settings")
        assert Path("/tmp/tui-settings.json").is_file()

asyncio.run(check())
PY

    echo "ALL FAST SANDBOX TESTS PASSED!"
  '
else
  echo "==> Running full-nix Arch sandbox E2E test suite (downloads Determinate Nix & Home Manager)..."
  docker run --rm --hostname arch-sandbox -v "${REPO_ROOT}:/workspace:ro" "$IMAGE" bash -euo pipefail -c '
    export PATH="/nix/var/nix/profiles/default/bin:/home/tester/.local/state/nix/profiles/home-manager/home-path/bin:/home/tester/.local/bin:$PATH"
    /workspace/bin/homelander init --target /tmp/nix-config --gui-mode cli-only
    /workspace/bin/homelander install-nix --installer determinate --init none --no-confirm --apply

    sudo /nix/var/nix/profiles/default/bin/nix-daemon >/tmp/nix-daemon.log 2>&1 &
    for _ in $(seq 1 30); do
      [[ -S /nix/var/nix/daemon-socket/socket ]] && break
      sleep 1
    done

    /workspace/scripts/bootstrap-hm.sh --flake-dir /tmp/nix-config --target tester@arch-sandbox --apply
    command -v htop | grep -q "/nix/"
    command -v micro | grep -q "/nix/"

    /workspace/bin/homelander cleanup-arch --config-dir /tmp/nix-config --packages htop micro inxi zip --apply
    if pacman -Q htop micro inxi zip >/dev/null 2>&1; then
      echo "ERROR: expected migrated packages to be removed from pacman" >&2
      exit 1
    fi

    /workspace/bin/homelander drift --manifest /tmp/nix-config/hosts/arch-sandbox/arch-packages.txt --update-manifest
    /workspace/bin/homelander doctor --config-dir /tmp/nix-config
    /workspace/bin/homelander uninstall

    echo "ALL FULL-NIX SANDBOX TESTS PASSED!"
  '
fi
