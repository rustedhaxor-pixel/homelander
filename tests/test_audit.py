"""Tests for package classification, GPU detection, secret scanning, and audit output."""

from __future__ import annotations

import json
from pathlib import Path

from homelander.classifier import (
    KEEP_HOST,
    MANUAL_REVIEW,
    MIGRATE_HOME_PACKAGES,
    audit_dotfiles,
    classify_package,
)
from homelander.operations import run_audit
from homelander.system import detect_gpu_vendor, gather_host_info, scan_for_secrets


def test_package_classification():
    assert classify_package("linux618", "native").bucket == KEEP_HOST
    assert classify_package("gnome-shell", "native").bucket == KEEP_HOST
    assert classify_package("custom-keyring", "native").bucket == KEEP_HOST
    assert classify_package("custom-mirrorlist", "native").bucket == KEEP_HOST
    assert classify_package("htop", "native").bucket == MIGRATE_HOME_PACKAGES
    assert classify_package("7zip", "native").nix_attr == "_7zz"
    assert classify_package("telegram-desktop", "native").nix_attr == "telegram-desktop"
    assert classify_package("jetbrains-toolbox", "aur").bucket == MANUAL_REVIEW
    assert classify_package("unknown-aur-tool", "aur").bucket == MANUAL_REVIEW


def test_gpu_detection_variants(fake_host):
    assert detect_gpu_vendor() == "intel"

    fake_host["set_state"](["GPU:01:00.0 VGA compatible controller: NVIDIA Corporation GA106"])
    assert detect_gpu_vendor() == "nvidia"

    fake_host["set_state"](["GPU:03:00.0 VGA compatible controller: Advanced Micro Devices [AMD/ATI] Navi 21"])
    assert detect_gpu_vendor() == "amd"

    fake_host["set_state"](["GPU:00:00.0 Host bridge: Generic"])
    assert detect_gpu_vendor() == "unknown"


def test_secret_scanner_and_dotfile_audit(fake_host):
    home: Path = fake_host["home"]
    hits = scan_for_secrets(home / ".config" / "rclone" / "rclone.conf")
    assert "credential-assignment" in hits

    clean_hits = scan_for_secrets(home / ".config" / "zed" / "settings.json")
    assert clean_hits == []

    custom_secret = home / ".config" / "custom-app"
    custom_secret.mkdir()
    (custom_secret / "key.pem").write_text("-----BEGIN RSA PRIVATE KEY-----\nabc\n", encoding="utf-8")

    entries = {e["name"]: e for e in audit_dotfiles(home)}
    assert entries["rclone"]["status"] == "exclude-secrets"
    assert entries["custom-app"]["status"] == "exclude-secrets"
    assert entries["zed"]["status"] == "managed-or-candidate"


def test_host_info_detects_local_delta_and_git(fake_host):
    info = gather_host_info()
    assert info.username == "tester"
    assert info.hostname == "mockarch"
    assert info.git_name == "Test User"
    assert info.git_email == "test@example.com"
    assert info.has_local_delta_cli is True


def test_run_audit_writes_markdown_and_json(fake_host, tmp_path: Path):
    md_out = tmp_path / "audit.md"
    json_out = tmp_path / "audit.json"
    rc = run_audit(write_report=str(md_out), json_path=str(json_out))
    assert rc == 0
    md = md_out.read_text(encoding="utf-8")
    assert "mockarch" in md
    assert "htop" in md
    assert "com.discordapp.Discord" in md
    assert "exclude-secrets" in md

    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["host"]["gpu_vendor"] == "intel"
    assert len(data["flatpaks"]) == 3


def test_scan_for_secrets_aws_github_and_skips_binary(tmp_path: Path):
    aws_file = tmp_path / "aws.txt"
    aws_key = "AKIA" + "DUMMYTESTKEY1234"
    aws_file.write_text(f"aws_access_key_id = {aws_key}\n", encoding="utf-8")
    assert "aws-access-key" in scan_for_secrets(aws_file)

    gh_file = tmp_path / "gh.txt"
    gh_tok = "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2"
    gh_file.write_text(f"auth={gh_tok}\n", encoding="utf-8")
    assert "github-token" in scan_for_secrets(gh_file)

    bin_file = tmp_path / "blob.bin"
    bin_file.write_bytes(b"\x00\x01\x02AKIA" + b"DUMMYTESTKEY1234")
    assert scan_for_secrets(bin_file) == []
