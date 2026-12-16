"""Tests for local validation aligned with the Agent contract."""

from __future__ import annotations

import pytest
import typer

from jeballto_cli.ui import forwarding_host, url_host
from jeballto_cli.validation import (
    MAX_COMMAND_BYTES,
    MAX_IPSW_PATH_BYTES,
    MAX_IPSW_SOURCE_BYTES,
    MAX_PASSWORD_BYTES,
    validate_command,
    validate_ipsw_source,
    validate_jeballtofile,
    validate_keystrokes,
    validate_password,
    validate_registry_host,
    validate_registry_password,
    validate_registry_username,
    validate_ssh_username,
    validate_vm_name,
)


@pytest.mark.parametrize(
    "value",
    ["dev", "Dev VM.1", "żółw", "e\u0301", "\u0915\u093e", "\u1100\u1161"],
)
def test_validate_vm_name_accepts_agent_names(value: str) -> None:
    """VM names support the same characters as the Agent."""
    assert validate_vm_name(value) == value


@pytest.mark.parametrize(
    "value", ["", " dev", "dev ", "dev/name", "x" * 101, "dev\u200d", "\U0001f600"]
)
def test_validate_vm_name_rejects_invalid_names(value: str) -> None:
    """Malformed VM names fail before an HTTP request."""
    with pytest.raises(typer.BadParameter):
        validate_vm_name(value)


@pytest.mark.parametrize("grapheme", ["x", "e\u0301", "\u0915\u093e", "\u1100\u1161"])
def test_validate_vm_name_counts_grapheme_clusters(grapheme: str) -> None:
    """Swift's 100-character limit includes decomposed and multi-scalar names."""
    value = grapheme * 100
    assert validate_vm_name(value) == value
    with pytest.raises(typer.BadParameter):
        validate_vm_name(value + grapheme)


@pytest.mark.parametrize("value", ["admin", "_build", "user.name-1"])
def test_validate_ssh_username_accepts_agent_usernames(value: str) -> None:
    """Valid ASCII SSH usernames pass unchanged."""
    assert validate_ssh_username(value) == value


@pytest.mark.parametrize("value", ["", ".admin", "-admin", "żółw", "x" * 256])
def test_validate_ssh_username_rejects_invalid_usernames(value: str) -> None:
    """Invalid SSH usernames get an actionable local error."""
    with pytest.raises(typer.BadParameter):
        validate_ssh_username(value)


def test_validate_command_uses_utf8_byte_limit() -> None:
    """The command budget is measured in UTF-8 bytes, like the Agent."""
    assert validate_command("a" * MAX_COMMAND_BYTES)
    with pytest.raises(typer.BadParameter):
        validate_command("ą" * (MAX_COMMAND_BYTES // 2 + 1))


def test_validate_password_enforces_bytes_and_line_safety() -> None:
    """Passwords preserve the Agent's size and control-character constraints."""
    assert validate_password("a" * MAX_PASSWORD_BYTES, name="password")
    for value in ("line\nbreak", "carriage\rreturn", "nul\0byte", "ą" * 8193):
        with pytest.raises(typer.BadParameter):
            validate_password(value, name="password")


def test_validate_keystrokes_enforces_request_limits() -> None:
    """Keystroke requests reject empty and oversized aggregates."""
    assert validate_keystrokes(["hello", "<enter>"])
    for values in ([], ["a" * 10_001], ["a" * 5001, "b" * 5000], ["x"] * 1001):
        with pytest.raises(typer.BadParameter):
            validate_keystrokes(values)


@pytest.mark.parametrize(
    "value",
    ["registry.example.com", "localhost:5000", "registry.example.com:00080"],
)
def test_validate_registry_host_accepts_agent_hosts(value: str) -> None:
    """Registry hosts follow the Agent's lowercase hostname and port syntax."""
    assert validate_registry_host(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        "Registry.example.com",
        "registry_example.com",
        "-registry.example.com",
        "registry.example.com:0",
        "registry.example.com:65536",
        "registry.example.com:" + "9" * 5000,
    ],
)
def test_validate_registry_host_rejects_invalid_hosts(value: str) -> None:
    """Invalid registry hosts fail locally."""
    with pytest.raises(typer.BadParameter):
        validate_registry_host(value)


def test_validate_registry_credentials_match_agent_limits() -> None:
    """Registry credentials reject empty, control, and oversized values."""
    assert validate_registry_username("build-user") == "build-user"
    assert validate_registry_password("secret") == "secret"
    for validator, value in (
        (validate_registry_username, ""),
        (validate_registry_username, "bad\tuser"),
        (validate_registry_username, "ą" * 513),
        (validate_registry_password, ""),
        (validate_registry_password, "bad\nsecret"),
    ):
        with pytest.raises(typer.BadParameter):
            validator(value)


@pytest.mark.parametrize(
    "value",
    [
        "https://cdn.example.com/macos.ipsw?token=secret",
        "/tmp/macos.ipsw",
        "file:///tmp/macos.ipsw",
        "file://localhost/tmp/macos.ipsw",
    ],
)
def test_validate_ipsw_source_accepts_supported_sources(value: str) -> None:
    """HTTPS and absolute local IPSW sources pass local validation."""
    assert validate_ipsw_source(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        "http://cdn.example.com/macos.ipsw",
        "https://user:secret@cdn.example.com/macos.ipsw",
        "https://cdn.example.com/macos.ipsw#fragment",
        "https://cdn.example.com:0/macos.ipsw",
        "relative/macos.ipsw",
        "file://remote.example.com/tmp/macos.ipsw",
    ],
)
def test_validate_ipsw_source_rejects_unsafe_sources(value: str) -> None:
    """Unsafe or ambiguous IPSW sources return a friendly error."""
    with pytest.raises(typer.BadParameter):
        validate_ipsw_source(value)


def test_validate_ipsw_source_enforces_both_byte_budgets() -> None:
    """Source and normalized local paths have distinct byte limits."""
    assert validate_ipsw_source("https://example.com/" + "a" * 4000)
    with pytest.raises(typer.BadParameter):
        validate_ipsw_source("/" + "a" * MAX_IPSW_PATH_BYTES)
    with pytest.raises(typer.BadParameter):
        validate_ipsw_source("https://example.com/" + "a" * MAX_IPSW_SOURCE_BYTES)


def test_validate_jeballtofile_accepts_current_lifecycle() -> None:
    """A valid install, start, execute workflow passes."""
    validate_jeballtofile(
        "dev",
        [
            {"type": "install"},
            {"type": "start"},
            {"type": "execute", "command": "echo hello", "user": "admin"},
            {"type": "stop"},
        ],
        source="/tmp/macos.ipsw",
    )


def test_validate_jeballtofile_accepts_null_optional_fields_on_every_step() -> None:
    """Codable treats explicit nulls like omitted optional step fields."""
    empty_fields = dict.fromkeys(
        ("keystrokes", "command", "user", "password", "timeout", "seconds")
    )
    steps: list[dict[str, object]] = [
        {"type": "install"},
        {"type": "start"},
        {"type": "gui-open"},
        {"type": "keystrokes", "keystrokes": ["hello"]},
        {"type": "execute", "command": "echo hello"},
        {"type": "gui-close"},
        {"type": "stop"},
        {"type": "wait", "seconds": 1},
    ]
    validate_jeballtofile("dev", [empty_fields | step for step in steps], source=None)


@pytest.mark.parametrize(
    "field", ["keystrokes", "command", "user", "password", "timeout", "seconds"]
)
@pytest.mark.parametrize("value", [False, 0, "", []])
def test_validate_jeballtofile_rejects_non_null_unexpected_fields(
    field: str, value: object
) -> None:
    """Falsy values must not be mistaken for absent optional fields."""
    with pytest.raises(typer.BadParameter, match="does not accept"):
        validate_jeballtofile("dev", [{"type": "install", field: value}], source=None)


@pytest.mark.parametrize(
    ("steps", "source"),
    [
        ([{"type": "start"}], None),
        ([{"type": "install"}, {"type": "install"}], None),
        ([{"type": "install", "command": "echo no"}], None),
        ([{"type": "install"}, {"type": "execute", "command": "echo no"}], None),
        ([{"type": "install"}, {"type": "wait", "seconds": 0}], None),
        ([{"type": "install"}], "/tmp/macos.ipsw\n"),
        ([{"type": "wait", "seconds": 1}], "/tmp/macos.ipsw"),
    ],
)
def test_validate_jeballtofile_rejects_invalid_blueprints(
    steps: list[dict[str, object]],
    source: str | None,
) -> None:
    """Blueprint structure, fields, source, and lifecycle fail locally."""
    with pytest.raises(typer.BadParameter):
        validate_jeballtofile("dev", steps, source=source)


@pytest.mark.parametrize(
    ("base_url", "advertised", "expected"),
    [
        ("http://agent.example.com:8011/v1", "127.0.0.1", "agent.example.com"),
        ("http://10.0.0.8:8011/v1", "localhost", "10.0.0.8"),
        ("http://agent.example.com:8011/v1", "192.168.1.20", "192.168.1.20"),
        ("http://[2001:db8::10]:8011/v1", "::1", "2001:db8::10"),
    ],
)
def test_forwarding_host_builds_remote_connection_targets(
    base_url: str,
    advertised: str,
    expected: str,
) -> None:
    """Loopback Agent responses are replaced only for display connections."""
    assert forwarding_host(base_url, advertised) == expected


def test_url_host_brackets_ipv6_only() -> None:
    """VNC URLs remain valid for IPv4, DNS, and IPv6 hosts."""
    assert url_host("agent.example.com") == "agent.example.com"
    assert url_host("2001:db8::10") == "[2001:db8::10]"
    assert url_host("[2001:db8::10]") == "[2001:db8::10]"
