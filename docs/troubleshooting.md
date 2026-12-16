# Troubleshooting & Recovery Guide

Common issues when running **Arch/Manjaro + Nix + Home Manager** and how `homelander` handles or resolves them.

---

## 1. Switch & Activation Issues

### `sd-switch` / `timed out waiting on channel` (Flatpaks)
- **Cause**: On the first `nix-flatpak` activation, `flatpak-managed-install.service` downloads runtimes/apps from Flathub and may exceed systemd's D-Bus switch timeout.
- **Fix**: `homelander switch --guarded` automatically retries once when `retry_sd_switch` is enabled. You can also check progress via:
  ```bash
  systemctl --user status flatpak-managed-install.service
  journalctl --user -u flatpak-managed-install.service -n 30 --no-pager
  ```

### `Path '...' does not exist` during Flake Build
- **Cause**: Nix flakes ignore files inside a Git repository that have not been `git add`ed.
- **Fix**: Guarded Switch runs `git add -A` automatically (`auto_git_add = true`). Manually: `git -C ~/nix-config add -A`.

### `Existing file '...' is in the way`
- **Cause**: An existing file under `~/.config` or `~/` conflicts with a Home Manager symlink.
- **Fix**: Run `homelander backup --apply` and switch with `-b hm-backup` (`just switch` and guarded switch already do this automatically).

---

## 2. Desktop, GPU, Shell & Locale Quirks

### Nix GUI Apps Fail to Open an OpenGL/Vulkan Context (Intel / AMD)
- **Cause**: Non-NixOS hosts don't have `/run/opengl-driver` by default.
- **Fix**: Run the one-time setup helper inside `~/nix-config`:
  ```bash
  cd ~/nix-config && just gpu-setup
  ```
  Verify `/run/opengl-driver` exists (`homelander doctor` checks this automatically for Intel/AMD).

### NVIDIA Proprietary Drivers
- **Cause**: `targets.genericLinux.gpu.enable` targets open-source Mesa drivers, not proprietary NVIDIA blobs.
- **Fix**: `homelander init` sets `targets.genericLinux.gpu.enable = false` on NVIDIA hosts. Wrap individual GUI apps with `nixGLNvidia` or keep heavy GPU apps on Manjaro/Flatpak.

### Fish `PATH` or Prompt (`tide`) Issues
- **Cause**: Using `programs.fish.enable = true` with read-only `/nix/store` links breaks `tide configure` and interactive plugin updates.
- **Fix**: `homelander` leaves `/usr/bin/fish` as your Manjaro login shell and symlinks `dotfiles/fish/config.fish` via `mkOutOfStoreSymlink`, adding Nix paths and `direnv`/`zoxide`/`fzf` hooks in `~/.config/fish/conf.d/10-home-manager.fish`.

### Duplicate `~/.gitconfig` Warning in `homelander doctor`
- **Cause**: Home Manager writes `~/.config/git/config`, while your legacy `~/.gitconfig` may still exist.
- **Fix**: Verify `git config --list --show-origin` shows all your settings in `~/.config/git/config`, confirm your backup exists in `~/.local/share/homelander-backups/`, then `rm ~/.gitconfig`.

### Mixed Locale Warnings (`LOCALE_ARCHIVE_2_27`)
- **Cause**: Non-NixOS `targets.genericLinux.enable = true` sets `LOCALE_ARCHIVE_2_27` inside `10-home-manager.conf` so Nix binaries read compatible glibc locale data.
- **Fix**: Ensure `targets.genericLinux.enable = true` is set in `hosts/<hostname>/home.nix` and log out/in after first activation.

---

## 3. Arch Cleanup & Flatpak Migration

### `cleanup-arch` Skips Packages (`Required by Arch packages -> ...`)
- **Cause**: Another installed Arch package depends on it (e.g. `timeshift` requires `rsync`, or `rarcrack` requires `7zip`/`unrar`).
- **Fix**: Leave those packages on Arch—removing them with `pacman -Rns` would break host packages. Only remove packages marked `[READY]`.

### Duplicate System + User Flatpaks
- **Cause**: Existing Arch Flatpaks are typically `system`-wide, while `nix-flatpak` installs `user`-scope Flatpaks (both share `~/.var/app/*` data).
- **Fix**: Verify your user-scope Flatpaks launch with your existing logins/data, then run:
  ```bash
  homelander migrate-flatpaks --config-dir ~/nix-config --remove-system --apply
  ```

---

## 4. Rollback & Full Uninstall

- **Roll back a pending guarded switch**: `homelander rollback`
- **Roll back to a specific HM generation**: `cd ~/nix-config && just rollback` (or `home-manager generations`)
- **Restore backed-up dotfiles**: `homelander restore ~/.local/share/homelander-backups/<timestamp> --apply`
- **Complete clean removal of Nix & Home Manager**:
  ```bash
  homelander uninstall           # dry-run preview
  homelander uninstall --apply   # removes user state + runs /nix/nix-installer uninstall or pacman -Rns nix
  ```
