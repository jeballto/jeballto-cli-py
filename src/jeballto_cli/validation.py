"""Small validation helpers for friendly CLI errors."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from urllib.parse import unquote, urlsplit

import regex
import typer

MAX_COMMAND_BYTES = 65_536
MAX_PASSWORD_BYTES = 16_384
MAX_IPSW_SOURCE_BYTES = 8_192
MAX_IPSW_PATH_BYTES = 4_096
MAX_KEYSTROKE_SEQUENCES = 1_000
MAX_KEYSTROKE_CHARACTERS = 10_000
_SSH_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}$")
_REGISTRY_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_VM_NAME_PATTERN = regex.compile(r"[\p{L}\p{M}\p{N}_. -]+")
_GRAPHEME_PATTERN = regex.compile(r"\X")


def require_int_range(
    value: int | None,
    *,
    name: str,
    minimum: int,
    maximum: int | None = None,
) -> int | None:
    """Validate an optional integer range without cluttering help output."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise typer.BadParameter(f"{name} must be an integer.", param_hint=name)
    if value < minimum:
        raise typer.BadParameter(f"{name} must be {minimum} or greater.", param_hint=name)
    if maximum is not None and value > maximum:
        raise typer.BadParameter(
            f"{name} must be {maximum} or less.",
            param_hint=name,
        )
    return value


def validate_vm_name(value: str, *, name: str = "VM name") -> str:
    """Validate a VM name using the agent's public contract."""
    # Swift String.count measures extended grapheme clusters, not code points.
    if not value or len(_GRAPHEME_PATTERN.findall(value)) > 100 or value != value.strip(" "):
        raise typer.BadParameter(
            f"{name} must contain 1-100 characters without leading or trailing spaces.",
            param_hint=name,
        )
    if _VM_NAME_PATTERN.fullmatch(value) is None:
        raise typer.BadParameter(
            f"{name} may contain letters, numbers, hyphens, underscores, spaces, and dots.",
            param_hint=name,
        )
    return value


def validate_ssh_username(value: str, *, name: str = "--user") -> str:
    """Validate an SSH username before sending a command."""
    if _SSH_USERNAME_PATTERN.fullmatch(value) is None:
        raise typer.BadParameter(
            f"{name} must contain 1-255 ASCII letters, numbers, dots, hyphens, or "
            "underscores, and must start with a letter, number, or underscore.",
            param_hint=name,
        )
    return value


def validate_command(value: str, *, name: str = "command") -> str:
    """Validate a guest command's required content and byte budget."""
    if not value:
        raise typer.BadParameter(f"{name} must not be empty.", param_hint=name)
    byte_count = len(value.encode("utf-8"))
    if byte_count > MAX_COMMAND_BYTES:
        raise typer.BadParameter(
            f"{name} is {byte_count} UTF-8 bytes; maximum is {MAX_COMMAND_BYTES}.",
            param_hint=name,
        )
    return value


def validate_password(value: str, *, name: str) -> str:
    """Validate a secret accepted by SSH and Jeballtofile execution."""
    byte_count = len(value.encode("utf-8"))
    if byte_count > MAX_PASSWORD_BYTES:
        raise typer.BadParameter(
            f"{name} is {byte_count} UTF-8 bytes; maximum is {MAX_PASSWORD_BYTES}.",
            param_hint=name,
        )
    if any(character in value for character in ("\0", "\r", "\n")):
        raise typer.BadParameter(
            f"{name} must not contain NUL, carriage return, or newline characters.",
            param_hint=name,
        )
    return value


def validate_keystrokes(
    values: Sequence[str],
    *,
    name: str = "keys",
) -> Sequence[str]:
    """Validate keystroke sequence and aggregate limits."""
    if not values:
        raise typer.BadParameter(f"{name} must not be empty.", param_hint=name)
    if len(values) > MAX_KEYSTROKE_SEQUENCES:
        raise typer.BadParameter(
            f"{name} can contain at most {MAX_KEYSTROKE_SEQUENCES} sequences.",
            param_hint=name,
        )
    total = 0
    for index, value in enumerate(values, start=1):
        if not isinstance(value, str):
            raise typer.BadParameter(
                f"{name} item {index} must be a string.",
                param_hint=name,
            )
        length = len(value)
        if length > MAX_KEYSTROKE_CHARACTERS:
            raise typer.BadParameter(
                f"{name} item {index} exceeds {MAX_KEYSTROKE_CHARACTERS} characters.",
                param_hint=name,
            )
        total += length
        if total > MAX_KEYSTROKE_CHARACTERS:
            raise typer.BadParameter(
                f"{name} exceeds {MAX_KEYSTROKE_CHARACTERS} total characters.",
                param_hint=name,
            )
    return values


def validate_registry_host(value: str, *, name: str = "registry") -> str:
    """Validate a lowercase registry hostname with an optional port."""
    if not value or len(value.encode("ascii", errors="ignore")) != len(value):
        raise _registry_error(name)
    if value.count(":") > 1:
        raise _registry_error(name)

    host = value
    if ":" in value:
        host, raw_port = value.rsplit(":", 1)
        if not raw_port.isdigit():
            raise _registry_error(name)
        normalized_port = raw_port.lstrip("0")
        if len(normalized_port) > 5 or not normalized_port or int(normalized_port) > 65_535:
            raise _registry_error(name)

    if len(host) > 253 or not host:
        raise _registry_error(name)
    labels = host.split(".")
    if any(_REGISTRY_LABEL_PATTERN.fullmatch(label) is None for label in labels):
        raise _registry_error(name)
    return value


def validate_registry_username(value: str, *, name: str = "--username") -> str:
    """Validate registry username limits without logging its value."""
    if not value:
        raise typer.BadParameter(f"{name} must not be empty.", param_hint=name)
    byte_count = len(value.encode("utf-8"))
    if byte_count > 1_024:
        raise typer.BadParameter(
            f"{name} is {byte_count} UTF-8 bytes; maximum is 1024.",
            param_hint=name,
        )
    if _contains_control_characters(value):
        raise typer.BadParameter(
            f"{name} must not contain control characters.",
            param_hint=name,
        )
    return value


def validate_registry_password(value: str, *, name: str = "password") -> str:
    """Validate registry password limits without exposing the secret."""
    if not value:
        raise typer.BadParameter(f"{name} must not be empty.", param_hint=name)
    return validate_password(value, name=name)


def validate_ipsw_source(value: str | None, *, name: str = "--source") -> str | None:
    """Validate an IPSW HTTPS URL, file URL, or absolute local path."""
    if value is None:
        return None
    if not value:
        raise typer.BadParameter(
            f"{name} must not be empty. Omit it to download the latest macOS.",
            param_hint=name,
        )
    byte_count = len(value.encode("utf-8"))
    if byte_count > MAX_IPSW_SOURCE_BYTES:
        raise typer.BadParameter(
            f"{name} is {byte_count} UTF-8 bytes; maximum is {MAX_IPSW_SOURCE_BYTES}.",
            param_hint=name,
        )
    if _contains_control_characters(value):
        raise typer.BadParameter(
            f"{name} must not contain control characters.",
            param_hint=name,
        )

    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as exc:
        raise typer.BadParameter(f"{name} is malformed: {exc}", param_hint=name) from exc

    scheme = parsed.scheme.casefold()
    if scheme == "http":
        raise typer.BadParameter(
            f"{name} does not allow HTTP. Use HTTPS or an absolute local path.",
            param_hint=name,
        )
    if scheme == "https":
        if not parsed.hostname:
            raise typer.BadParameter(
                f"{name} HTTPS URL must include a host.",
                param_hint=name,
            )
        if parsed.port is not None and not 1 <= parsed.port <= 65_535:
            raise typer.BadParameter(
                f"{name} HTTPS URL contains an invalid port.",
                param_hint=name,
            )
        if parsed.username is not None or parsed.password is not None:
            raise typer.BadParameter(
                f"{name} HTTPS URL must not contain embedded credentials.",
                param_hint=name,
            )
        if parsed.fragment:
            raise typer.BadParameter(
                f"{name} HTTPS URL must not contain a fragment.",
                param_hint=name,
            )
        return value
    if scheme == "file":
        if not value.casefold().startswith("file://"):
            raise typer.BadParameter(
                f"{name} file URL must use the file:// form.",
                param_hint=name,
            )
        if (
            parsed.username is not None
            or parsed.password is not None
            or parsed.port is not None
            or parsed.query
            or parsed.fragment
        ):
            raise typer.BadParameter(
                f"{name} file URL must not contain credentials, a port, query, or fragment.",
                param_hint=name,
            )
        if parsed.hostname and parsed.hostname.casefold() != "localhost":
            raise typer.BadParameter(
                f"{name} file URL host must be empty or localhost.",
                param_hint=name,
            )
        _validate_local_ipsw_path(unquote(parsed.path), name=name)
        return value
    if scheme:
        raise typer.BadParameter(
            f"{name} uses unsupported URL scheme '{scheme}'.",
            param_hint=name,
        )

    _validate_local_ipsw_path(value, name=name)
    return value


def _validate_local_ipsw_path(value: str, *, name: str) -> None:
    if not value.startswith("/"):
        raise typer.BadParameter(
            f"{name} local path must be absolute.",
            param_hint=name,
        )
    byte_count = len(value.encode("utf-8"))
    if byte_count > MAX_IPSW_PATH_BYTES:
        raise typer.BadParameter(
            f"{name} local path is {byte_count} UTF-8 bytes; maximum is {MAX_IPSW_PATH_BYTES}.",
            param_hint=name,
        )
    if _contains_control_characters(value):
        raise typer.BadParameter(
            f"{name} local path must not contain control characters.",
            param_hint=name,
        )


def _contains_control_characters(value: str) -> bool:
    return any(unicodedata.category(character) == "Cc" for character in value)


def _registry_error(name: str) -> typer.BadParameter:
    return typer.BadParameter(
        f"{name} must be a lowercase hostname with an optional port from 1 to 65535.",
        param_hint=name,
    )
