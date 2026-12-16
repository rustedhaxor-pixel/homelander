# TUI & Guarded Rollback Guide

The `homelander` Textual terminal UI gives you a single, keyboard-friendly control center for editing your Nix + Home Manager config, searching `nixpkgs` and `NUR`, running guarded switches, and recovering safely from mistakes.

---

## 1. Launching & Navigation

Launch the TUI from any interactive terminal:

```bash
homelander
# or explicitly:
homelander tui --config-dir ~/nix-config
```

### Global Keybindings
| Key | Action |
| :--- | :--- |
| `1` | Switch to **Dashboard & Commands** |
| `2` | Switch to **Search & Install (`nixpkgs` + `NUR`)** |
| `3` | Switch to **Packages & Modules** |
| `4` | Switch to **Drift & Arch Cleanup** |
| `5` | Switch to **Settings** |
| `s` | Run **Safe Switch (Guard)** immediately |
| `r` | Refresh status banner and package views |
| `q` | Quit TUI |

---

## 2. Tab Overview

1. **Dashboard & Commands (`1`)**:
   - Top banner shows live `<user>@<host>`, OS, GPU vendor, `nix` / `nh` availability, flake repo status, and your active rollback timeout `X`.
   - One-click buttons for `Safe Switch (Guard)`, `Dry Build`, `Audit System`, `Doctor`, `Init Repo`, `Backup Dotfiles`, `Check Drift`, `Update Flake`, `GC Store`, and `Rollback Prev`, with streaming output in the log pane.
2. **Search & Install (`2`)**:
   - Search locked `nixpkgs` and cached `NUR` packages, inspect versions/descriptions/installed status, install straight to `core-cli.nix`, `gui.nix`, or `nur.nix`, trigger `Install & Safe Switch`, or remove active packages.
   - See the [Packages & NUR Guide](packages-and-nur-guide.md) for details.
3. **Packages & Modules (`3`)**:
   - Toggle `services.flatpak.enable`, toggle individual packages `[ON]`/`[OFF]` across `core-cli.nix`, `gui.nix`, and `nur.nix`, format with `nix fmt`, or open `.nix` files directly in `$EDITOR` (suspending the TUI cleanly until the editor exits).
   - Every toggle is verified with `nix-instantiate --parse` and automatically reverted if invalid Nix syntax is produced.
4. **Drift & Arch Cleanup (`4`)**:
   - Diff live `pacman -Qqen`/`pacman -Qqem` against `hosts/<hostname>/arch-packages.txt`, sync the manifest, and check which Arch packages are `[READY]` for `sudo pacman -Rns`.
5. **Settings (`5`)**:
   - Persisted independently at `~/.config/homelander/settings.json` (respecting `XDG_CONFIG_HOME`) so rolling back `~/nix-config` never wipes your safety settings.

---

## 3. Settings Submenu Reference

| Setting | Default | Description |
| :--- | :--- | :--- |
| **Rollback timer `X` (seconds)** | `30` (`5`–`600`) | Post-switch confirmation window before the detached watchdog auto-rolls back. |
| **Nix Config Directory** | `~/nix-config` | Path to your Home Manager flake repository. |
| **Flake Target** | `""` (auto) | `homeConfigurations` attribute (`<user>@<host>` when blank). |
| **Custom Post-Switch Smoke Cmd** | `""` | Optional shell command run after switching (e.g. `fish -c 'type -q nvim'`); non-zero exit triggers immediate rollback. |
| **GC Keep Since / Keep Count** | `7d` / `5` | Retention args passed to `nh clean all`. |
| **Auto `git add` untracked files** | `true` | Automatically stages new `.nix` files before flake build so Nix can see them. |
| **Auto backup dotfiles on switch** | `true` | Snapshots managed dotfiles to `~/.local/share/homelander-backups/switch-<ts>/` before activating. |
| **Auto format `.nix` (`nixfmt`)** | `true` | Formats `.nix` files before building. |
| **Retry switch on `sd-switch` timeout** | `true` | Retries switch once if systemd user unit activation times out (e.g. Flatpak download). |
| **Discard repo edits on rollback** | `false` | When `false`, rollback reverts your live HM generation + dotfiles while keeping your `~/nix-config` edits so you can inspect `git diff`. |

---

## 4. Guarded Switch & Detached Watchdog Flow

```text
[Pre-flight]
  ├─ Snapshot dotfiles (auto_backup)
  ├─ Record active HM generation path
  ├─ Stage untracked files (auto_git_add) & nixfmt (auto_format)
  └─ Dry-build gate (nh home build / nix build --no-link)
        └─ Fails? ─▶ Safe auto-fix (e.g. git add) + retry once
                      └─ Still fails? ─▶ ErrorDiagnosisModal (live profile untouched)

[Activation]
  └─ nh home switch -b hm-backup (or bootstrap-hm.sh)
        └─ sd-switch timeout? ─▶ Retry once

[Strict Post-Switch Smoke Checks]
  ├─ $SHELL -l -c true
  ├─ git --version
  ├─ homelander doctor (0 FAILs)
  └─ Optional custom_smoke_cmd
        └─ Any FAIL? ─▶ Immediate rollback (no wait for X)

[Confirmation Window (X seconds)]
  ├─ Spawns detached background `_watchdog` process (survives terminal crash/freeze)
  ├─ Opens live ConfirmSwitchModal countdown in TUI
  ├─ User clicks [Confirm & Keep] (or runs `homelander confirm`) ─▶ Watchdog exits
  └─ Timer X expires or user clicks [Roll Back Now] ─▶
        ├─ Runs previous_generation/activate
        ├─ Restores pre-switch dotfile backup
        └─ Optionally runs `git checkout -- .` if revert_repo_on_rollback=true
```

### Recovering from a Frozen or Closed Terminal

Because the watchdog runs as a detached background session (`start_new_session=True`, logging to `~/.local/state/homelander/watchdog.log`), closing or crashing your terminal **will not** leave a broken profile active—it rolls back automatically after `X` seconds.

If you open another terminal during the `X`-second window, you can control the pending switch directly:

```bash
homelander confirm   # Keep the new profile and disarm the watchdog
homelander rollback  # Roll back immediately without waiting for X seconds
```
