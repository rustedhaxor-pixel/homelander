# homelander

**`homelander`** is a zero-dependency Python 3 + Bash toolkit that helps you transition an existing **Arch or Manjaro Linux** machine to **Arch + system-wide Nix + standalone Home Manager** incrementally, safely, and reversibly.

## Features

- **Interactive Textual TUI (`homelander` / `homelander tui`)**: 5-tab terminal control center for searching/installing `nixpkgs` + `NUR` packages, running commands, toggling modules, inspecting drift & Arch cleanup, and tuning safety settings.
- **Guarded Switch & `X`-Second Rollback Watchdog (`homelander switch --guarded`)**: Pre-flight dotfile backups, dry-build gate, deterministic error auto-fixes, strict post-switch smoke checks, and a detached background watchdog + live TUI countdown that auto-rolls back after `X` seconds if unconfirmed.
- **System & Dotfile Audit (`homelander audit`)**: Classifies explicit `pacman -Qqen`, AUR (`pacman -Qqem`), and Flatpak apps (`keep-host`, `migrate-hm-module`, `migrate-home-packages`, `migrate-nix-flatpak`, `manual-review`), detects GPU vendor (`intel`, `amd`, `nvidia`), checks for `~/.local/bin/delta` PATH collisions, and scans `~/.config/*` for secrets/tokens.
- **Modular Flake Scaffolder (`homelander init`)**: Generates a clean, Git-ready `~/nix-config` flake using `nixos-unstable`, `home-manager`, `nix-flatpak`, `nh`, `direnv`/`nix-direnv`, hybrid Fish/Zed `mkOutOfStoreSymlink` configs, per-project dev-shell templates (`rust`, `go`, `python`, `node-bun`), and a `justfile`.
- **Safe Nix Installer & Bootstrap (`install-nix`, `switch`, `backup`, `restore`)**: Supports Determinate Nix, Arch `pacman -S nix`, and upstream Nix daemon installers with `--dry-run` defaults and timestamped dotfile backups.
- **Staged Arch Cleanup & Drift Guard (`cleanup-arch`, `drift`, `migrate-flatpaks`)**: Only marks an Arch package `READY` for removal after confirming its Nix replacement is active in `PATH` and `pacman -Qi` reports zero reverse dependencies. Tracks remaining host packages to detect drift.
- **Health Checks & Clean Uninstall (`doctor`, `uninstall`)**: Verifies Nix/Home Manager health and cleanly reverses everything if needed.
- **Real Arch Linux Docker Sandbox (`sandbox/`)**: Test the entire migration workflow inside a disposable `archlinux:latest` container without touching your host.

## Quick Start

```bash
# 1. Audit your Arch/Manjaro system (read-only)
./bin/homelander audit --write-report /tmp/migration-audit.md

# 2. Scaffold your modular Nix + Home Manager repository
./bin/homelander init --target ~/nix-config --gui-mode hybrid

# 3. Preview and install system-wide Nix (Determinate Nix recommended)
./bin/homelander install-nix --installer determinate
./bin/homelander install-nix --installer determinate --apply

# 4. Back up dotfiles and activate Home Manager (in a fresh shell)
./bin/homelander backup --apply
./bin/homelander switch --config-dir ~/nix-config

# 5. Verify health and review safe Arch package cleanup
./bin/homelander doctor --config-dir ~/nix-config
./bin/homelander cleanup-arch --config-dir ~/nix-config
```

## Testing & Sandbox

```bash
just check         # Run pytest, shellcheck, and bats tests
just sandbox-test  # Run fast E2E tests in a real archlinux:latest container
just sandbox-full  # Run full Determinate Nix + Home Manager E2E test in container
```

## Documentation & Guides

| Guide | Topics Covered |
| :--- | :--- |
| [Usage Guide](docs/usage.md) | Complete CLI reference, walkthrough, `just` recipes, quick recovery |
| [TUI & Guarded Rollback Guide](docs/tui-and-rollback-guide.md) | 5-tab Textual UI, Settings (`X` timer), smoke checks, detached watchdog |
| [Packages, `nixpkgs` & NUR Guide](docs/packages-and-nur-guide.md) | Searching/installing `nixpkgs` & `NUR`, auto-overlay wiring, `direnv` templates |
| [Wave-by-Wave Migration Guide](docs/migration-guide.md) | Incremental Wave 0–3 Arch → Nix + Home Manager rollout |
| [Architecture & Design Decisions](docs/architecture.md) | Arch/Nix boundary, `mkOutOfStoreSymlink`, GPU, collision & XDG layout |
| [Arch Linux Docker Sandbox Guide](docs/sandbox.md) | Running interactive Fish/TUI sandbox & fast/full-nix E2E tests |
| [Troubleshooting & Recovery](docs/troubleshooting.md) | `sd-switch` timeouts, GPU, Fish, Flatpak deduplication, rollback |
| [Contributing & Developer Guide](docs/contributing.md) | Repo internals, test suites, safety rules, adding mappings/templates |
