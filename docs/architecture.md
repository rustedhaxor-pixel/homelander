# Architecture & Design Decisions

## 1. Arch/Manjaro vs. Nix Boundary

On a non-NixOS distribution (Arch or Manjaro), Nix should manage your **user space** while the host OS keeps owning **hardware and system infrastructure**:

- **Keep on Arch/Manjaro**: Kernel (`linux*`), bootloader (`grub`, `mkinitcpio`), Btrfs/Timeshift snapshots, display manager (`gdm`), GNOME Shell & extensions, `NetworkManager`/VPN integrations, `docker`, `virtualbox`, `yubikey-manager`, `apparmor`, and your login shell binary (`/usr/bin/fish` or `/usr/bin/zsh`) so PAM/login never breaks if Nix state changes.
- **Move to Nix + Home Manager**: CLI tools, terminal multiplexers, Git config, `direnv` + `nix-direnv`, `nh` garbage collection, per-project dev shells, XDG desktop integration, and selected user GUI apps.

## 2. Hybrid Dotfiles (`mkOutOfStoreSymlink`)

Pure Nix symlinks into `/nix/store` are read-only, which breaks interactive wizards like Fish's `tide configure` or GUI settings editors like Zed. `homelander` uses:

- **Pure declarative HM modules** for stable configs (`git.nix`, `dev-env.nix`, `core-cli.nix`, `flatpak.nix`).
- **Mutable out-of-store symlinks** (`config.lib.file.mkOutOfStoreSymlink`) for fast-iterating configs (`dotfiles/fish/config.fish`, `dotfiles/zed/settings.json`), paired with `conf.d/10-home-manager.fish` for Nix PATH/hooks.

## 3. GPU Acceleration on Non-NixOS

- **Intel / AMD (Mesa)**: `targets.genericLinux.gpu.enable = true` exposes Mesa/VA-API drivers via `/run/opengl-driver` using Home Manager's one-time `non-nixos-gpu-setup` helper—no `nixGL` wrapper boilerplate per app.
- **NVIDIA (Proprietary)**: `homelander init` sets `targets.genericLinux.gpu.enable = false` and comments where `nixGLNvidia` or host binaries should be preferred.

## 4. Binary Collision & Secret Protection

- **Zed's Delta CLI (`~/.local/bin/delta`)**: If a non-Nix `delta` binary exists in `~/.local/bin/delta`, `homelander` omits `programs.delta` and wires `pkgs.delta` by store path (`${pkgs.delta}/bin/delta`) in `git.nix` so `PATH` is never shadowed.
- **Secret Scanning**: Before copying any dotfile during `init`, `scan_for_secrets()` checks for private keys, API tokens, and `token=`/`password=` assignments, refusing to copy sensitive files (such as `~/.config/rclone/rclone.conf`) into the Git repo.

## 5. Rollback & Clean Uninstall

Every Home Manager switch passes `-b hm-backup`, and `scripts/uninstall-nix.sh` restores `config.fish.backup` (if present), removes user-level Nix/HM state and systemd units, and invokes `/nix/nix-installer uninstall` (or `pacman -Rns nix`) cleanly.

## 6. Guarded Switch & Detached Watchdog

`switch_guard.py` adds a dead-man's switch around profile activation:
1. Pre-flight dotfile backup, generation capture, auto `git add`, `nixfmt`, and a **dry-build gate**.
2. Activation with deterministic auto-fix retries (such as `sd-switch` timeouts).
3. Strict post-switch smoke checks (`$SHELL -l -c true`, `git`, `doctor`, optional custom command).
4. A detached background `_watchdog` process (`start_new_session=True`) alongside a live TUI countdown (`X` seconds) so even if the terminal freezes or crashes, unconfirmed switches revert automatically.

## 7. XDG State & NUR Overlay Layout

- **Settings**: `~/.config/homelander/settings.json` (kept independent of `~/nix-config` so repo rollbacks never wipe user safety settings).
- **NUR Index Cache**: `~/.cache/homelander/nur-index.json` (6-hour TTL for fast offline/TUI search).
- **Watchdog State & Logs**: `~/.local/state/homelander/pending-switch.json` and `watchdog.log`.
- **NUR Overlay**: Generated flakes wire `github:nix-community/NUR` (`nur.overlays.default`) and `modules/home/nur.nix`, and `ensure_nur_configured()` patches older repos safely with `nix-instantiate --parse` guards.
