"""Tests for Keychain command input and saved-token lookup."""

import subprocess

import pytest

from jeballto_cli import keychain

TOKEN = "S" * 510 + '"\\'
LOCALHOST = "http://localhost:8011/v1"
LOOPBACK = "http://127.0.0.1:8011/v1"


def test_save_passes_encoded_secret_over_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(args: list[str], *, input: str, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        assert args == [keychain.SECURITY, "-q", "-i"]
        assert f'-a "{LOCALHOST}"' in input
        assert input.endswith(f"-X {TOKEN.encode().hex()}\n")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(keychain.subprocess, "run", run)

    keychain.save_token(LOOPBACK, TOKEN)


def test_load_falls_back_to_legacy_loopback_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts: list[str] = []

    def run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        account = args[args.index("-a") + 1]
        accounts.append(account)
        if account == LOOPBACK:
            return subprocess.CompletedProcess(args, 0, stdout=f"{TOKEN}\n")
        return subprocess.CompletedProcess(args, keychain.ITEM_NOT_FOUND)

    monkeypatch.setattr(keychain.subprocess, "run", run)

    assert keychain.load_token(LOCALHOST) == TOKEN
    assert accounts == [LOCALHOST, LOOPBACK]


def test_load_reports_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, 5)

    monkeypatch.setattr(keychain.subprocess, "run", run)

    with pytest.raises(keychain.KeychainError, match="Timed out"):
        keychain.load_token(LOCALHOST)
