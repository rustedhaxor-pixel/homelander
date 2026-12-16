"""Command-line interface for homelander."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable

from . import __version__
from .operations import (
    run_audit,
    run_backup,
    run_cleanup_arch,
    run_doctor,
    run_drift,
    run_init,
    run_install_nix,
    run_migrate_flatpaks,
    run_restore,
    run_switch,
    run_uninstall,
)
from .system import gather_host_info


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="homelander",
        description="Migrate an Arch/Manjaro Linux machine to Arch + Nix + Home Manager safely.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Audit pacman, AUR, Flatpak, and ~/.config dotfiles")
    p_audit.add_argument("--write-report", help="Write Markdown audit report to path")
    p_audit.add_argument("--json", help="Write JSON audit report to path")
    p_audit.add_argument("--verify-nixpkgs", action="store_true", help="Check nixpkgs attrs with nix eval")

    p_init = sub.add_parser("init", help="Scaffold a modular Nix + Home Manager repo from current host")
    p_init.add_argument("--target", default=str(Path.home() / "nix-config"), help="Destination repo path")
    p_init.add_argument(
        "--gui-mode",
        choices=["hybrid", "nix", "cli-only"],
        default="hybrid",
        help="How GUI apps should be emitted in modules/home/gui.nix",
    )
    p_init.add_argument("--enable-flatpak", action="store_true", help="Enable nix-flatpak immediately")
    p_init.add_argument("--no-git", action="store_true", help="Skip git init")
    p_init.add_argument("--dry-run", action="store_true", help="Show planned files without writing")
    p_init.add_argument("--force", action="store_true", help="Allow writing into non-empty target directory")

    p_inst = sub.add_parser("install-nix", help="Install system-wide Nix (determinate | pacman | upstream)")
    p_inst.add_argument(
        "--installer",
        choices=["determinate", "pacman", "upstream"],
        default="determinate",
        help="Nix installer backend",
    )
    p_inst.add_argument("--user", help="Trusted user to add to nix.conf / nix.custom.conf")
    p_inst.add_argument("--init", choices=["systemd", "none"], default="systemd", help="Init system mode")
    p_inst.add_argument("--no-confirm", action="store_true", help="Non-interactive installer flag")
    p_inst.add_argument("--apply", action="store_true", help="Execute installation (default is dry-run)")

    p_bak = sub.add_parser("backup", help="Snapshot user dotfiles before Home Manager switch")
    p_bak.add_argument("--dest", help="Destination backup directory")
    p_bak.add_argument("--apply", action="store_true", help="Copy files (default is dry-run)")

    p_res = sub.add_parser("restore", help="Restore user dotfiles from a backup directory")
    p_res.add_argument("backup_dir", help="Backup directory created by homelander backup")
    p_res.add_argument("--apply", action="store_true", help="Restore files (default is dry-run)")

    p_sw = sub.add_parser("switch", help="Activate Home Manager config (uses nh or bootstrap)")
    p_sw.add_argument("--config-dir", default=str(Path.home() / "nix-config"), help="Flake repo directory")
    p_sw.add_argument("--target", help="Flake homeConfigurations attribute (default: <user>@<host>)")
    p_sw.add_argument("--dry-run", action="store_true", help="Build/dry-run without switching")

    p_drift = sub.add_parser("drift", help="Compare live pacman/AUR packages against tracked manifest")
    default_manifest = str(Path.home() / "nix-config" / "hosts" / gather_host_info().hostname / "arch-packages.txt")
    p_drift.add_argument("--manifest", default=default_manifest, help="Manifest path")
    p_drift.add_argument("--update-manifest", action="store_true", help="Write live packages to manifest")
    p_drift.add_argument("--strict", action="store_true", help="Exit 1 when drift is detected")

    p_clean = sub.add_parser("cleanup-arch", help="Safely remove Arch packages superseded by Nix")
    p_clean.add_argument("--config-dir", default=str(Path.home() / "nix-config"), help="Flake repo directory")
    p_clean.add_argument("--packages", nargs="*", help="Explicit Arch packages to check")
    p_clean.add_argument("--apply", action="store_true", help="Execute sudo pacman -Rns for READY packages")

    p_fp = sub.add_parser("migrate-flatpaks", help="Migrate system Flatpaks to nix-flatpak user scope")
    p_fp.add_argument("--config-dir", default=str(Path.home() / "nix-config"), help="Flake repo directory")
    p_fp.add_argument("--enable-module", action="store_true", help="Enable services.flatpak in flatpak.nix")
    p_fp.add_argument("--remove-system", action="store_true", help="Uninstall --system duplicates ready in user scope")
    p_fp.add_argument("--apply", action="store_true", help="Apply changes (default is dry-run)")

    p_doc = sub.add_parser("doctor", help="Check Nix, Home Manager, GPU, PATH, and drift health")
    p_doc.add_argument("--config-dir", default=str(Path.home() / "nix-config"), help="Flake repo directory")

    p_un = sub.add_parser("uninstall", help="Safely uninstall Home Manager and Nix from system")
    p_un.add_argument("--apply", action="store_true", help="Execute uninstall (default is dry-run)")

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "audit":
        return run_audit(args.write_report, args.json, args.verify_nixpkgs)
    if args.command == "init":
        return run_init(args.target, args.gui_mode, args.enable_flatpak, args.no_git, args.dry_run, args.force)
    if args.command == "install-nix":
        return run_install_nix(args.installer, args.user, args.init, args.no_confirm, args.apply)
    if args.command == "backup":
        return run_backup(args.dest, args.apply)
    if args.command == "restore":
        return run_restore(args.backup_dir, args.apply)
    if args.command == "switch":
        return run_switch(args.config_dir, args.target, args.dry_run)
    if args.command == "drift":
        return run_drift(args.manifest, args.update_manifest, args.strict)
    if args.command == "cleanup-arch":
        return run_cleanup_arch(args.config_dir, args.packages, args.apply)
    if args.command == "migrate-flatpaks":
        return run_migrate_flatpaks(args.config_dir, args.enable_module, args.remove_system, args.apply)
    if args.command == "doctor":
        return run_doctor(args.config_dir)
    if args.command == "uninstall":
        return run_uninstall(args.apply)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
