"""Safe, parse-verified editor helpers for modular Home Manager .nix files."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class PackageEntry:
    """A package entry inside a Nix `with pkgs; [ ... ];` list."""

    name: str
    enabled: bool


def validate_nix_syntax(nix_file: Path) -> tuple[bool, str]:
    """Run `nix-instantiate --parse` if available to verify valid Nix syntax."""
    nix_inst = shutil.which("nix-instantiate") or (
        "/nix/var/nix/profiles/default/bin/nix-instantiate"
        if Path("/nix/var/nix/profiles/default/bin/nix-instantiate").exists()
        else None
    )
    if not nix_inst:
        return True, "nix-instantiate not found (skipped parse check)"
    res = subprocess.run(
        [nix_inst, "--parse", str(nix_file)],
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode == 0:
        return True, "ok"
    return False, (res.stderr or res.stdout).strip()


def _write_with_syntax_guard(nix_file: Path, new_content: str) -> tuple[bool, str]:
    old_content = nix_file.read_text(encoding="utf-8") if nix_file.exists() else ""
    nix_file.write_text(new_content, encoding="utf-8")
    ok, msg = validate_nix_syntax(nix_file)
    if not ok:
        nix_file.write_text(old_content, encoding="utf-8")
        return False, f"Reverted edit due to Nix syntax error: {msg}"
    return True, msg


def read_packages_block(nix_file: Path) -> list[PackageEntry]:
    """Extract active and commented package names from a `home.packages` block."""
    if not nix_file.exists():
        return []
    text = nix_file.read_text(encoding="utf-8")
    entries: list[PackageEntry] = []
    seen: set[str] = set()
    in_block = False

    for line in text.splitlines():
        stripped = line.strip()
        if not in_block:
            if re.match(r"^(#\s*)?home\.packages\s*=\s*with\s+pkgs;\s*\[", stripped):
                in_block = True
            continue
        if re.match(r"^(#\s*)?\];", stripped):
            break
        if not stripped:
            continue
        m_active = re.match(r"^([A-Za-z0-9_+.-]+)\s*(?:#.*)?$", stripped)
        m_comment = re.match(r"^#\s*([A-Za-z0-9_+.-]+)\s*(?:#.*)?$", stripped)
        if m_active:
            name = m_active.group(1)
            if name not in seen:
                entries.append(PackageEntry(name=name, enabled=True))
                seen.add(name)
        elif m_comment:
            name = m_comment.group(1)
            # Ignore English header comments like "# --- CLI ---" or "# Wave 3"
            if name not in seen and name.lower() not in {"wave", "core", "optional", "home"}:
                entries.append(PackageEntry(name=name, enabled=False))
                seen.add(name)
    return entries


def set_package_enabled(nix_file: Path, pkg: str, enabled: bool) -> tuple[bool, str]:
    """Enable, disable (comment), or append a package in `home.packages = with pkgs; [ ... ]`."""
    if not nix_file.exists():
        return False, f"File not found: {nix_file}"

    lines = nix_file.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    in_block = False
    block_commented = False
    found = False
    closing_idx = -1

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not in_block and re.match(r"^(#\s*)?home\.packages\s*=\s*with\s+pkgs;\s*\[", stripped):
            in_block = True
            block_commented = stripped.startswith("#")
            if enabled and block_commented:
                line = re.sub(r"^(\s*)#\s*", r"\1", line, count=1)
            out.append(line)
            continue

        if in_block:
            if re.match(r"^(#\s*)?\];", stripped):
                if enabled and block_commented:
                    line = re.sub(r"^(\s*)#\s*", r"\1", line, count=1)
                closing_idx = len(out)
                out.append(line)
                in_block = False
                continue

            m = re.match(rf"^(\s*)(#\s*)?({re.escape(pkg)})(\s*(?:#.*)?)$", line)
            if m:
                found = True
                indent, _comment, name, trailing = m.groups()
                if enabled:
                    out.append(f"{indent}{name}{trailing}")
                else:
                    out.append(f"{indent}# {name}{trailing}")
                continue
        out.append(line)

    if not found:
        if not enabled:
            return True, f"{pkg} already absent"
        if closing_idx >= 0:
            out.insert(closing_idx, f"    {pkg}")
        else:
            return False, f"Could not find `home.packages = with pkgs; [ ... ];` block in {nix_file.name}"

    return _write_with_syntax_guard(nix_file, "\n".join(out) + "\n")


def get_flatpak_state(flatpak_nix: Path) -> tuple[bool, list[str]]:
    """Return (enabled, [app_ids]) from modules/home/flatpak.nix."""
    if not flatpak_nix.exists():
        return False, []
    text = flatpak_nix.read_text(encoding="utf-8")
    enabled = bool(re.search(r"(?m)^\s*enable\s*=\s*true\s*;", text))
    ids = re.findall(r'"([A-Za-z0-9_.-]+\.[A-Za-z0-9_.-]+\.[A-Za-z0-9_.-]+)"', text)
    return enabled, ids


def set_flatpak_enabled(flatpak_nix: Path, enabled: bool) -> tuple[bool, str]:
    """Toggle `services.flatpak.enable` in modules/home/flatpak.nix."""
    if not flatpak_nix.exists():
        return False, f"File not found: {flatpak_nix}"
    text = flatpak_nix.read_text(encoding="utf-8")
    target_val = "true" if enabled else "false"
    updated, count = re.subn(
        r"(?m)^(\s*enable\s*=\s*)(?:lib\.mkDefault\s+)?(?:true|false)(\s*;)",
        rf"\g<1>{target_val}\g<2>",
        text,
        count=1,
    )
    if count == 0:
        return False, f"Could not locate `enable = ...;` in {flatpak_nix.name}"
    return _write_with_syntax_guard(flatpak_nix, updated)


def ensure_nur_configured(config_dir: Path, hostname: str) -> tuple[bool, str]:
    """Ensure modules/home/nur.nix, home.nix import, and flake.nix NUR overlay exist."""
    nur_nix = config_dir / "modules" / "home" / "nur.nix"
    if not nur_nix.exists():
        nur_nix.parent.mkdir(parents=True, exist_ok=True)
        ok, msg = _write_with_syntax_guard(
            nur_nix,
            "{ pkgs, ... }:\n\n{\n  home.packages = with pkgs; [\n  ];\n}\n",
        )
        if not ok:
            return False, msg

    home_nix = config_dir / "hosts" / hostname / "home.nix"
    if home_nix.exists():
        home_txt = home_nix.read_text(encoding="utf-8")
        if "modules/home/nur.nix" not in home_txt:
            updated_home, count = re.subn(
                r"(?m)^(\s*\.\./\.\./modules/home/flatpak\.nix\s*)$",
                r"\1\n    ../../modules/home/nur.nix",
                home_txt,
                count=1,
            )
            if count == 0:
                updated_home, count = re.subn(
                    r"(?m)^(\s*imports\s*=\s*\[\s*)$",
                    r"\1\n    ../../modules/home/nur.nix",
                    home_txt,
                    count=1,
                )
            if count > 0:
                ok, msg = _write_with_syntax_guard(home_nix, updated_home)
                if not ok:
                    return False, msg

    flake_nix = config_dir / "flake.nix"
    if flake_nix.exists():
        flake_txt = flake_nix.read_text(encoding="utf-8")
        if "nix-community/NUR" not in flake_txt:
            patched = flake_txt
            patched, c1 = re.subn(
                r"(?m)^(\s*inputs\s*=\s*\{\s*)$",
                r'\1\n    nur = {\n      url = "github:nix-community/NUR";\n      inputs.nixpkgs.follows = "nixpkgs";\n    };',
                patched,
                count=1,
            )
            if c1 == 0:
                patched, _ = re.subn(
                    r"(?m)^(\s*nix-flatpak\.url\s*=.*;\s*)$",
                    r'\1\n    nur = {\n      url = "github:nix-community/NUR";\n      inputs.nixpkgs.follows = "nixpkgs";\n    };',
                    patched,
                    count=1,
                )
            patched = re.sub(
                r"(?m)^(\s*nix-flatpak,\s*)$",
                r"\1\n      nur,",
                patched,
                count=1,
            )
            if "overlays =" in patched:
                patched = re.sub(
                    r"(overlays\s*=\s*\[)",
                    r"\1 nur.overlays.default",
                    patched,
                    count=1,
                )
            else:
                patched = re.sub(
                    r"(?m)^(\s*config\.allowUnfree\s*=\s*true;\s*)$",
                    r"\1\n        overlays = [ nur.overlays.default ];",
                    patched,
                    count=1,
                )
            ok, msg = _write_with_syntax_guard(flake_nix, patched)
            if not ok:
                return False, msg

    return True, "ok"


def install_package_to_module(
    config_dir: Path,
    attr: str,
    module_name: str,
    hostname: str,
) -> tuple[bool, str]:
    """Install a nixpkgs or NUR attribute into core-cli.nix, gui.nix, or nur.nix."""
    if module_name == "nur.nix" or attr.startswith("nur."):
        module_name = "nur.nix"
        ok, msg = ensure_nur_configured(config_dir, hostname)
        if not ok:
            return False, msg
    mod_path = config_dir / "modules" / "home" / module_name
    return set_package_enabled(mod_path, attr, True)


def remove_package_from_modules(config_dir: Path, attr: str) -> tuple[bool, str]:
    """Disable/comment an attribute across core-cli.nix, gui.nix, and nur.nix."""
    for mod_name in ("core-cli.nix", "gui.nix", "nur.nix"):
        mod_path = config_dir / "modules" / "home" / mod_name
        if not mod_path.exists():
            continue
        entries = {e.name: e.enabled for e in read_packages_block(mod_path)}
        if entries.get(attr):
            return set_package_enabled(mod_path, attr, False)
    return False, f"{attr} is not active in core-cli.nix, gui.nix, or nur.nix"


def list_installed_attrs(config_dir: Path) -> set[str]:
    """Return set of all enabled package attributes across core-cli.nix, gui.nix, and nur.nix."""
    installed: set[str] = set()
    for mod_name in ("core-cli.nix", "gui.nix", "nur.nix"):
        mod_path = config_dir / "modules" / "home" / mod_name
        for entry in read_packages_block(mod_path):
            if entry.enabled:
                installed.add(entry.name)
    return installed
