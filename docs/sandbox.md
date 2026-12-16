# Arch Linux Docker Sandbox Guide

The `sandbox/` directory provides a real `archlinux:latest` container preloaded with `pacman`, `fish`, `git`, `python`, `python-textual`, `python-pytest`, `htop`, `micro`, `inxi`, `zip`, `rsync`, realistic dotfiles (including a dummy secret in `~/.config/rclone/rclone.conf`), and a stub `~/.local/bin/delta` binary.

## Automated E2E Modes

### Fast Mode (Recommended for CI & Quick Iteration)
Builds `homelander-arch-sandbox:latest` and runs `audit`, `init`, `backup`/`restore`, `drift`, `cleanup-arch` safety skips, `install-nix --dry-run`, `doctor`, `uninstall --dry-run`, and a headless Textual TUI smoke check against real `pacman` inside the container without downloading Nix:

```bash
just sandbox-test
# or: ./sandbox/run-sandbox-tests.sh --mode fast
```

### Full-Nix Mode (Full End-to-End with Real Determinate Nix & Home Manager)
Downloads and installs Determinate Nix (`--init none`) inside the container, starts `nix-daemon`, bootstraps Home Manager, verifies migrated binaries resolve inside `/nix/store`, runs `homelander cleanup-arch --apply` to remove superseded `pacman` packages, and verifies `drift` and `doctor`:

```bash
just sandbox-full
# or: ./sandbox/run-sandbox-tests.sh --mode full-nix
```

## Interactive Sandbox Shell

Drop into a live Fish shell as `tester` inside the Arch container with the repo mounted at `/workspace`:

```bash
just sandbox-shell
```

Inside the container you can launch the interactive TUI (`./bin/homelander`), run any CLI command, or run `pytest -v` freely and discard the container on exit (`--rm`).
