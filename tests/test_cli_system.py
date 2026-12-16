"""Tests for system commands."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from jeballto_cli.cli import app
from tests.conftest import SYSTEM_RESET_RESPONSE


def test_system_reset_soft_yes(invoke: Any) -> None:
    """Soft reset succeeds with --yes."""
    result = invoke(["system", "reset", "soft", "--yes"])
    assert result.exit_code == 0
    assert "soft" in result.stdout.lower()
    assert "IPSW cache cleared: no" in result.stdout
    assert "config deleted: no" in result.stdout
    assert "logs deleted: no" in result.stdout


def test_system_reset_hard_yes(invoke: Any) -> None:
    """Hard reset succeeds with --yes."""
    result = invoke(["system", "reset", "hard", "--yes"])
    assert result.exit_code == 0
    assert "hard" in result.stdout.lower()
    assert "IPSW cache cleared: yes" in result.stdout
    assert "config deleted: yes" in result.stdout
    assert "logs deleted: yes" in result.stdout
    assert "agent will terminate: yes" in result.stdout


def test_system_reset_requires_yes_without_tty(invoke: Any) -> None:
    """Reset without --yes fails safely in non-interactive mode."""
    result = invoke(["system", "reset", "soft"])

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "--yes" in result.stderr


def test_system_reset_invalid_mode(invoke: Any) -> None:
    """Invalid mode fails validation."""
    result = invoke(["system", "reset", "invalid", "--yes"])
    assert result.exit_code != 0


@pytest.mark.parametrize("mode", ["soft", "hard"])
@pytest.mark.parametrize(
    ("cache_state", "label"),
    [(True, "yes"), (False, "no"), (None, "unknown"), ("missing", "unknown")],
)
def test_reset_reports_actual_cache_cleanup(
    monkeypatch: pytest.MonkeyPatch, mode: str, cache_state: object, label: str
) -> None:
    """Results reflect the response even after partial cleanup or missing fields."""
    payload = SYSTEM_RESET_RESPONSE | {"mode": mode, "willTerminate": mode == "hard"}
    if cache_state == "missing":
        del payload["ipswCacheCleared"]
    else:
        payload["ipswCacheCleared"] = cache_state
    result = _invoke_with_handler(
        monkeypatch,
        ["system", "reset", mode, "--yes"],
        lambda _request: httpx.Response(200, json=payload),
    )
    assert result.exit_code == 0
    assert f"IPSW cache cleared: {label}" in result.stdout
    assert "IPSWs preserved" not in result.stdout


def test_hard_reset_confirmation_warns_about_ipsw_deletion(
    monkeypatch: pytest.MonkeyPatch, invoke: Any
) -> None:
    """The destructive confirmation explicitly includes downloaded IPSWs."""
    warnings: list[str] = []

    def capture(_context: Any, warning: str, *, yes: bool) -> None:
        warnings.append(warning)

    monkeypatch.setattr("jeballto_cli.commands.system.confirm_action", capture)
    result = invoke(["system", "reset", "hard", "--yes"])
    assert result.exit_code == 0
    assert "downloaded IPSW cache" in warnings[0]
    assert "preserved" not in warnings[0]


def test_reset_help_distinguishes_ipsw_retention(invoke: Any) -> None:
    result = invoke(["system", "reset", "--help"])
    assert result.exit_code == 0
    assert "downloaded IPSW cache" in result.stdout
    assert "Both preserve" not in result.stdout
    assert "IPSWs are preserved" not in result.stdout


def test_partial_hard_reset_reports_failed_cache_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = SYSTEM_RESET_RESPONSE | {
        "mode": "hard",
        "errors": ["Could not remove IPSWCache"],
    }
    result = _invoke_with_handler(
        monkeypatch,
        ["system", "reset", "hard", "--yes"],
        lambda _request: httpx.Response(500, json=payload),
    )
    assert result.exit_code == 1
    assert "IPSW cache cleared: no" in result.stdout
    assert "Could not remove IPSWCache" in result.stdout
    assert "agent will terminate: yes" not in result.stdout


def test_system_hard_reset_partial_http_500_returns_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A partial hard reset body remains visible and produces exit status one."""
    payload = {
        "mode": "hard",
        "vmsDeleted": 1,
        "vmsFailed": 1,
        "imagesDeleted": 1,
        "imagesFailed": 0,
        "configDeleted": False,
        "logsDeleted": False,
        "ipswCacheCleared": False,
        "willTerminate": False,
        "errors": ["one VM could not be deleted"],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/system/reset"
        return httpx.Response(500, json=payload)

    result = _invoke_with_handler(
        monkeypatch,
        ["--output", "json", "system", "reset", "hard", "--yes"],
        handler,
    )

    assert result.exit_code == 1
    assert json.loads(result.stdout) == payload
    assert result.stderr == ""


def test_system_capabilities(invoke: Any) -> None:
    """Get system capabilities."""
    result = invoke(["system", "capabilities"])
    assert result.exit_code == 0
    assert "macOSVirtualization" in result.stdout
    assert "ociImagePackaging" in result.stdout


def test_system_capabilities_json_is_clean(invoke: Any) -> None:
    """Capabilities preserve the host and feature payload for automation."""
    result = invoke(["--output", "json", "system", "capabilities"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["host"]["virtualizationSupported"] is True
    assert payload["features"][0]["minimumOS"]
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("enabled", "label"),
    [(True, "enabled"), (False, "disabled"), (None, "enablement unknown")],
)
def test_capabilities_enablement_is_explicit(
    monkeypatch: pytest.MonkeyPatch, enabled: bool | None, label: str
) -> None:
    """Feature summaries distinguish disabled from missing enablement."""
    payload = {
        "features": [{
            "id": "screenshotCapture",
            "status": "unavailable",
            "enabled": enabled,
            "lifecycle": "stable",
            "minimumOS": "26.0",
            "reason": "Display is unavailable.",
        }],
    }
    result = _invoke_with_handler(
        monkeypatch,
        ["system", "capabilities"],
        lambda _request: httpx.Response(200, json=payload),
    )
    assert result.exit_code == 0
    assert f"screenshotCapture: unavailable, {label}, stable" in result.stdout
    assert "Display is unavailable." in result.stdout
    assert "min macOS" not in result.stdout


def _invoke_with_handler(
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    handler: Any,
) -> Any:
    """Invoke the CLI against one local mock handler."""
    monkeypatch.setenv("JEBALLTO_BASE_URL", "http://test:8011/v1")
    monkeypatch.setenv("JEBALLTO_TOKEN", "test-token")
    original_init = httpx.Client.__init__

    def patched_init(self: httpx.Client, **kwargs: Any) -> None:
        kwargs["transport"] = httpx.MockTransport(handler)
        original_init(self, **kwargs)

    monkeypatch.setattr(httpx.Client, "__init__", patched_init)
    return CliRunner().invoke(app, args)
