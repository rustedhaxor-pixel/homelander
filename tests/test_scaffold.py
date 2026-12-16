"""Tests for homelander init scaffolding, secret exclusion, and Nix syntax validity."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from homelander.operations import run_init


def test_init_scaffolds_repo_and_avoids_secrets_and_delta_collision(fake_host, tmp_path: Path):
    target = tmp_path / "nix-config"
    rc = run_init(str(target), gui_mode="hybrid", enable_flatpak=False, no_git=True)
    assert rc == 0

    assert (target / "flake.nix").is_file()
    assert (target / "hosts" / "mockarch" / "home.nix").is_file()
    assert (target / "hosts" / "mockarch" / "arch-packages.txt").is_file()
    assert (target / "hosts" / "mockarch" / "migration-audit.md").is_file()
    assert (target / "justfile").is_file()
    assert (target / "dotfiles" / "fish" / "config.fish").is_file()
    assert (target / "dotfiles" / "zed" / "settings.json").is_file()
    assert not (target / "dotfiles" / "rclone").exists()

    git_nix = (target / "modules" / "home" / "git.nix").read_text(encoding="utf-8")
    assert "${pkgs.delta}/bin/delta" in git_nix
    assert "programs.delta" not in git_nix

    gui_nix = (target / "modules" / "home" / "gui.nix").read_text(encoding="utf-8")
    assert "targets.genericLinux.gpu.enable = true;" in gui_nix
    assert "#   vlc" in gui_nix

    flatpak_nix = (target / "modules" / "home" / "flatpak.nix").read_text(encoding="utf-8")
    assert "com.discordapp.Discord" in flatpak_nix
    assert "lib.mkDefault false" in flatpak_nix


def test_init_refuses_to_copy_secret_in_zed_settings(fake_host, tmp_path: Path):
    home: Path = fake_host["home"]
    fake_key = "sk-" + "dummytest0000000000"
    (home / ".config" / "zed" / "settings.json").write_text(
        f'{{"api_key": "{fake_key}"}}\n',
        encoding="utf-8",
    )
    target = tmp_path / "nix-config-secret"
    rc = run_init(str(target), no_git=True)
    assert rc == 0
    assert not (target / "dotfiles" / "zed" / "settings.json").exists()
    editors_nix = (target / "modules" / "home" / "editors.nix").read_text(encoding="utf-8")
    assert "# xdg.configFile" in editors_nix


def test_init_nix_gui_mode_and_zsh_without_local_delta(fake_host, tmp_path: Path, monkeypatch):
    home: Path = fake_host["home"]
    (home / ".local" / "bin" / "delta").unlink()
    monkeypatch.setenv("SHELL", "/usr/bin/zsh")

    target = tmp_path / "nix-config-zsh"
    rc = run_init(str(target), gui_mode="nix", enable_flatpak=True, no_git=True)
    assert rc == 0

    assert (target / "modules" / "home" / "shell.nix").is_file()
    assert not (target / "modules" / "home" / "fish.nix").exists()
    git_nix = (target / "modules" / "home" / "git.nix").read_text(encoding="utf-8")
    assert "programs.delta" in git_nix
    gui_nix = (target / "modules" / "home" / "gui.nix").read_text(encoding="utf-8")
    assert "    vlc" in gui_nix
    flatpak_nix = (target / "modules" / "home" / "flatpak.nix").read_text(encoding="utf-8")
    assert "enable = true;" in flatpak_nix


def test_generated_nix_files_parse_cleanly(fake_host, tmp_path: Path):
    nix_inst = shutil.which("nix-instantiate") or (
        "/nix/var/nix/profiles/default/bin/nix-instantiate"
        if Path("/nix/var/nix/profiles/default/bin/nix-instantiate").exists()
        else None
    )
    if not nix_inst:
        pytest.skip("nix-instantiate not installed")

    target = tmp_path / "nix-syntax-check"
    assert run_init(str(target), gui_mode="nix", no_git=True) == 0

    nix_files = sorted(target.rglob("*.nix"))
    assert len(nix_files) >= 12
    for nix_file in nix_files:
        res = subprocess.run([nix_inst, "--parse", str(nix_file)], text=True, capture_output=True, check=False)
        assert res.returncode == 0, f"Parse failed for {nix_file}: {res.stderr}"


def test_init_refuses_non_empty_dir_without_force_and_allows_force(fake_host, tmp_path: Path):
    target = tmp_path / "non-empty"
    target.mkdir()
    (target / "marker.txt").write_text("keep", encoding="utf-8")

    assert run_init(str(target), no_git=True, force=False) == 1
    assert not (target / "flake.nix").exists()

    assert run_init(str(target), no_git=True, force=True) == 0
    assert (target / "flake.nix").is_file()


def test_init_nvidia_gpu_disables_mesa_and_bash_uses_shell_nix(fake_host, tmp_path: Path, monkeypatch):
    fake_host["set_state"](["GPU:01:00.0 VGA compatible controller: NVIDIA Corporation AD104"])
    monkeypatch.setenv("SHELL", "/bin/bash")
    target = tmp_path / "nvidia-bash"
    assert run_init(str(target), no_git=True) == 0

    gui_nix = (target / "modules" / "home" / "gui.nix").read_text(encoding="utf-8")
    assert "targets.genericLinux.gpu.enable = false;" in gui_nix
    shell_nix = (target / "modules" / "home" / "shell.nix").read_text(encoding="utf-8")
    assert "programs.bash" in shell_nix
