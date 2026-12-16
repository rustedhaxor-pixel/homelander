# Wave-by-Wave Migration Guide

`homelander` breaks migration into four reversible waves so your working machine is never left half-broken. You can execute every step via the CLI below or interactively inside the TUI (`./bin/homelander`).

## Wave 0: Audit & Scaffold (Zero System Changes)

```bash
./bin/homelander audit --write-report /tmp/audit.md
./bin/homelander init --target ~/nix-config --gui-mode hybrid
```

Review `~/nix-config/hosts/<hostname>/migration-audit.md` and verify no sensitive configs were copied into `~/nix-config/dotfiles/`.

## Wave 1: Install Nix & Activate Core CLI + Shell

```bash
./bin/homelander install-nix --installer determinate --apply
# Open a fresh terminal so `nix` is in PATH
./bin/homelander backup --apply
./bin/homelander switch --config-dir ~/nix-config
```

Verify inside a fresh shell (or press `s` in the TUI for a guarded switch with `X`-second auto-rollback):

```bash
./bin/homelander switch --config-dir ~/nix-config --guarded
./bin/homelander doctor --config-dir ~/nix-config
```

If using Intel/AMD Mesa GPU acceleration, run the one-time setup:

```bash
cd ~/nix-config && just gpu-setup
```

## Wave 2: Migrate Flatpaks & Enable Per-Project Dev Shells

1. Inspect Flatpaks and enable `modules/home/flatpak.nix`:
   ```bash
   ./bin/homelander migrate-flatpaks --config-dir ~/nix-config --enable-module --apply
   cd ~/nix-config && just switch
   ```
2. Test your user-scope Flatpaks (`~/.var/app/*` data is shared automatically), then remove duplicate `--system` copies:
   ```bash
   ./bin/homelander migrate-flatpaks --config-dir ~/nix-config --remove-system --apply
   ```
3. Add per-project dev environments without polluting global PATH:
   ```bash
   cd ~/nix-config && just new-dev python /path/to/project
   ```

## Wave 3: Optional GUI Apps & Staged Arch Cleanup

1. Add or toggle GUI apps via **Tab `2` (Search & Install)** / **Tab `3` (Packages & Modules)** in the TUI, or uncomment them in `~/nix-config/modules/home/gui.nix` and run `just switch` (or `Safe Switch` in the TUI).
2. Preview safe Arch package removals (checks active Nix binary in `PATH` and zero `pacman -Qi` reverse dependencies):
   ```bash
   ./bin/homelander cleanup-arch --config-dir ~/nix-config
   ```
3. Apply removal once satisfied, then sync your host manifest:
   ```bash
   ./bin/homelander cleanup-arch --config-dir ~/nix-config --apply
   cd ~/nix-config && just sync-manifest
   ```
