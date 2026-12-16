"""High-level operations implementing homelander subcommands."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

from .classifier import (
    KEEP_HOST,
    MANUAL_REVIEW,
    MIGRATE_HM_MODULE,
    MIGRATE_HOME_PACKAGES,
    PackageFinding,
    audit_dotfiles,
    classify_package,
    KNOWN_MAP,
    verify_nix_attr,
)
from .system import (
    HostInfo,
    gather_host_info,
    get_flatpak_apps,
    get_pacman_packages,
    is_nix_binary,
    pacman_required_by,
    scan_for_secrets,
)
from .templates import (
    DEV_TEMPLATES,
    render_core_cli_nix,
    render_dev_env_nix,
    render_editors_nix,
    render_fish_nix,
    render_flake_nix,
    render_flatpak_nix,
    render_git_nix,
    render_gui_nix,
    render_host_home_nix,
    render_justfile,
    render_nur_nix,
    render_posix_shell_nix,
    render_target_gitignore,
    render_target_readme,
)

REPO_PKG_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = REPO_PKG_ROOT / "scripts"


def format_audit_markdown(
    host: HostInfo,
    findings: list[PackageFinding],
    flatpaks: list[tuple[str, str, str]],
    dotfiles: list[dict[str, object]],
) -> str:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.bucket] = counts.get(f.bucket, 0) + 1

    lines = [
        "# Arch/Manjaro -> Nix Migration Audit",
        "",
        f"Generated: `{now}` on host `{host.hostname}` (`{host.os_pretty}`, GPU: `{host.gpu_vendor}`, Shell: `{host.shell}`)",
        "",
        "## Summary",
        "",
        f"- **Native explicit (`pacman -Qqen`)**: {sum(1 for f in findings if f.source == 'native')}",
        f"- **AUR/Foreign (`pacman -Qqem`)**: {sum(1 for f in findings if f.source == 'aur')}",
        f"- **Flatpaks (`flatpak list --app`)**: {len(flatpaks)}",
        f"- **Keep on host (`keep-host`)**: {counts.get(KEEP_HOST, 0)}",
        f"- **Migrate via HM module (`migrate-hm-module`)**: {counts.get(MIGRATE_HM_MODULE, 0)}",
        f"- **Migrate via `home.packages` (`migrate-home-packages`)**: {counts.get(MIGRATE_HOME_PACKAGES, 0)}",
        f"- **Manual review (`manual-review`)**: {counts.get(MANUAL_REVIEW, 0)}",
        "",
    ]

    for bucket, title in [
        (MIGRATE_HM_MODULE, "Migrate to Home Manager Modules"),
        (MIGRATE_HOME_PACKAGES, "Migrate to `home.packages`"),
        (MANUAL_REVIEW, "Manual Review"),
    ]:
        subset = [f for f in findings if f.bucket == bucket]
        lines.extend([f"## {title} ({len(subset)})", ""])
        if not subset:
            lines.append("_None._\n")
            continue
        lines.extend(
            [
                "| Arch Package | Source | Type | Nix Attr / Target | Nix Check | Note |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for f in subset:
            lines.append(
                f"| `{f.name}` | {f.source} | {f.kind} | `{f.nix_attr}` | {f.nix_verified} | {f.note} |"
            )
        lines.append("")

    lines.extend(["## Flatpaks (`nix-flatpak`)", ""])
    if flatpaks:
        lines.extend(
            [
                "| Application ID | Name | Current Scope | Target |",
                "| :--- | :--- | :--- | :--- |",
            ]
        )
        for app_id, name, scope in flatpaks:
            lines.append(f"| `{app_id}` | {name} | {scope} | `services.flatpak.packages` (user) |")
    else:
        lines.append("_No Flatpak apps found._")
    lines.append("")

    lines.extend(["## `~/.config` Hygiene & Secrets Audit", ""])
    lines.extend(["| Entry | Status | Recommendation |", "| :--- | :--- | :--- |"])
    for d in dotfiles:
        if d["status"] in ("exclude-secrets", "managed-or-candidate"):
            lines.append(f"| `~/.config/{d['name']}` | `{d['status']}` | {d['note']} |")
    lines.append("")

    kept = [f.name for f in findings if f.bucket == KEEP_HOST]
    lines.extend([f"## Kept on Host ({len(kept)})", "", ", ".join(f"`{p}`" for p in kept) or "_None._", ""])
    return "\n".join(lines)


def run_audit(
    write_report: str | None = None,
    json_path: str | None = None,
    verify_nixpkgs: bool = False,
) -> int:
    host = gather_host_info()
    native, aur = get_pacman_packages()
    flatpaks = get_flatpak_apps()
    findings = [classify_package(p, "native") for p in native] + [classify_package(p, "aur") for p in aur]

    if verify_nixpkgs:
        for f in findings:
            if f.bucket in (MIGRATE_HOME_PACKAGES, MANUAL_REVIEW):
                f.nix_verified = verify_nix_attr(f.nix_attr)

    dotfiles = audit_dotfiles(host.home)
    report_md = format_audit_markdown(host, findings, flatpaks, dotfiles)

    print(
        f"Audit complete ({host.target}): {len(native)} native, {len(aur)} AUR, {len(flatpaks)} flatpaks | "
        f"migrate={sum(1 for f in findings if f.bucket in (MIGRATE_HM_MODULE, MIGRATE_HOME_PACKAGES))}, "
        f"review={sum(1 for f in findings if f.bucket == MANUAL_REVIEW)}, "
        f"keep-host={sum(1 for f in findings if f.bucket == KEEP_HOST)}"
    )

    if write_report:
        out = Path(write_report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report_md, encoding="utf-8")
        print(f"Wrote Markdown report: {out}")

    if json_path:
        out_json = Path(json_path)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "host": {
                "username": host.username,
                "hostname": host.hostname,
                "os_id": host.os_id,
                "gpu_vendor": host.gpu_vendor,
                "shell": host.shell,
                "has_local_delta_cli": host.has_local_delta_cli,
            },
            "packages": [asdict(f) for f in findings],
            "flatpaks": [{"id": a, "name": n, "scope": s} for a, n, s in flatpaks],
            "dotfiles": dotfiles,
        }
        out_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote JSON report: {out_json}")

    if not write_report and not json_path:
        print("\n" + report_md)
    return 0


def format_manifest_text(native: list[str], aur: list[str], host: HostInfo) -> str:
    lines = [
        f"# Intentional host packages for {host.hostname}",
        f"# Updated: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "# Sync with: just sync-manifest",
        "",
        "# === Native (pacman -Qqen) ===",
        *native,
        "",
        "# === AUR / Foreign (pacman -Qqem) ===",
        *aur,
        "",
    ]
    return "\n".join(lines)


def _safe_copy_dotfile(src: Path, dest: Path, label: str) -> bool:
    if not src.exists():
        return False
    hits = scan_for_secrets(src)
    if hits:
        print(f"[SKIP SECRET] Not copying {src} ({label}): matched {', '.join(hits)}")
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return True


def run_init(
    target_dir: str,
    gui_mode: str = "hybrid",
    enable_flatpak: bool = False,
    no_git: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> int:
    host = gather_host_info()
    target = Path(target_dir).expanduser().resolve()
    if target.exists() and any(target.iterdir()) and not force and not dry_run:
        print(f"Refusing to initialize non-empty directory {target} without --force.")
        return 1

    native, aur = get_pacman_packages()
    flatpaks = get_flatpak_apps()
    findings = [classify_package(p, "native") for p in native] + [classify_package(p, "aur") for p in aur]
    dotfiles = audit_dotfiles(host.home)

    cli_attrs = [
        f.nix_attr
        for f in findings
        if f.bucket == MIGRATE_HOME_PACKAGES and f.kind == "cli" and f.nix_attr != "-"
    ]
    gui_attrs = [
        f.nix_attr
        for f in findings
        if f.bucket == MIGRATE_HOME_PACKAGES and f.kind == "gui" and f.nix_attr != "-"
    ]
    flatpak_ids = [app_id for app_id, _name, _scope in flatpaks]

    is_fish = "fish" in Path(host.shell).name
    shell_module_name = "fish.nix" if is_fish else "shell.nix"

    fish_src = host.home / ".config" / "fish" / "config.fish"
    zed_src = host.home / ".config" / "zed" / "settings.json"
    has_fish_cfg = fish_src.exists() and not scan_for_secrets(fish_src)
    has_zed_cfg = zed_src.exists() and not scan_for_secrets(zed_src)

    shell_content = (
        render_fish_nix(target, has_fish_cfg)
        if is_fish
        else render_posix_shell_nix(Path(host.shell).name, target)
    )

    files: dict[Path, str] = {
        target / "flake.nix": render_flake_nix(host),
        target / "hosts" / host.hostname / "home.nix": render_host_home_nix(host, shell_module_name),
        target / "hosts" / host.hostname / "arch-packages.txt": format_manifest_text(native, aur, host),
        target / "hosts" / host.hostname / "migration-audit.md": format_audit_markdown(
            host, findings, flatpaks, dotfiles
        ),
        target / "modules" / "home" / "core-cli.nix": render_core_cli_nix(cli_attrs),
        target / "modules" / "home" / "git.nix": render_git_nix(host),
        target / "modules" / "home" / shell_module_name: shell_content,
        target / "modules" / "home" / "dev-env.nix": render_dev_env_nix(target),
        target / "modules" / "home" / "editors.nix": render_editors_nix(target, has_zed_cfg),
        target / "modules" / "home" / "gui.nix": render_gui_nix(host, gui_attrs, gui_mode),
        target / "modules" / "home" / "flatpak.nix": render_flatpak_nix(flatpak_ids, enable_flatpak),
        target / "modules" / "home" / "nur.nix": render_nur_nix(),
        target / "justfile": render_justfile(host),
        target / ".gitignore": render_target_gitignore(),
        target / "README.md": render_target_readme(host),
    }

    for lang, (flake_txt, envrc_txt) in DEV_TEMPLATES.items():
        files[target / "templates" / lang / "flake.nix"] = flake_txt
        files[target / "templates" / lang / ".envrc"] = envrc_txt

    if dry_run:
        print(f"[dry-run] Would scaffold Nix config repo at {target} ({len(files)} files):")
        for path in sorted(files):
            print(f"  - {path.relative_to(target)}")
        return 0

    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    if fish_src.exists():
        _safe_copy_dotfile(fish_src, target / "dotfiles" / "fish" / "config.fish", "fish config")
    if zed_src.exists():
        _safe_copy_dotfile(zed_src, target / "dotfiles" / "zed" / "settings.json", "zed settings")

    if not no_git and shutil.which("git") and not (target / ".git").exists():
        subprocess.run(["git", "-C", str(target), "init", "-b", "main"], check=False)

    print(f"Initialized Nix + Home Manager config at {target} for {host.target}")
    return 0


def run_install_nix(
    installer: str = "determinate",
    user: str | None = None,
    init_mode: str = "systemd",
    no_confirm: bool = False,
    apply: bool = False,
) -> int:
    script = SCRIPTS_DIR / "install-nix.sh"
    target_user = user or gather_host_info().username
    cmd = [
        str(script),
        "--installer",
        installer,
        "--user",
        target_user,
        "--init",
        init_mode,
    ]
    if no_confirm:
        cmd.append("--no-confirm")
    cmd.append("--apply" if apply else "--dry-run")
    return subprocess.run(cmd, check=False).returncode


def _backup_targets(home: Path) -> list[Path]:
    return [
        home / ".gitconfig",
        home / ".config" / "git" / "config",
        home / ".config" / "fish" / "config.fish",
        home / ".config" / "fish" / "conf.d" / "10-home-manager.fish",
        home / ".config" / "zed" / "settings.json",
        home / ".config" / "micro" / "bindings.json",
        home / ".config" / "tmux" / "tmux.conf",
    ]


def run_backup(dest: str | None = None, apply: bool = False) -> int:
    home = Path.home()
    timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest_dir = Path(dest) if dest else home / ".local" / "share" / "homelander-backups" / timestamp
    existing = [p for p in _backup_targets(home) if p.exists() or p.is_symlink()]

    if not apply:
        print(f"[dry-run] Would back up {len(existing)} config(s) to {dest_dir}:")
        for p in existing:
            kind = "symlink" if p.is_symlink() else "file"
            print(f"  - {p} ({kind})")
        return 0

    dest_dir.mkdir(parents=True, exist_ok=True)
    for src in existing:
        rel = src.relative_to(home)
        out = dest_dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out, follow_symlinks=False)
        print(f"Backed up {src} -> {out}")
    return 0


def run_restore(backup_dir: str, apply: bool = False) -> int:
    home = Path.home()
    src_root = Path(backup_dir).expanduser().resolve()
    if not src_root.is_dir():
        print(f"Backup directory does not exist: {src_root}")
        return 1

    files = [p for p in src_root.rglob("*") if p.is_file() or p.is_symlink()]
    if not files:
        print(f"No backed-up files found in {src_root}")
        return 0

    if not apply:
        print(f"[dry-run] Would restore {len(files)} file(s) from {src_root} to {home}:")
        for f in files:
            print(f"  - {f.relative_to(src_root)} -> {home / f.relative_to(src_root)}")
        return 0

    for src in files:
        rel = src.relative_to(src_root)
        dest = home / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        shutil.copy2(src, dest, follow_symlinks=False)
        print(f"Restored {src} -> {dest}")
    return 0


def run_switch(config_dir: str, target: str | None = None, dry_run: bool = False) -> int:
    host = gather_host_info()
    cfg = Path(config_dir).expanduser().resolve()
    flake_target = target or host.target

    if shutil.which("nh"):
        cmd = ["nh", "home", "switch", "-b", "hm-backup"]
        if dry_run:
            cmd = ["nh", "home", "build"]
        cmd.extend(["-c", flake_target, str(cfg)])
        if dry_run:
            print("[dry-run] Running:", " ".join(cmd))
        return subprocess.run(cmd, check=False).returncode

    script = SCRIPTS_DIR / "bootstrap-hm.sh"
    cmd = [str(script), "--flake-dir", str(cfg), "--target", flake_target]
    cmd.append("--dry-run" if dry_run else "--apply")
    return subprocess.run(cmd, check=False).returncode


def _parse_manifest(path: Path) -> set[str]:
    if not path.exists():
        return set()
    pkgs: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        clean = line.split("#", 1)[0].strip()
        if clean:
            pkgs.add(clean)
    return pkgs


def run_drift(manifest: str, update_manifest: bool = False, strict: bool = False) -> int:
    host = gather_host_info()
    manifest_path = Path(manifest)
    native, aur = get_pacman_packages()
    live = set(native) | set(aur)

    if update_manifest:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(format_manifest_text(native, aur, host), encoding="utf-8")
        print(f"Updated manifest {manifest_path} ({len(native)} native, {len(aur)} AUR)")
        return 0

    if not manifest_path.exists():
        print(f"Manifest not found: {manifest_path}. Run with --update-manifest first.")
        return 2

    tracked = _parse_manifest(manifest_path)
    added = sorted(live - tracked)
    removed = sorted(tracked - live)

    if not added and not removed:
        print(f"No drift: live system matches {manifest_path} ({len(live)} packages).")
        return 0

    print(f"Drift detected against {manifest_path}:")
    for p in added:
        kind = "AUR" if p in aur else "native"
        print(f"  + {p} ({kind}, installed on host but missing from manifest)")
    for p in removed:
        print(f"  - {p} (in manifest, no longer installed on host)")
    return 1 if strict else 0


def infer_declared_arch_candidates(config_dir: Path) -> set[str]:
    modules_dir = config_dir / "modules" / "home"
    if not modules_dir.exists():
        return set()
    text = "\n".join(p.read_text(encoding="utf-8") for p in modules_dir.glob("*.nix"))
    candidates: set[str] = set()
    for arch_pkg, (bucket, nix_attr, _kind, _bins, _note) in KNOWN_MAP.items():
        if bucket == KEEP_HOST or nix_attr == "-":
            continue
        if nix_attr.startswith("programs."):
            if re.search(rf"\b{re.escape(nix_attr)}\b", text):
                candidates.add(arch_pkg)
        elif re.search(rf"(?m)^\s*{re.escape(nix_attr)}\b", text):
            candidates.add(arch_pkg)
    return candidates


def run_cleanup_arch(
    config_dir: str,
    packages: list[str] | None = None,
    apply: bool = False,
) -> int:
    native, aur = get_pacman_packages()
    installed = set(native) | set(aur)
    cfg = Path(config_dir).expanduser().resolve()

    candidates = packages if packages else sorted(infer_declared_arch_candidates(cfg) & installed)
    if not candidates:
        print("No installed Arch packages match declared Nix modules.")
        return 0

    ready: list[str] = []
    print(f"Checking {len(candidates)} installed Arch candidate(s) for safe removal:")
    for pkg in candidates:
        if pkg not in installed:
            print(f"  [SKIP] {pkg}: not installed as explicit Arch package")
            continue
        info = KNOWN_MAP.get(pkg)
        bins = info[3] if info else (pkg,)
        if not bins:
            print(f"  [SKIP] {pkg}: no binary check configured (manual review)")
            continue
        failures = []
        for b in bins:
            ok, detail = is_nix_binary(b)
            if not ok:
                failures.append(f"{b} ({detail})")
        if failures:
            print(f"  [SKIP] {pkg}: Nix binary not active -> {', '.join(failures)}")
            continue
        deps = pacman_required_by(pkg)
        if deps:
            print(f"  [SKIP] {pkg}: required by Arch packages -> {' '.join(deps)}")
            continue
        ready.append(pkg)
        print(f"  [READY] {pkg}: Nix replacement active and no Arch reverse dependencies")

    if not ready:
        print("\nNothing ready to remove yet.")
        return 0

    cmd = ["sudo", "pacman", "-Rns", "--noconfirm", *ready]
    print("\nSuggested removal command:")
    print("  " + " ".join(cmd))
    if apply:
        return subprocess.run(cmd, check=False).returncode
    print("\n[dry-run] Re-run with --apply after reviewing.")
    return 0


def run_migrate_flatpaks(
    config_dir: str,
    enable_module: bool = False,
    remove_system: bool = False,
    apply: bool = False,
) -> int:
    apps = get_flatpak_apps()
    if not apps:
        print("No Flatpak apps installed (or flatpak not available).")
        return 0

    user_ids = {app_id for app_id, _name, scope in apps if scope == "user"}
    system_ids = sorted({app_id for app_id, _name, scope in apps if scope == "system"})

    if enable_module:
        flatpak_nix = Path(config_dir).expanduser().resolve() / "modules" / "home" / "flatpak.nix"
        if flatpak_nix.exists():
            content = flatpak_nix.read_text(encoding="utf-8")
            updated = content.replace("enable = lib.mkDefault false;", "enable = true;")
            if apply:
                flatpak_nix.write_text(updated, encoding="utf-8")
                print(f"Enabled services.flatpak in {flatpak_nix}")
            else:
                print(f"[dry-run] Would set `enable = true;` in {flatpak_nix}")

    ready_remove = [app_id for app_id in system_ids if app_id in user_ids]
    pending = [app_id for app_id in system_ids if app_id not in user_ids]

    for app_id in pending:
        print(f"  [WAIT] {app_id}: still system-only; enable flatpak.nix and switch before removing --system copy")
    for app_id in ready_remove:
        print(f"  [READY] {app_id}: installed in user scope; safe to remove --system copy")

    if remove_system and ready_remove:
        cmd = ["flatpak", "uninstall", "--system", "-y", *ready_remove]
        if apply:
            return subprocess.run(cmd, check=False).returncode
        print("[dry-run] Would run:", " ".join(cmd))
    return 0


def run_doctor(config_dir: str) -> int:
    host = gather_host_info()
    cfg = Path(config_dir).expanduser().resolve()
    failures = 0

    def report(level: str, check: str, detail: str) -> None:
        nonlocal failures
        if level == "FAIL":
            failures += 1
        print(f"[{level}] {check}: {detail}")

    report("PASS" if host.has_nix else "WARN", "nix", "found" if host.has_nix else "not installed yet")
    report("PASS" if host.has_nh else "WARN", "nh", "found" if host.has_nh else "not installed yet")
    report(
        "PASS" if shutil.which("just") else "WARN",
        "just",
        shutil.which("just") or "not installed yet",
    )

    if host.gpu_vendor in ("intel", "amd"):
        gl_ok = Path("/run/opengl-driver").exists()
        report(
            "PASS" if gl_ok else "WARN",
            "gpu-driver",
            "/run/opengl-driver present" if gl_ok else "/run/opengl-driver missing (run `just gpu-setup`)",
        )

    legacy_git = host.home / ".gitconfig"
    xdg_git = host.home / ".config" / "git" / "config"
    if legacy_git.exists() and xdg_git.exists():
        report("WARN", "git-config", "both ~/.gitconfig and ~/.config/git/config exist")
    else:
        report("PASS", "git-config", "no duplicate ~/.gitconfig")

    if host.has_local_delta_cli:
        git_nix = cfg / "modules" / "home" / "git.nix"
        if git_nix.exists() and re.search(
            r"(?m)^\s*programs\.delta\b", git_nix.read_text(encoding="utf-8")
        ):
            report("FAIL", "delta-collision", "programs.delta enabled while ~/.local/bin/delta exists")
        else:
            report("PASS", "delta-collision", "~/.local/bin/delta protected from PATH shadowing")

    manifest = cfg / "hosts" / host.hostname / "arch-packages.txt"
    if manifest.exists():
        drift_rc = run_drift(str(manifest), update_manifest=False, strict=True)
        report("PASS" if drift_rc == 0 else "WARN", "arch-drift", "clean" if drift_rc == 0 else "drift detected")
    else:
        report("WARN", "arch-drift", f"manifest missing at {manifest}")

    return 1 if failures else 0


def run_uninstall(apply: bool = False) -> int:
    script = SCRIPTS_DIR / "uninstall-nix.sh"
    cmd = [str(script), "--apply" if apply else "--dry-run"]
    return subprocess.run(cmd, check=False).returncode
