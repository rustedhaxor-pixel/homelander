"""Arch/Manjaro package and dotfile classification rules."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .system import scan_for_secrets

KEEP_HOST = "keep-host"
MIGRATE_HM_MODULE = "migrate-hm-module"
MIGRATE_HOME_PACKAGES = "migrate-home-packages"
MIGRATE_NIX_FLATPAK = "migrate-nix-flatpak"
MANUAL_REVIEW = "manual-review"

HOST_EXACT = {
    "acpi",
    "acpid",
    "amd-ucode",
    "apparmor",
    "b43-fwcutter",
    "base",
    "base-devel",
    "bibata-cursor-theme",
    "btrfs-progs",
    "btrfsmaintenance",
    "ca-certificates",
    "cpupower",
    "cronie",
    "cryptsetup",
    "device-mapper",
    "diffutils",
    "dmidecode",
    "dmraid",
    "dnsmasq",
    "docker",
    "docker-buildx",
    "docker-compose",
    "docker-machine",
    "dosfstools",
    "e2fsprogs",
    "ecryptfs-utils",
    "efibootmgr",
    "ex-vi-compat",
    "exfatprogs",
    "f2fs-tools",
    "fakeroot",
    "filesystem",
    "fish",
    "fisher",
    "fprintd",
    "gdm",
    "glibc",
    "glibc-locales",
    "grub",
    "grub-btrfs",
    "grub-theme-manjaro",
    "gufw",
    "inetutils",
    "install-grub",
    "intel-ucode",
    "jfsutils",
    "kvantum-manjaro",
    "lib32-vulkan-intel",
    "lib32-vulkan-nouveau",
    "lib32-vulkan-radeon",
    "libdvdcss",
    "libpamac-flatpak-plugin",
    "linux",
    "linux-firmware",
    "linux-firmware-meta",
    "logrotate",
    "lvm2",
    "malcontent",
    "man-db",
    "man-pages",
    "mdadm",
    "memtest86+",
    "memtest86+-efi",
    "mesa-utils",
    "mhwd",
    "mhwd-db",
    "mkinitcpio",
    "mkinitcpio-openswap",
    "modemmanager",
    "nerdctl",
    "networkmanager",
    "nss-mdns",
    "ntfs-3g",
    "openssh",
    "openssl-3",
    "os-prober",
    "pacman",
    "pamac-gnome-integration",
    "pamac-gtk",
    "papirus-icon-theme",
    "perl",
    "pipewire",
    "plymouth-theme-manjaro",
    "power-profiles-daemon",
    "python",
    "qt5ct",
    "qt6ct",
    "s-nail",
    "sbctl",
    "sof-firmware",
    "squashfs-tools",
    "sudo",
    "sysfsutils",
    "system-config-printer",
    "systemd",
    "tar",
    "texinfo",
    "timeshift",
    "timeshift-autosnap-manjaro",
    "udev-usb-sync",
    "update-grub",
    "usbutils",
    "virtualbox",
    "vulkan-intel",
    "vulkan-nouveau",
    "vulkan-radeon",
    "which",
    "wireless-regdb",
    "wpa_supplicant",
    "xfsprogs",
    "xorg-server",
    "xz",
    "yay",
    "yubikey-manager",
    "zsh",
}

HOST_PREFIXES = (
    "linux6",
    "linux5",
    "gnome-",
    "manjaro-",
    "gvfs",
    "network-manager-",
    "networkmanager-",
    "xf86-video-",
    "adw-gtk-",
    "noto-fonts",
    "ttf-",
    "nerdfonts-",
    "ffmpeg",
    "nautilus",
)

HOST_SUFFIXES = (
    "-keyring",
    "-mirrorlist",
)

HOST_GNOME_APPS = {
    "baobab",
    "collision",
    "decibels",
    "deja-dup",
    "endeavour",
    "file-roller",
    "fragments",
    "gtksourceview-pkgbuild",
    "iagno",
    "loupe",
    "papers",
    "quadrapassel",
    "rygel",
    "seahorse",
    "showtime",
    "simple-scan",
    "snapshot",
    "webapp-manager",
    "xterm",
}

# Arch package -> (bucket, nix_attr, kind [cli|gui], binaries, note)
KNOWN_MAP: dict[str, tuple[str, str, str, tuple[str, ...], str]] = {
    "git": (MIGRATE_HM_MODULE, "programs.git", "cli", ("git",), "Managed via programs.git module"),
    "tmux": (MIGRATE_HM_MODULE, "programs.tmux", "cli", ("tmux",), "Managed via programs.tmux module"),
    "bat": (MIGRATE_HM_MODULE, "programs.bat", "cli", ("bat",), "Managed via programs.bat module"),
    "fzf": (MIGRATE_HM_MODULE, "fzf", "cli", ("fzf",), "Managed in core-cli module"),
    "neovim": (MIGRATE_HOME_PACKAGES, "neovim", "cli", ("nvim",), "CLI editor"),
    "ripgrep": (MIGRATE_HOME_PACKAGES, "ripgrep", "cli", ("rg",), "CLI search"),
    "fd": (MIGRATE_HOME_PACKAGES, "fd", "cli", ("fd",), "CLI file finder"),
    "eza": (MIGRATE_HOME_PACKAGES, "eza", "cli", ("eza",), "Modern ls replacement"),
    "zoxide": (MIGRATE_HOME_PACKAGES, "zoxide", "cli", ("zoxide",), "Smart cd"),
    "btop": (MIGRATE_HOME_PACKAGES, "btop", "cli", ("btop",), "System monitor"),
    "htop": (MIGRATE_HOME_PACKAGES, "htop", "cli", ("htop",), "Process viewer"),
    "jq": (MIGRATE_HOME_PACKAGES, "jq", "cli", ("jq",), "JSON processor"),
    "lazygit": (MIGRATE_HOME_PACKAGES, "lazygit", "cli", ("lazygit",), "Git TUI"),
    "micro": (MIGRATE_HOME_PACKAGES, "micro", "cli", ("micro",), "Terminal editor"),
    "wl-clipboard": (MIGRATE_HOME_PACKAGES, "wl-clipboard", "cli", ("wl-copy", "wl-paste"), "Wayland clipboard tools"),
    "rsync": (MIGRATE_HOME_PACKAGES, "rsync", "cli", ("rsync",), "File sync utility"),
    "7zip": (MIGRATE_HOME_PACKAGES, "_7zz", "cli", ("7zz",), "Archive tool"),
    "unzip": (MIGRATE_HOME_PACKAGES, "unzip", "cli", ("unzip",), "Zip extractor"),
    "zip": (MIGRATE_HOME_PACKAGES, "zip", "cli", ("zip",), "Zip archiver"),
    "unrar": (MIGRATE_HOME_PACKAGES, "unrar", "cli", ("unrar",), "RAR extractor"),
    "inxi": (MIGRATE_HOME_PACKAGES, "inxi", "cli", ("inxi",), "System info CLI"),
    "android-tools": (MIGRATE_HOME_PACKAGES, "android-tools", "cli", ("adb", "fastboot"), "Android platform tools"),
    "less": (MIGRATE_HOME_PACKAGES, "less", "cli", ("less",), "Pager utility"),
    "wget": (MIGRATE_HOME_PACKAGES, "wget", "cli", ("wget",), "CLI downloader"),
    "curl": (MIGRATE_HOME_PACKAGES, "curl", "cli", ("curl",), "HTTP CLI (keep host fallback or migrate)"),
    "nano": (MIGRATE_HOME_PACKAGES, "nano", "cli", ("nano",), "Terminal editor"),
    "nano-syntax-highlighting": (KEEP_HOST, "-", "cli", (), "Companion to host nano"),
    "claude-code": (MIGRATE_HOME_PACKAGES, "claude-code", "cli", ("claude",), "Available in nixpkgs-unstable (allowUnfree)"),
    "vlc": (MIGRATE_HOME_PACKAGES, "vlc", "gui", ("vlc",), "GUI media player"),
    "telegram-desktop": (MIGRATE_HOME_PACKAGES, "telegram-desktop", "gui", ("Telegram",), "GUI messenger"),
    "firefox": (MIGRATE_HOME_PACKAGES, "firefox", "gui", ("firefox",), "GUI web browser"),
    "libreoffice-still": (MIGRATE_HOME_PACKAGES, "libreoffice", "gui", ("libreoffice",), "Office suite"),
    "libreoffice-fresh": (MIGRATE_HOME_PACKAGES, "libreoffice", "gui", ("libreoffice",), "Office suite"),
    "thunderbird": (MIGRATE_HOME_PACKAGES, "thunderbird", "gui", ("thunderbird",), "Email client"),
    "google-chrome": (MANUAL_REVIEW, "google-chrome", "gui", ("google-chrome-stable",), "Self-updating/Widevine; keep on host or review"),
    "jetbrains-toolbox": (MANUAL_REVIEW, "jetbrains-toolbox", "gui", ("jetbrains-toolbox",), "Self-updates IDEs; keep on host"),
}

SENSITIVE_CONFIG_DIRS = {
    "rclone": "DO NOT COMMIT (contains remote credentials/tokens)",
    "Google": "DO NOT COMMIT (browser/auth state)",
    "google-chrome": "DO NOT COMMIT (cookies, sessions, secrets)",
    "mozilla": "DO NOT COMMIT (Firefox profile/cookies)",
    "dconf": "Binary state database (manage declarative keys via dconf.settings if needed)",
    "goa-1.0": "DO NOT COMMIT (GNOME Online Accounts)",
    "JetBrains": "IDE caches & licenses; keep mutable outside Nix",
    "VirtualBox": "VM configs; keep on host",
    "ssh": "DO NOT COMMIT (SSH keys/config)",
    "gnupg": "DO NOT COMMIT (GPG keys)",
    "aws": "DO NOT COMMIT (cloud credentials)",
    "kube": "DO NOT COMMIT (Kubernetes credentials)",
}

MANAGED_CONFIG_DIRS = {
    "fish": "Hybrid: config.fish symlinked via mkOutOfStoreSymlink + conf.d/10-home-manager.fish",
    "zed": "Hybrid: settings.json symlinked via mkOutOfStoreSymlink",
    "git": "Declarative: managed via programs.git",
    "micro": "Candidate: bindings.json / settings.json can move to xdg.configFile",
    "tilix": "Candidate: keep mutable or export dconf if migrating tilix",
}


@dataclass
class PackageFinding:
    """Classification output for a single Arch/AUR package."""

    name: str
    source: str
    bucket: str
    nix_attr: str
    kind: str
    note: str
    nix_verified: str = "unverified"


def classify_package(pkg: str, source: str) -> PackageFinding:
    """Classify an explicit native or AUR package into a migration bucket."""
    if pkg in KNOWN_MAP:
        bucket, nix_attr, kind, _bins, note = KNOWN_MAP[pkg]
        return PackageFinding(pkg, source, bucket, nix_attr, kind, note)

    if (
        pkg in HOST_EXACT
        or pkg in HOST_GNOME_APPS
        or pkg.startswith(HOST_PREFIXES)
        or pkg.endswith(HOST_SUFFIXES)
    ):
        return PackageFinding(
            pkg,
            source,
            KEEP_HOST,
            "-",
            "host",
            "Host OS, desktop, kernel, or hardware infrastructure",
        )

    if source == "aur":
        return PackageFinding(
            pkg,
            source,
            MANUAL_REVIEW,
            "-",
            "gui",
            "AUR package; verify nixpkgs availability or keep on AUR",
        )

    return PackageFinding(
        pkg,
        source,
        MANUAL_REVIEW,
        pkg,
        "cli",
        "Uncategorized native package; review before migrating",
    )


def verify_nix_attr(attr: str) -> str:
    """Verify whether a nixpkgs attribute resolves via `nix eval`."""
    if not attr or attr == "-" or attr.startswith("programs."):
        return "n/a"
    if not shutil.which("nix"):
        return "skipped (nix not installed)"
    res = subprocess.run(
        ["nix", "eval", "--raw", f"nixpkgs#{attr}.pname"],
        text=True,
        capture_output=True,
        check=False,
    )
    return "exists" if res.returncode == 0 else "not-found"


def audit_dotfiles(home: Path) -> list[dict[str, object]]:
    """Inspect ~/.config entries for secrets and Home Manager candidacy."""
    config_dir = home / ".config"
    entries: list[dict[str, object]] = []
    if not config_dir.exists():
        return entries

    for entry in sorted(config_dir.iterdir(), key=lambda p: p.name.lower()):
        name = entry.name
        secret_hits = scan_for_secrets(entry)
        if name in SENSITIVE_CONFIG_DIRS or secret_hits:
            status = "exclude-secrets"
            note = SENSITIVE_CONFIG_DIRS.get(
                name,
                f"DO NOT COMMIT (secret pattern detected: {', '.join(secret_hits)})",
            )
        elif name in MANAGED_CONFIG_DIRS:
            status = "managed-or-candidate"
            note = MANAGED_CONFIG_DIRS[name]
        else:
            status = "unmanaged"
            note = "Desktop/app state or cache; review only if custom configured"
        entries.append(
            {
                "name": name,
                "path": str(entry),
                "status": status,
                "secret_hits": secret_hits,
                "note": note,
            }
        )
    return entries
