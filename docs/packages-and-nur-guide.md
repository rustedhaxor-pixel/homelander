# Packages, `nixpkgs`, NUR & Dev-Shell Guide

`homelander` gives you a clean split between **global user tools** (`core-cli.nix`, `gui.nix`, `nur.nix`), **sandboxed desktop apps** (`flatpak.nix`), and **per-project toolchains** (`direnv` + `templates/`).

---

## 1. Searching `nixpkgs` & `NUR`

### Via the TUI (Tab `2` — Search & Install)
1. Press `2` to open **Search & Install**.
2. Type a query (e.g. `ripgrep`, `ublock`, `ghostty`) and press `Enter` (or click `Search`).
3. Filter by source using `All*`, `nixpkgs`, or `NUR`.
4. Select a row in the results table and click:
   - **`Install -> CLI`** — adds to `modules/home/core-cli.nix`
   - **`Install -> GUI`** — adds to `modules/home/gui.nix`
   - **`Install -> NUR`** — adds to `modules/home/nur.nix` (auto-configures NUR overlay if missing)
   - **`Install & Safe Switch`** — installs to the matching module and launches the guarded switch flow
   - **`Remove`** — comments out / disables the package across `core-cli.nix`, `gui.nix`, and `nur.nix`

### Via the CLI (`homelander search`)
```bash
# Search both locked nixpkgs and cached NUR
homelander search ripgrep

# Search only NUR and force-refresh the local index cache
homelander search firefox --source nur --refresh-nur

# Machine-readable JSON output
homelander search jq --source nixpkgs --json
```

### How Search Works Under the Hood
- **`nixpkgs`**: Runs `nix search --option flake-registry "" --inputs-from ~/nix-config nixpkgs <query> --json`, querying your exact locked `nixpkgs` revision offline/fast without hitting external flake registries.
- **`NUR`**: Fetches `https://nur.nix-community.org/index.json` and caches it for 6 hours at `~/.cache/homelander/nur-index.json` (respecting `XDG_CACHE_HOME`). Click `Refresh NUR` or pass `--refresh-nur` anytime to pull fresh NUR updates.

---

## 2. How NUR Integration Works

Fresh repos created by `homelander init` already include:
- `inputs.nur` (`github:nix-community/NUR`, following `nixpkgs`) and `nur.overlays.default` in `flake.nix`
- `modules/home/nur.nix` imported in `hosts/<hostname>/home.nix`

If you run `homelander` against an **older** `~/nix-config` that didn't have NUR wired yet, installing any `nur.repos.*` package automatically patches `flake.nix`, adds `modules/home/nur.nix`, imports it in `hosts/<hostname>/home.nix`, and verifies every modified file with `nix-instantiate --parse`.

> **Security & Build Note for NUR**: Unlike `nixpkgs`, NUR packages come from individual community repositories (`nur.repos.<owner>.*`) and often build from source without `cache.nixos.org` binary cache hits. Always inspect the upstream repo (`https://github.com/nix-community/NUR/blob/main/repos.json`) before trusting third-party NUR expressions, and prefer `nixpkgs` when a package exists in both.

---

## 3. Package Placement Rules & Tips

- **Unfree packages** (e.g. `claude-code`, `unrar`, `google-chrome`): `config.allowUnfree = true;` is pre-configured in generated `flake.nix`.
- **Zed `delta` CLI collision**: When `~/.local/bin/delta` exists outside Nix, `homelander` wires `${pkgs.delta}/bin/delta` directly in `programs.git.settings` instead of enabling `programs.delta`, keeping `PATH` collision-free.
- **Toggling packages safely**: All edits in Tab `2` and Tab `3` run through `nix-instantiate --parse` before saving. If an attribute is malformed, the file is automatically reverted to its previous content.

---

## 4. Per-Project Dev Shells (`direnv` + `nix-direnv`)

Instead of polluting global `home.packages` with conflicting Python/Node/Go/Rust versions, generated `~/nix-config` repos include `templates/` for `just new-dev`:

```bash
cd ~/nix-config
just new-dev rust ~/Projects/my-rust-app
just new-dev go ~/Projects/my-go-app
just new-dev python ~/Projects/my-py-app
just new-dev node-bun ~/Projects/my-web-app
```

Each command copies a minimal `flake.nix` + `.envrc` (`use flake`) into your project directory (refusing to overwrite an existing `flake.nix`) and runs `direnv allow`. Entering that directory in Fish/Bash automatically activates the exact toolchain cached via `nix-direnv`.
