# Homelander Usage Guide

`homelander` is a zero-dependency CLI and automation toolkit for migrating an Arch or Manjaro Linux system to **Arch/Manjaro + system-wide Nix + standalone Home Manager** safely and reversibly.

All destructive or system-modifying commands default to `--dry-run` unless you pass `--apply`.

---

## 1. Prerequisites & Running `homelander`

### Requirements
- Arch Linux or Manjaro Linux (host with `python3 >= 3.11`, `pacman`, `git`)
- For the interactive TUI: `python-textual` (`sudo pacman -S python-textual`, or bundled automatically via `nix run github:rustedhaxor-pixel/homelander`) — core CLI commands remain zero-dependency
- `sudo` privileges only when installing/uninstalling Nix or removing Arch packages
- Optional: `flatpak`, `lspci` (`pciutils`), `just`

### Ways to Invoke `homelander`

1. **Interactive Terminal UI** (running `homelander` with no arguments on a TTY, or explicitly):
   ```bash
   ./bin/homelander
   ./bin/homelander tui --config-dir ~/nix-config
   ```
2. **Directly from a cloned repository** (no installation required):
   ```bash
   git clone https://github.com/rustedhaxor-pixel/homelander.git
   cd homelander
   ./bin/homelander --version
   ```
3. **Add to your user `PATH`** (handy so `just` recipes inside `~/nix-config` can call `homelander` from anywhere):
   ```bash
   ln -sf "$PWD/bin/homelander" ~/.local/bin/homelander
   ```
4. **Run directly via Nix Flakes** (bundles `python-textual` automatically):
   ```bash
   nix run github:rustedhaxor-pixel/homelander
   nix run github:rustedhaxor-pixel/homelander -- --help
   ```

---

## 2. Terminal UI (TUI) & Guarded Switch

Launching `homelander` in an interactive terminal opens a 5-tab Textual control center:

- **Tab `1` — Dashboard & Commands**: Shows host status (`user@host`, GPU, Nix/nh state, rollback timer `X`), one-click buttons for `Safe Switch (Guard)` (`s`), `Dry Build`, `Audit`, `Doctor`, `Init`, `Backup`, `Drift`, `Update Flake`, `GC`, and `Rollback`, plus a live output log.
- **Tab `2` — Search & Install (`nixpkgs` + `NUR`)**: Search both your locked `nixpkgs` flake input and the cached Nix User Repository (`NUR`), inspect versions/descriptions/installed status, install straight into `core-cli.nix`, `gui.nix`, or `nur.nix` (automatically wiring `nix-community/NUR` + `nur.overlays.default` in `flake.nix` when needed), trigger `Install & Safe Switch`, or remove packages.
- **Tab `3` — Packages & Modules**: Toggle `services.flatpak.enable`, toggle/add packages in `modules/home/core-cli.nix`, `modules/home/gui.nix`, and `modules/home/nur.nix` (every edit is syntax-checked with `nix-instantiate --parse` and auto-reverted if invalid), format with `nix fmt`, or open files in `$EDITOR`.
- **Tab `4` — Drift & Arch Cleanup**: Inspect `pacman`/AUR drift and review `[READY]` vs `[SKIP]` Arch cleanup candidates.
- **Tab `5` — Settings**: Configure:
  - **Rollback timer `X` (seconds, `5`–`600`, default `30`)**
  - Config repo path, flake target, custom post-switch smoke command, GC retention
  - Auto-fix toggles (`auto git add`, `auto backup`, `nixfmt`, `retry sd-switch`, `discard repo edits on rollback`)
  - Persisted outside your Nix repo at `~/.config/homelander/settings.json` so repo rollbacks never wipe your settings.

### How Guarded Switch & Auto-Rollback Work
1. **Pre-flight & Safe Auto-Fixes**: Backs up dotfiles, records the active Home Manager generation, stages untracked flake files (`git add`), formats `.nix` files (`nixfmt`), and runs a **dry-build gate** first (so syntax errors never touch your live profile).
2. **Switch + Retry**: Activates via `nh home switch -b hm-backup` (or bootstrap fallback), retrying automatically on transient `sd-switch` timeouts.
3. **Strict Post-Switch Smoke Checks**: Verifies your login shell starts cleanly (`$SHELL -l -c true`), `git --version` works, `doctor` has zero `[FAIL]` checks, and any custom smoke command passes. Any failure triggers **immediate rollback**.
4. **`X`-Second Detached Watchdog + Countdown**: Arms a detached background watchdog process (`_watchdog`) alongside a live TUI countdown modal. If you don't confirm within `X` seconds—even if your terminal crashes or freezes—the watchdog automatically reverts to the previous Home Manager generation and restores your pre-switch dotfiles (keeping your `~/nix-config` edits intact unless `revert_repo_on_rollback` is enabled).

---

## 3. Quick End-to-End Walkthrough

Follow this order on a live Arch/Manjaro workstation:

```bash
# 1. Inspect installed packages, Flatpaks, GPU, shell, and ~/.config secrets
homelander audit --write-report /tmp/migration-audit.md

# 2. Scaffold a modular Home Manager repo at ~/nix-config
homelander init --target ~/nix-config --gui-mode hybrid

# 3. Preview, then install system-wide Nix (Determinate Nix recommended)
homelander install-nix --installer determinate
homelander install-nix --installer determinate --apply

# 4. Open a fresh terminal so `nix` is in PATH, back up dotfiles, and bootstrap HM
homelander backup --apply
homelander switch --config-dir ~/nix-config

# 5. Open a fresh shell and check overall health
homelander doctor --config-dir ~/nix-config

# 6. (Intel/AMD Mesa only) One-time host OpenGL/Vulkan link for Nix GUI apps
cd ~/nix-config && just gpu-setup

# 7. (Optional) Migrate system Flatpaks to user-scope nix-flatpak
homelander migrate-flatpaks --config-dir ~/nix-config --enable-module --apply
cd ~/nix-config && just switch
# After verifying your Flatpak apps launch properly:
homelander migrate-flatpaks --config-dir ~/nix-config --remove-system --apply

# 8. Preview and remove Arch packages now served by Nix, then sync manifest
homelander cleanup-arch --config-dir ~/nix-config
homelander cleanup-arch --config-dir ~/nix-config --apply
cd ~/nix-config && just sync-manifest
```

---

## 4. CLI Command Reference

Global options:
- `--version` — Print version and exit
- `-h`, `--help` — Print help for `homelander` or any subcommand

### `homelander tui`
Launches the interactive Textual terminal UI (also launched when running bare `homelander` on a TTY).

```bash
homelander tui [--config-dir DIR]
```

### `homelander search`
Search `nixpkgs` (locked flake input) and `NUR` (`nur.nix-community.org` cached index):

```bash
homelander search QUERY [--source {all,nixpkgs,nur}] [--config-dir DIR] [--limit N] [--refresh-nur] [--json]
```

### `homelander audit`
Inspects explicit native packages (`pacman -Qqen`), foreign/AUR packages (`pacman -Qqem`), Flatpak apps, GPU vendor, `~/.local/bin/delta` collisions, and `~/.config/*` for secrets.

```bash
homelander audit [--write-report PATH] [--json PATH] [--verify-nixpkgs]
```

- `--write-report PATH` — Write a Markdown migration report (prints to stdout if neither `--write-report` nor `--json` is given).
- `--json PATH` — Write machine-readable JSON output.
- `--verify-nixpkgs` — Verify candidate package attribute names via `nix eval --raw nixpkgs#<attr>.pname` (skips gracefully if Nix is not installed yet).

### `homelander init`
Generates a complete, Git-initialized Nix + Home Manager flake repository tailored to your host.

```bash
homelander init [--target DIR] [--gui-mode {hybrid,nix,cli-only}] [--enable-flatpak] [--no-git] [--dry-run] [--force]
```

- `--target DIR` — Destination repository path (default: `~/nix-config`).
- `--gui-mode` — Controls `modules/home/gui.nix`:
  - `hybrid` *(default)*: Enables GPU integration and emits detected GUI apps as commented Wave 3 entries.
  - `nix`: Enables detected GUI apps in `home.packages` immediately.
  - `cli-only`: Leaves GUI apps commented out.
- `--enable-flatpak` — Enable `services.flatpak` in `modules/home/flatpak.nix` immediately (default: `lib.mkDefault false`).
- `--no-git` — Skip `git init -b main`.
- `--dry-run` — List files that would be created without writing anything.
- `--force` — Allow writing into a non-empty target directory.

> **Secret Protection**: `init` scans candidate dotfiles (`~/.config/fish/config.fish`, `~/.config/zed/settings.json`) before copying and skips any file matching credential/token/private-key patterns.

### `homelander install-nix`
Installs system-wide multi-user Nix and configures Flakes + `trusted-users`.

```bash
homelander install-nix [--installer {determinate,pacman,upstream}] [--user USERNAME] [--init {systemd,none}] [--no-confirm] [--apply]
```

- `--installer` — `determinate` *(default)*, `pacman`, or `upstream`.
- `--user USERNAME` — User added to `trusted-users` (default: current `$USER`).
- `--init` — `systemd` *(default)* or `none` (useful inside Docker containers).
- `--no-confirm` — Pass non-interactive flag to Determinate installer.
- `--apply` — Execute the installation (omitting `--apply` runs `--dry-run`).

### `homelander backup` & `homelander restore`
Create and restore timestamped snapshots of dotfiles managed or touched by Home Manager (`~/.gitconfig`, `~/.config/git/config`, `~/.config/fish/config.fish`, `~/.config/fish/conf.d/10-home-manager.fish`, `~/.config/zed/settings.json`, `~/.config/micro/bindings.json`, `~/.config/tmux/tmux.conf`).

```bash
homelander backup [--dest DIR] [--apply]
homelander restore BACKUP_DIR [--apply]
```

- Default backup destination: `~/.local/share/homelander-backups/<YYYYMMDD-HHMMSS>/`.
- Both commands run in dry-run mode unless `--apply` is passed.

### `homelander switch`
Builds and activates your Home Manager flake configuration. Uses `nh home switch -b hm-backup` when `nh` is available, or falls back to `scripts/bootstrap-hm.sh` on first run.

```bash
homelander switch [--config-dir DIR] [--target USER@HOST] [--dry-run] [--guarded]
```

- `--config-dir DIR` — Flake directory (default: `~/nix-config`).
- `--target USER@HOST` — `homeConfigurations` attribute name (default: `<username>@<hostname>`).
- `--dry-run` — Build via `nh home build` (or preview bootstrap command) without switching.
- `--guarded` — Run pre-flight auto-fixes, strict smoke checks, and arm the `X`-second detached rollback watchdog.

### `homelander confirm` & `homelander rollback`
Manually confirm an active guarded switch (disarming the watchdog) or roll back immediately from any terminal:

```bash
homelander confirm [--switch-id ID]
homelander rollback [--config-dir DIR]
```

### `homelander drift`
Compares live `pacman -Qqen` and `pacman -Qqem` packages against a tracked host manifest (`+` newly installed unmanaged packages, `-` removed packages).

```bash
homelander drift [--manifest PATH] [--update-manifest] [--strict]
```

- `--manifest PATH` — Manifest file (default: `~/nix-config/hosts/<hostname>/arch-packages.txt`).
- `--update-manifest` — Overwrite the manifest with current live `pacman` native and AUR lists.
- `--strict` — Exit with status `1` if drift is detected (useful in CI/pre-switch checks).

### `homelander cleanup-arch`
Checks which explicitly installed Arch packages are superseded by Nix and safe to remove. A package is marked `[READY]` **only** when:
1. All mapped binaries resolve inside `/nix/store/`, `~/.nix-profile`, or `~/.local/state/nix/profiles`.
2. `pacman -Qi <pkg>` reports `Required By: None`.

```bash
homelander cleanup-arch [--config-dir DIR] [--packages PKG ...] [--apply]
```

- `--config-dir DIR` — Flake directory used to infer declared Nix packages from `modules/home/*.nix` (default: `~/nix-config`).
- `--packages PKG ...` — Override auto-detection with explicit Arch package names.
- `--apply` — Run `sudo pacman -Rns --noconfirm` on `[READY]` packages (default is dry-run).

### `homelander migrate-flatpaks`
Audits `system` vs `user` Flatpaks for transitioning to `nix-flatpak`.

```bash
homelander migrate-flatpaks [--config-dir DIR] [--enable-module] [--remove-system] [--apply]
```

- `--enable-module` — Flip `services.flatpak.enable` from `lib.mkDefault false` to `true` in `modules/home/flatpak.nix` (when `--apply` is passed).
- `--remove-system` — Uninstall `--system` Flatpaks **only** if the same application ID is already confirmed installed in `user` scope.
- `--apply` — Apply edits/uninstalls (default is dry-run).

### `homelander doctor`
Runs non-destructive health checks across Nix, `nh`, `just`, `/run/opengl-driver` (for Intel/AMD GPUs), duplicate `~/.gitconfig` vs `~/.config/git/config`, `~/.local/bin/delta` PATH collision protection, and manifest drift.

```bash
homelander doctor [--config-dir DIR]
```

Exits `0` if no `[FAIL]` checks occur (may print `[WARN]` for optional/not-yet-completed waves).

### `homelander uninstall`
Reverses user-level Home Manager hooks/symlinks/caches and runs the system Nix uninstaller (`/nix/nix-installer uninstall --no-confirm`, `pacman -Rns nix`, or `/nix` cleanup).

```bash
homelander uninstall [--apply]
```

Defaults to `--dry-run`.

---

## 4. Standalone Shell Scripts (`scripts/`)

You can invoke the Bash scripts directly without `homelander`:

- `scripts/install-nix.sh [--installer determinate|pacman|upstream] [--user USER] [--init systemd|none] [--no-confirm] [--dry-run|--apply]`
- `scripts/bootstrap-hm.sh [--flake-dir DIR] [--target USER@HOST] [--dry-run|--apply]`
- `scripts/uninstall-nix.sh [--dry-run|--apply]`

---

## 5. Daily Workflow Inside `~/nix-config` (`just`)

Once `~/nix-config` is generated and activated, use `just` inside `~/nix-config`:

| Command | Action |
| :--- | :--- |
| `just switch` | Build & activate Home Manager with `nh` colored diff and `-b hm-backup` |
| `just test` | Dry-build configuration (`nh home build .`) without activating |
| `just update` | Run `nix flake update` and show `flake.lock` diff |
| `just rollback [GEN]` | List recent generations and activate the previous (or specified) generation |
| `just gc` | Prune generations older than 7 days while keeping at least 5 (`nh clean all`) |
| `just audit` | Refresh `hosts/<hostname>/migration-audit.md` |
| `just drift` | Check for untracked `pacman`/AUR package changes |
| `just sync-manifest` | Update `hosts/<hostname>/arch-packages.txt` from live system |
| `just backup` | Snapshot dotfiles via `homelander backup --apply` |
| `just cleanup-arch` | Check which migrated Arch packages are safe to remove |
| `just gpu-setup` | Run Home Manager's one-time `sudo .../non-nixos-gpu-setup` for Intel/AMD Mesa |
| `just new-dev <lang> [dir]` | Scaffold `flake.nix` + `.envrc` (`rust`, `go`, `python`, `node-bun`) and run `direnv allow` |
| `just fmt` | Format Nix files with `nixfmt` |

---

## 6. Troubleshooting & Recovery

- **Nix GUI apps fail to start or lack hardware acceleration (Intel/AMD)**: Run `cd ~/nix-config && just gpu-setup` once to populate `/run/opengl-driver`.
- **NVIDIA GPU**: Keep proprietary NVIDIA drivers on Arch; do not enable `targets.genericLinux.gpu.enable`. Wrap specific GUI apps with `nixGLNvidia` or keep them native/Flatpak.
- **Duplicate `~/.gitconfig` warning in `doctor`**: Home Manager writes `~/.config/git/config`. Once verified (`git config --list --show-origin`), remove the old `~/.gitconfig` (keep your backup).
- **Zed `delta` CLI collision**: If `~/.local/bin/delta` exists before `init`, `homelander` automatically wires `pkgs.delta` by Nix store path in `git.nix` and skips `programs.delta` so Zed's CLI is never shadowed.
- **Home Manager rollback**: Run `cd ~/nix-config && just rollback` (or `home-manager generations` to pick a specific generation).
- **Restore backed-up dotfiles**: Run `homelander restore ~/.local/share/homelander-backups/<timestamp> --apply`.
- **Full uninstall**: Preview with `homelander uninstall`, then run `homelander uninstall --apply`.
