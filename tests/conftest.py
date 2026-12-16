"""Shared pytest fixtures providing an isolated mock Arch/Manjaro host."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Callable

import pytest


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def fake_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Create an isolated fake Arch Linux home and mock CLI shims in PATH."""
    home = tmp_path / "home"
    bin_dir = tmp_path / "mock-bin"
    nix_store = tmp_path / "nix" / "store" / "abc123-pkg" / "bin"
    home.mkdir(parents=True)
    bin_dir.mkdir(parents=True)
    nix_store.mkdir(parents=True)

    # Realistic dotfiles
    (home / ".gitconfig").write_text(
        "[init]\n\tdefaultBranch = main\n[user]\n\tname = Test User\n\temail = test@example.com\n",
        encoding="utf-8",
    )
    (home / ".config" / "fish").mkdir(parents=True)
    (home / ".config" / "fish" / "config.fish").write_text(
        "if status is-interactive\n    # fish\nend\n",
        encoding="utf-8",
    )
    (home / ".config" / "zed").mkdir(parents=True)
    (home / ".config" / "zed" / "settings.json").write_text(
        '{"ui_font_size": 15, "theme": "One Dark"}\n',
        encoding="utf-8",
    )
    (home / ".config" / "rclone").mkdir(parents=True)
    (home / ".config" / "rclone" / "rclone.conf").write_text(
        "[drive]\ntype = drive\ntoken = super_secret_oauth_token_12345\n",
        encoding="utf-8",
    )
    (home / ".local" / "bin").mkdir(parents=True)
    _write_exec(home / ".local" / "bin" / "delta", "#!/bin/sh\necho zed-delta\n")

    state_file = tmp_path / "mock-state.txt"
    state_file.write_text(
        "\n".join(
            [
                "NATIVE:base",
                "NATIVE:linux618",
                "NATIVE:fish",
                "NATIVE:htop",
                "NATIVE:micro",
                "NATIVE:rsync",
                "NATIVE:vlc",
                "NATIVE:telegram-desktop",
                "NATIVE:google-chrome",
                "AUR:yay",
                "AUR:jetbrains-toolbox",
                "REQBY:rsync:timeshift",
                "FLATPAK:com.discordapp.Discord\tDiscord\tsystem",
                "FLATPAK:com.slack.Slack\tSlack\tsystem",
                "FLATPAK:com.slack.Slack\tSlack\tuser",
                "GPU:00:02.0 VGA compatible controller: Intel Corporation HD Graphics 5500",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    _write_exec(
        bin_dir / "pacman",
        f"""#!/usr/bin/env python3
import sys
from pathlib import Path

lines = Path({str(state_file)!r}).read_text().splitlines()
args = sys.argv[1:]
if args == ["-Qqen"]:
    for l in lines:
        if l.startswith("NATIVE:"):
            print(l.split(":", 1)[1])
elif args == ["-Qqem"]:
    for l in lines:
        if l.startswith("AUR:"):
            print(l.split(":", 1)[1])
elif len(args) == 2 and args[0] == "-Qi":
    pkg = args[1]
    req = "None"
    for l in lines:
        if l.startswith(f"REQBY:{{pkg}}:"):
            req = l.split(":", 2)[2]
    print(f"Name            : {{pkg}}")
    print(f"Required By     : {{req}}")
else:
    sys.exit(1)
""",
    )

    _write_exec(
        bin_dir / "flatpak",
        f"""#!/usr/bin/env python3
import sys
from pathlib import Path

lines = Path({str(state_file)!r}).read_text().splitlines()
args = sys.argv[1:]
if args[:2] == ["list", "--app"]:
    for l in lines:
        if l.startswith("FLATPAK:"):
            print(l.split(":", 1)[1])
elif args[:2] == ["uninstall", "--system"]:
    print("UNINSTALLED", " ".join(args[2:]))
""",
    )

    _write_exec(
        bin_dir / "lspci",
        f"""#!/usr/bin/env python3
from pathlib import Path
for l in Path({str(state_file)!r}).read_text().splitlines():
    if l.startswith("GPU:"):
        print(l.split(":", 1)[1])
""",
    )

    # Ensure host /usr/bin tools (git, sh, etc.) remain reachable after mock-bin
    orig_path = os.environ.get("PATH", "/usr/bin:/bin")
    nix_bin = "/nix/var/nix/profiles/default/bin"
    extra_nix = f":{nix_bin}" if Path(nix_bin).exists() else ""
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USER", "tester")
    monkeypatch.setenv("HOSTNAME", "mockarch")
    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    monkeypatch.setenv("PATH", f"{bin_dir}:{home / '.local' / 'bin'}:{orig_path}{extra_nix}")

    def set_state(new_lines: list[str]) -> None:
        state_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    def make_host_bin(name: str) -> Path:
        p = bin_dir / name
        _write_exec(p, f"#!/bin/sh\necho host-{name}\n")
        return p

    def make_nix_bin(name: str) -> Path:
        # Symlink in ~/.nix-profile/bin pointing into tmp nix/store? Note is_nix_binary checks /nix/store/ or ~/.nix-profile
        prof_bin = home / ".nix-profile" / "bin"
        prof_bin.mkdir(parents=True, exist_ok=True)
        target = nix_store / name
        _write_exec(target, f"#!/bin/sh\necho nix-{name}\n")
        link = prof_bin / name
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(target)
        # Put ~/.nix-profile/bin ahead of mock-bin
        cur_path = os.environ["PATH"]
        if str(prof_bin) not in cur_path:
            monkeypatch.setenv("PATH", f"{prof_bin}:{cur_path}")
        return link

    return {
        "home": home,
        "bin_dir": bin_dir,
        "state_file": state_file,
        "set_state": set_state,
        "make_host_bin": make_host_bin,
        "make_nix_bin": make_nix_bin,
    }
