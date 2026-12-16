"""Host system discovery, package queries, and dotfile secret scanning."""

from __future__ import annotations

import getpass
import os
import pwd
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("api-sk-token", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    (
        "credential-assignment",
        re.compile(
            r"(?im)^\s*(token|password|passwd|client_secret|api_key|apikey|secret_key|access_token|refresh_token)\s*[:=]\s*['\"]?[^\s'\"]{4,}"
        ),
    ),
]


@dataclass
class HostInfo:
    """Discovered host metadata used by audit, init, and doctor."""

    username: str
    hostname: str
    home: Path
    os_id: str
    os_pretty: str
    shell: str
    gpu_vendor: str
    session_type: str
    desktop: str
    git_name: str
    git_email: str
    has_local_delta_cli: bool
    has_nix: bool
    has_nh: bool
    has_flatpak: bool

    @property
    def target(self) -> str:
        return f"{self.username}@{self.hostname}"


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess capturing text output."""
    return subprocess.run(cmd, text=True, capture_output=True, check=check)


def _read_os_release() -> tuple[str, str]:
    os_release = Path("/etc/os-release")
    if not os_release.exists():
        return "linux", "Linux"
    os_id = "linux"
    pretty = "Linux"
    for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("ID="):
            os_id = line.split("=", 1)[1].strip().strip('"')
        elif line.startswith("PRETTY_NAME="):
            pretty = line.split("=", 1)[1].strip().strip('"')
    return os_id, pretty


def detect_gpu_vendor() -> str:
    """Detect primary GPU vendor via lspci when available."""
    if not shutil.which("lspci"):
        return "unknown"
    res = run_cmd(["lspci"], check=False)
    if res.returncode != 0:
        return "unknown"
    vga_lines = [
        line.lower()
        for line in res.stdout.splitlines()
        if any(tag in line.lower() for tag in ("vga", "3d", "display"))
    ]
    joined = "\n".join(vga_lines)
    if "nvidia" in joined:
        return "nvidia"
    if "intel" in joined:
        return "intel"
    if any(tok in joined for tok in ("amd", "radeon", "ati")):
        return "amd"
    return "unknown"


def read_git_identity(home: Path) -> tuple[str, str]:
    """Read existing user.name and user.email from git configs without mutating state."""
    candidates = [home / ".gitconfig", home / ".config" / "git" / "config"]
    name = ""
    email = ""
    if shutil.which("git"):
        for cfg in candidates:
            if not cfg.exists():
                continue
            if not name:
                r = run_cmd(["git", "config", "--file", str(cfg), "--get", "user.name"], check=False)
                if r.returncode == 0 and r.stdout.strip():
                    name = r.stdout.strip()
            if not email:
                r = run_cmd(["git", "config", "--file", str(cfg), "--get", "user.email"], check=False)
                if r.returncode == 0 and r.stdout.strip():
                    email = r.stdout.strip()
    return name or "Your Name", email or "you@example.com"


def detect_local_delta_cli(home: Path) -> bool:
    """Return True when ~/.local/bin/delta exists outside Nix (e.g. Zed's Delta CLI)."""
    delta_bin = home / ".local" / "bin" / "delta"
    if not (delta_bin.exists() or delta_bin.is_symlink()):
        return False
    resolved = os.path.realpath(delta_bin)
    return not resolved.startswith("/nix/store/")


def gather_host_info() -> HostInfo:
    """Collect host OS, user, shell, GPU, git, and toolchain availability."""
    home = Path.home()
    username = os.environ.get("USER") or getpass.getuser()
    hostname = os.environ.get("HOSTNAME") or socket.gethostname()
    os_id, os_pretty = _read_os_release()
    shell = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell or "/bin/bash"
    git_name, git_email = read_git_identity(home)
    return HostInfo(
        username=username,
        hostname=hostname,
        home=home,
        os_id=os_id,
        os_pretty=os_pretty,
        shell=shell,
        gpu_vendor=detect_gpu_vendor(),
        session_type=os.environ.get("XDG_SESSION_TYPE", "unknown"),
        desktop=os.environ.get("XDG_CURRENT_DESKTOP", "unknown"),
        git_name=git_name,
        git_email=git_email,
        has_local_delta_cli=detect_local_delta_cli(home),
        has_nix=shutil.which("nix") is not None or Path("/nix/var/nix/profiles/default/bin/nix").exists(),
        has_nh=shutil.which("nh") is not None,
        has_flatpak=shutil.which("flatpak") is not None,
    )


def get_pacman_packages() -> tuple[list[str], list[str]]:
    """Return sorted (explicit_native, explicit_foreign_aur) package lists."""
    if not shutil.which("pacman"):
        return [], []
    res_native = run_cmd(["pacman", "-Qqen"], check=False)
    res_aur = run_cmd(["pacman", "-Qqem"], check=False)
    native = sorted(set(res_native.stdout.splitlines())) if res_native.returncode == 0 else []
    aur = sorted(set(res_aur.stdout.splitlines())) if res_aur.returncode == 0 else []
    return native, aur


def pacman_required_by(pkg: str) -> list[str]:
    """Return list of installed Arch packages that require `pkg`."""
    if not shutil.which("pacman"):
        return ["<pacman-missing>"]
    res = run_cmd(["pacman", "-Qi", pkg], check=False)
    if res.returncode != 0:
        return ["<unknown>"]
    for line in res.stdout.splitlines():
        if line.startswith("Required By"):
            val = line.split(":", 1)[1].strip()
            if val == "None":
                return []
            return val.split()
    return []


def get_flatpak_apps() -> list[tuple[str, str, str]]:
    """Return [(app_id, name, installation_scope)] from flatpak list."""
    if not shutil.which("flatpak"):
        return []
    res = run_cmd(["flatpak", "list", "--app", "--columns=application,name,installation"], check=False)
    if res.returncode != 0:
        return []
    apps: list[tuple[str, str, str]] = []
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if len(parts) < 2:
            parts = line.split()
        if len(parts) >= 3:
            apps.append((parts[0], parts[1], parts[-1]))
        elif len(parts) == 2:
            apps.append((parts[0], parts[1], "unknown"))
    return apps


def is_nix_binary(binary: str, home: Path | None = None) -> tuple[bool, str]:
    """Check whether `binary` in PATH resolves inside Nix store or Nix profiles."""
    home = home or Path.home()
    found = shutil.which(binary)
    if not found:
        return False, "not in PATH"
    resolved = os.path.realpath(found)
    prefixes = (
        "/nix/store/",
        str(home / ".nix-profile"),
        str(home / ".local" / "state" / "nix" / "profiles"),
    )
    if resolved.startswith(prefixes) or found.startswith(prefixes):
        return True, resolved
    return False, f"resolves to non-Nix binary: {resolved}"


def scan_for_secrets(path: Path) -> list[str]:
    """Scan a file or directory for common credential/token patterns.

    Returns matched rule names without exposing secret contents.
    """
    if not path.exists():
        return []
    files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
    hits: set[str] = set()
    for file_path in files:
        try:
            if file_path.stat().st_size > 512 * 1024:
                continue
            raw = file_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw:
            continue
        text = raw.decode("utf-8", errors="replace")
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                hits.add(label)
    return sorted(hits)
