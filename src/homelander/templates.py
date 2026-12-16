"""Nix flake, Home Manager module, dev template, and justfile generators."""

from __future__ import annotations

from pathlib import Path

from .system import HostInfo

BASELINE_CLI_PACKAGES = [
    "just",
    "ripgrep",
    "fd",
    "eza",
    "zoxide",
    "fzf",
    "btop",
    "htop",
    "jq",
    "yq-go",
    "lazygit",
    "micro",
    "wl-clipboard",
    "rsync",
    "_7zz",
    "unzip",
    "zip",
    "unrar",
    "inxi",
    "android-tools",
    "tree",
    "dust",
    "procs",
    "tokei",
    "nvd",
    "nixfmt",
]


def render_flake_nix(host: HostInfo) -> str:
    return f'''{{
  description = "Modular Home Manager & Arch Migration Flake for {host.target}";

  inputs = {{
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    home-manager = {{
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    }};

    nix-flatpak.url = "github:gmodena/nix-flatpak";

    nur = {{
      url = "github:nix-community/NUR";
      inputs.nixpkgs.follows = "nixpkgs";
    }};
  }};

  outputs =
    {{
      self,
      nixpkgs,
      home-manager,
      nix-flatpak,
      nur,
      ...
    }}@inputs:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs {{
        inherit system;
        config.allowUnfree = true;
        overlays = [ nur.overlays.default ];
      }};
    in
    {{
      formatter.${{system}} = pkgs.nixfmt;

      homeConfigurations."{host.target}" = home-manager.lib.homeManagerConfiguration {{
        inherit pkgs;
        extraSpecialArgs = {{ inherit inputs; }};
        modules = [
          nix-flatpak.homeManagerModules.nix-flatpak
          ./hosts/{host.hostname}/home.nix
        ];
      }};
    }};
}}
'''


def render_host_home_nix(host: HostInfo, shell_module_name: str, state_version: str = "26.11") -> str:
    return f'''{{ ... }}:

{{
  imports = [
    ../../modules/home/core-cli.nix
    ../../modules/home/git.nix
    ../../modules/home/{shell_module_name}
    ../../modules/home/dev-env.nix
    ../../modules/home/editors.nix
    ../../modules/home/gui.nix
    ../../modules/home/flatpak.nix
    ../../modules/home/nur.nix
  ];

  home = {{
    username = "{host.username}";
    homeDirectory = "{host.home}";
    stateVersion = "{state_version}";

    sessionVariables = {{
      EDITOR = "micro";
      VISUAL = "zed --wait";
      PAGER = "less -FRX";
    }};
  }};

  programs.home-manager.enable = true;

  targets.genericLinux.enable = true;
  xdg.enable = true;
  xdg.mime.enable = true;
}}
'''


def render_core_cli_nix(extra_cli_attrs: list[str]) -> str:
    # bat and tmux are managed via programs.bat / programs.tmux below
    excluded = {"bat", "tmux", "git", "fzf", "nano", "less", "curl", "wget"}
    merged = list(BASELINE_CLI_PACKAGES)
    for attr in sorted(set(extra_cli_attrs)):
        if attr not in merged and attr not in excluded:
            merged.append(attr)
    pkg_lines = "\n".join(f"    {p}" for p in merged)
    return f'''{{ pkgs, ... }}:

{{
  # Core CLI baseline (bat and tmux are installed via their programs.* modules below)
  home.packages = with pkgs; [
{pkg_lines}
  ];

  programs.bat.enable = true;

  programs.tmux = {{
    enable = true;
    terminal = "tmux-256color";
    baseIndex = 1;
    keyMode = "vi";
    mouse = true;
    extraConfig = ''
      set -ag terminal-overrides ",xterm-256color:RGB"
      bind | split-window -h
      bind - split-window -v
    '';
  }};
}}
'''


def render_git_nix(host: HostInfo) -> str:
    if host.has_local_delta_cli:
        delta_note = (
            "  # ~/.local/bin/delta exists (e.g. Zed's Delta CLI); wire pkgs.delta by store path\n"
            "  # instead of enabling the standalone delta module so PATH is never shadowed.\n"
        )
        delta_module = ""
        pager = '"${pkgs.delta}/bin/delta"'
        diff_filter = '"${pkgs.delta}/bin/delta --color-only"'
    else:
        delta_note = ""
        delta_module = """
  programs.delta = {
    enable = true;
    enableGitIntegration = true;
    options = {
      navigate = true;
      line-numbers = true;
      side-by-side = true;
    };
  };
"""
        pager = '"delta"'
        diff_filter = '"delta --color-only"'

    return f'''{{ pkgs, ... }}:

{{
  home.packages = with pkgs; [
    gh
  ];

{delta_note}  programs.git = {{
    enable = true;
    settings = {{
      user = {{
        name = "{host.git_name}";
        email = "{host.git_email}";
      }};
      init.defaultBranch = "main";
      pull.rebase = true;
      core.pager = {pager};
      interactive.diffFilter = {diff_filter};
      delta = {{
        navigate = true;
        line-numbers = true;
        side-by-side = true;
      }};
      merge.conflictStyle = "zdiff3";
      alias = {{
        st = "status";
        co = "checkout";
        br = "branch";
        lg = "log --oneline --graph --decorate -20";
      }};
    }};
  }};
{delta_module}}}
'''


def render_fish_nix(repo_dir: Path, has_fish_config: bool) -> str:
    symlink_block = (
        f'  xdg.configFile."fish/config.fish".source =\n'
        f'    config.lib.file.mkOutOfStoreSymlink "{repo_dir}/dotfiles/fish/config.fish";\n\n'
        if has_fish_config
        else f'  # xdg.configFile."fish/config.fish".source =\n'
        f'  #   config.lib.file.mkOutOfStoreSymlink "{repo_dir}/dotfiles/fish/config.fish";\n\n'
    )
    return f'''{{ config, ... }}:

{{
  # Hybrid Fish management:
  # - Host keeps /usr/bin/fish as PAM login shell.
  # - Fisher + Tide remain interactive/mutable in ~/.config/fish.
{symlink_block}  xdg.configFile."fish/conf.d/10-home-manager.fish".text = ''
    for p in \\
      /nix/var/nix/profiles/default/bin \\
      "$HOME/.nix-profile/bin" \\
      "$HOME/.local/state/nix/profiles/home-manager/home-path/bin"
      if test -d "$p"
        fish_add_path -g "$p"
      end
    end

    set -gx NH_FLAKE "{repo_dir}"
    set -gx EDITOR "micro"
    set -gx VISUAL "zed --wait"
    set -gx PAGER "less -FRX"

    if status is-interactive
      if type -q direnv
        direnv hook fish | source
      end
      if type -q zoxide
        zoxide init fish | source
      end
      if type -q fzf
        fzf --fish | source
      end

      abbr -a hm-switch "just -f {repo_dir}/justfile switch"
      abbr -a hm-update "just -f {repo_dir}/justfile update"
    end
  '';
}}
'''


def render_posix_shell_nix(shell_name: str, repo_dir: Path) -> str:
    if "zsh" in shell_name:
        return f'''{{ ... }}:

{{
  programs.zsh = {{
    enable = true;
    enableCompletion = true;
    sessionVariables = {{
      NH_FLAKE = "{repo_dir}";
    }};
    initContent = ''
      command -v zoxide >/dev/null 2>&1 && eval "$(zoxide init zsh)"
    '';
  }};
}}
'''
    return f'''{{ ... }}:

{{
  programs.bash = {{
    enable = true;
    sessionVariables = {{
      NH_FLAKE = "{repo_dir}";
    }};
    initExtra = ''
      command -v zoxide >/dev/null 2>&1 && eval "$(zoxide init bash)"
    '';
  }};
}}
'''


def render_dev_env_nix(repo_dir: Path) -> str:
    return f'''{{ ... }}:

{{
  programs.direnv = {{
    enable = true;
    nix-direnv.enable = true;
    enableBashIntegration = true;
  }};

  programs.nh = {{
    enable = true;
    flake = "{repo_dir}";
    clean = {{
      enable = true;
      dates = "weekly";
      extraArgs = "--keep-since 7d --keep 5";
    }};
  }};
}}
'''


def render_editors_nix(repo_dir: Path, has_zed_settings: bool) -> str:
    if has_zed_settings:
        body = (
            f'  xdg.configFile."zed/settings.json".source =\n'
            f'    config.lib.file.mkOutOfStoreSymlink "{repo_dir}/dotfiles/zed/settings.json";\n'
        )
    else:
        body = (
            f'  # Add mutable out-of-store symlinks for editor configs when ready:\n'
            f'  # xdg.configFile."zed/settings.json".source =\n'
            f'  #   config.lib.file.mkOutOfStoreSymlink "{repo_dir}/dotfiles/zed/settings.json";\n'
        )
    return f'''{{ config, ... }}:

{{
{body}}}
'''


def render_gui_nix(host: HostInfo, gui_packages: list[str], gui_mode: str) -> str:
    if host.gpu_vendor in ("intel", "amd"):
        gpu_block = (
            f"  # {host.gpu_vendor.upper()} Mesa host integration for Nix GUI apps.\n"
            "  # Run `just gpu-setup` once after switching.\n"
            "  targets.genericLinux.gpu.enable = true;\n"
        )
    elif host.gpu_vendor == "nvidia":
        gpu_block = (
            "  # Proprietary NVIDIA detected: keep host drivers or wrap apps with nixGLNvidia\n"
            "  # rather than enabling targets.genericLinux.gpu.enable.\n"
            "  targets.genericLinux.gpu.enable = false;\n"
        )
    else:
        gpu_block = (
            "  # GPU vendor unknown/headless: enable targets.genericLinux.gpu.enable for Mesa if needed.\n"
            "  targets.genericLinux.gpu.enable = false;\n"
        )

    unique_gui = sorted(set(gui_packages))
    if gui_mode == "nix" and unique_gui:
        items = "\n".join(f"    {p}" for p in unique_gui)
        pkg_block = f"  home.packages = with pkgs; [\n{items}\n  ];\n"
    elif unique_gui:
        items = "\n".join(f"  #   {p}" for p in unique_gui)
        pkg_block = (
            "  # Wave 3 GUI apps (uncomment to migrate from host to Nix):\n"
            "  # home.packages = with pkgs; [\n"
            f"{items}\n"
            "  # ];\n"
        )
    else:
        pkg_block = "  # home.packages = with pkgs; [ ];\n"

    return f'''{{ pkgs, ... }}:

{{
{gpu_block}
{pkg_block}}}
'''


def render_nur_nix() -> str:
    return '''{ pkgs, ... }:

{
  # Packages installed from the Nix User Repository (NUR) via pkgs.nur.repos.<owner>.<pkg>
  home.packages = with pkgs; [
  ];
}
'''


def render_flatpak_nix(flatpak_ids: list[str], enable_by_default: bool = False) -> str:
    enable_expr = "true" if enable_by_default else "lib.mkDefault false"
    ids_block = "\n".join(f'      "{app_id}"' for app_id in sorted(set(flatpak_ids)))
    if not ids_block:
        ids_block = '      # "com.discordapp.Discord"'
    return f'''{{ lib, ... }}:

{{
  services.flatpak = {{
    enable = {enable_expr};

    remotes = [
      {{
        name = "flathub";
        location = "https://dl.flathub.org/repo/flathub.flatpakrepo";
      }}
    ];

    packages = [
{ids_block}
    ];

    uninstallUnmanaged = false;
  }};
}}
'''


def render_justfile(host: HostInfo) -> str:
    return f'''set shell := ["bash", "-euo", "pipefail", "-c"]

# Show available recipes
default:
    @just --list

# First-time Home Manager activation (before nh is in PATH)
bootstrap:
    nix run home-manager/master -- switch --flake .#{host.target} -b hm-backup

# Apply Home Manager configuration with colored diff and automatic backups
switch:
    nh home switch -b hm-backup .

# Build without activating (dry test)
test:
    nh home build .

# Update flake inputs and show lockfile diff
update:
    nix flake update && git diff flake.lock

# List recent generations or roll back to previous (or specified) generation
rollback gen="":
    #!/usr/bin/env bash
    set -euo pipefail
    echo "Recent Home Manager generations:"
    home-manager generations | head -n 10
    if [ -n "{{{{gen}}}}" ]; then
        target_path=$(home-manager generations | awk -v id="{{{{gen}}}}" '$5 == id {{print $7; exit}}')
    else
        target_path=$(home-manager generations | sed -n '2p' | awk '{{print $7}}')
    fi
    if [ -z "${{target_path:-}}" ] || [ ! -x "$target_path/activate" ]; then
        echo "No valid target generation found to activate." >&2
        exit 1
    fi
    echo "Activating: $target_path"
    "$target_path/activate"

# Clean old generations and collect garbage
gc:
    nh clean all --keep-since 7d --keep 5

# Audit Arch packages, Flatpaks, and ~/.config dotfiles
audit:
    homelander audit --write-report hosts/{host.hostname}/migration-audit.md

# Check for drift between live pacman/AUR packages and tracked manifest
drift:
    homelander drift --manifest hosts/{host.hostname}/arch-packages.txt

# Update tracked host package manifest from live system
sync-manifest:
    homelander drift --manifest hosts/{host.hostname}/arch-packages.txt --update-manifest

# Snapshot dotfiles before switching
backup:
    homelander backup --apply

# Check which migrated Arch packages are safe to remove (dry-run)
cleanup-arch:
    homelander cleanup-arch --config-dir .

# Run one-time Mesa host setup for Nix GUI apps
gpu-setup:
    #!/usr/bin/env bash
    set -euo pipefail
    hm_gen="${{HOME}}/.local/state/nix/profiles/home-manager"
    setup_bin=$(find -L "$hm_gen" -maxdepth 4 -name 'non-nixos-gpu-setup' 2>/dev/null | head -n 1 || true)
    if [ -z "$setup_bin" ]; then
        setup_bin=$(ls -1 /nix/store/*-non-nixos-gpu/bin/non-nixos-gpu-setup 2>/dev/null | head -n 1 || true)
    fi
    if [ -z "$setup_bin" ]; then
        echo "non-nixos-gpu-setup not found. Run 'just switch' first." >&2
        exit 1
    fi
    sudo "$setup_bin"

# Initialize a per-project direnv + flake dev shell (rust, go, python, node-bun)
new-dev lang target=".":
    #!/usr/bin/env bash
    set -euo pipefail
    src="templates/{{{{lang}}}}"
    if [ ! -d "$src" ]; then
        echo "Unknown template '{{{{lang}}}}'. Available: rust, go, python, node-bun" >&2
        exit 1
    fi
    mkdir -p "{{{{target}}}}"
    if [ -e "{{{{target}}}}/flake.nix" ]; then
        echo "Refusing to overwrite existing {{{{target}}}}/flake.nix" >&2
        exit 1
    fi
    cp "$src/flake.nix" "{{{{target}}}}/flake.nix"
    if [ ! -e "{{{{target}}}}/.envrc" ]; then
        cp "$src/.envrc" "{{{{target}}}}/.envrc"
    fi
    if command -v direnv >/dev/null 2>&1; then
        (cd "{{{{target}}}}" && direnv allow)
    fi
    echo "Initialized {{{{lang}}}} dev shell in {{{{target}}}}"

# Format Nix files using nixpkgs nixfmt
fmt:
    nix fmt
'''


def render_target_gitignore() -> str:
    return """result
result-*
hosts/*/migration-audit.json
*.hm-backup
__pycache__/
.direnv/
"""


def render_target_readme(host: HostInfo) -> str:
    return f"""# Nix + Home Manager Config (`{host.target}`)

Generated by `homelander` for `{host.os_pretty}` (`{host.gpu_vendor}` GPU, `{host.shell}` shell).

## Rollout Steps

1. Install Determinate Nix:
   `homelander install-nix --installer determinate --apply`
2. Snapshot dotfiles and activate Home Manager:
   `just backup && just bootstrap`
3. Run health checks:
   `homelander doctor --config-dir .`
4. Verify migrated binaries and remove superseded Arch packages:
   `just cleanup-arch`
"""


DEV_TEMPLATES: dict[str, tuple[str, str]] = {
    "rust": (
        '''{
  description = "Rust development shell";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [ rustc cargo rustfmt clippy rust-analyzer ];
      };
    };
}
''',
        "use flake\n",
    ),
    "go": (
        '''{
  description = "Go development shell";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [ go gopls golangci-lint delve ];
      };
    };
}
''',
        "use flake\n",
    ),
    "python": (
        '''{
  description = "Python development shell";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [ python313 uv ruff pyright ];
      };
    };
}
''',
        "use flake\n",
    ),
    "node-bun": (
        '''{
  description = "Node.js & Bun development shell";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [ nodejs_22 pnpm bun typescript-language-server ];
      };
    };
}
''',
        "use flake\n",
    ),
}
