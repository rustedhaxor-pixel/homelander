# Contributing & Developer Guide

Thank you for contributing to `homelander`!

---

## 1. Repository Architecture

```text
bin/homelander                 # Executable CLI entrypoint (prepends src/ to sys.path)
src/homelander/
├── __init__.py                # Package version
├── cli.py                     # argparse CLI & subcommand dispatch
├── system.py                  # Host discovery (OS, GPU, shell, git, pacman, flatpak, secret scanner)
├── classifier.py              # Arch/Manjaro package classification rules & Arch->Nixpkgs mapping
├── templates.py               # Nix flake, HM modules, dev templates, justfile & README generators
├── nix_editor.py              # Syntax-guarded .nix package & NUR overlay editors
├── pkg_search.py              # Locked nixpkgs search & cached NUR index search
├── settings.py                # XDG-persisted HomelanderSettings (~/.config/homelander/settings.json)
├── switch_guard.py            # Pre-flight, auto-fix, smoke checks, detached watchdog & rollback
├── operations.py              # High-level CLI subcommand implementations
└── tui.py                     # Textual 5-tab TUI, modals & async workers
scripts/                       # Standalone Bash helpers (install-nix.sh, bootstrap-hm.sh, uninstall-nix.sh)
sandbox/                       # Arch Linux Docker sandbox + fast/full-nix E2E runner
tests/                         # pytest unit/TUI/watchdog tests + Bats script tests
```

---

## 2. Development Setup

Use Nix (`nix develop`) or native Arch packages (`sudo pacman -S python python-textual python-pytest shellcheck bats just`):

```bash
git clone https://github.com/rustedhaxor-pixel/homelander.git
cd homelander

# Run full local test & lint suite
just check

# Individual checks
pytest -v
shellcheck scripts/*.sh sandbox/*.sh
bats tests/test_scripts.bats
```

---

## 3. Coding & Safety Standards

1. **Zero external dependencies for core CLI**: All modules except `tui.py` must use Python 3.11+ stdlib only. Keep `textual` imported lazily inside `_launch_tui()` / `tui.py` so CLI subcommands work on bare Arch systems without `python-textual`.
2. **Dry-run by default**: Any operation that writes system files, removes Arch packages, modifies Nix installations, or overwrites dotfiles must default to `--dry-run` and require `--apply`.
3. **Parse-verify every generated or edited `.nix` file**:
   - `nix_editor.py` wraps writes in `_write_with_syntax_guard()` (`nix-instantiate --parse`).
   - `tests/test_scaffold.py` validates every template file with `nix-instantiate --parse`.
4. **Never commit secrets or real user data**:
   - Keep personal hostnames, usernames, emails, and niche personal package names out of `classifier.py` and tests.
   - Build synthetic secret test strings dynamically (e.g. `"sk-" + "dummy..."`) so static secret scanners do not trigger false positives.
5. **Shell scripts**: Must pass `shellcheck` with zero warnings and use `set -euo pipefail`.

---

## 4. Adding Package Mappings or Dev Templates

- **Arch → Nixpkgs rules**: Update `KNOWN_MAP`, `HOST_EXACT`, `HOST_PREFIXES`, or `HOST_SUFFIXES` in `src/homelander/classifier.py`, and add unit assertions in `tests/test_audit.py`.
- **Dev templates**: Add a `(flake_txt, envrc_txt)` pair to `DEV_TEMPLATES` in `src/homelander/templates.py` (automatically verified by `test_generated_nix_files_parse_cleanly`).

---

## 5. Sandbox Verification Before Opening a PR

Run the real Arch Linux container suite before submitting changes:

```bash
just sandbox-test   # Fast E2E in archlinux:latest (~15s once cached)
just sandbox-full   # Full Determinate Nix + Home Manager E2E in container
```
