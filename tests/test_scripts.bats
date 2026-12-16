#!/usr/bin/env bats

setup() {
  REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/.." && pwd)"
  TMP_HOME="$(mktemp -d)"
  export HOME="$TMP_HOME"
}

teardown() {
  rm -rf "$TMP_HOME"
}

@test "install-nix.sh --help succeeds" {
  run "${REPO_ROOT}/scripts/install-nix.sh" --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"Usage: install-nix.sh"* ]]
}

@test "install-nix.sh determinate dry-run prints installer and custom conf" {
  run "${REPO_ROOT}/scripts/install-nix.sh" --installer determinate --user tester --init none --no-confirm --dry-run
  [ "$status" -eq 0 ]
  [[ "$output" == *"install.determinate.systems/nix"* ]]
  [[ "$output" == *"nix.custom.conf"* ]]
  [[ "$output" == *"trusted-users = root tester"* ]]
}

@test "install-nix.sh pacman dry-run prints pacman and nix-daemon.socket" {
  run "${REPO_ROOT}/scripts/install-nix.sh" --installer pacman --user tester --dry-run
  [ "$status" -eq 0 ]
  [[ "$output" == *"pacman -S --noconfirm nix"* ]]
  [[ "$output" == *"nix-daemon.socket"* ]]
}

@test "install-nix.sh rejects invalid installer" {
  run "${REPO_ROOT}/scripts/install-nix.sh" --installer bogus
  [ "$status" -eq 2 ]
}

@test "bootstrap-hm.sh dry-run runs backup dry-run and nix run command" {
  run "${REPO_ROOT}/scripts/bootstrap-hm.sh" --flake-dir /tmp/my-nix --target tester@box --dry-run
  [ "$status" -eq 0 ]
  [[ "$output" == *"[dry-run] nix run home-manager/master -- switch --flake /tmp/my-nix#tester@box -b hm-backup"* ]]
}

@test "uninstall-nix.sh dry-run detects and plans removal without modifying files" {
  mkdir -p "${HOME}/.config/fish" "${HOME}/.cache/nix"
  touch "${HOME}/.config/fish/config.fish.backup"
  run "${REPO_ROOT}/scripts/uninstall-nix.sh" --dry-run
  [ "$status" -eq 0 ]
  [[ "$output" == *"[dry-run] mv -f"* ]]
  [[ "$output" == *"[dry-run] rm -rf"* ]]
  [ -f "${HOME}/.config/fish/config.fish.backup" ]
  [ -d "${HOME}/.cache/nix" ]
}
