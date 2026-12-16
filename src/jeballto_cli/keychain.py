"""macOS Keychain storage for CLI API tokens."""

from __future__ import annotations

import subprocess
from urllib.parse import urlsplit, urlunsplit

KEYCHAIN_SERVICE = "com.jeballto.cli.api"
SECURITY = "/usr/bin/security"
ITEM_NOT_FOUND = 44  # errSecItemNotFound (-25300) as a security(1) exit code
INTERACTION_NOT_ALLOWED = 36  # errSecInteractionNotAllowed (-25308)


class KeychainError(Exception):
    """macOS Keychain command failure."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        self.hint = hint
        super().__init__(message)


def _token_accounts(base_url: str) -> tuple[str, ...]:
    url = urlsplit(base_url)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1"}:
        return (base_url,)

    port = f":{url.port}" if url.port is not None else ""
    canonical = urlunsplit(url._replace(netloc=f"localhost{port}"))
    ipv4 = urlunsplit(url._replace(netloc=f"127.0.0.1{port}"))
    return tuple(dict.fromkeys((canonical, base_url, ipv4)))


def _run_security(
    args: list[str], *, operation: str, command: str | None = None, timeout: int = 5
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [SECURITY, *args],
            input=command,
            stdin=subprocess.DEVNULL if command is None else None,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            start_new_session=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise KeychainError(
            f"Timed out while trying to {operation} the API token in macOS Keychain.",
            hint="Unlock your login Keychain and check for a macOS access dialog, then retry.",
        ) from exc
    except OSError as exc:
        raise KeychainError(
            "The macOS Keychain command is unavailable.",
            hint="Use JEBALLTO_TOKEN to authenticate without macOS Keychain.",
        ) from exc


def _check_result(
    result: subprocess.CompletedProcess[str], operation: str, *, secret: str | None = None
) -> None:
    if result.returncode == 0:
        return
    if result.returncode == INTERACTION_NOT_ALLOWED:
        raise KeychainError(
            f"macOS Keychain is locked or requires approval to {operation} the API token.",
            hint="Unlock your login Keychain and retry, or use JEBALLTO_TOKEN for automation.",
        )
    message = result.stderr.strip()
    if secret:
        message = message.replace(secret, "<redacted>")
    detail = message or f"security exited with code {result.returncode}."
    raise KeychainError(f"Could not {operation} the API token in macOS Keychain. {detail}")


def load_token(base_url: str) -> str | None:
    """Load a saved token, returning none only when it is absent."""
    for account in _token_accounts(base_url):
        result = _run_security(
            ["find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
            operation="read",
        )
        if result.returncode == ITEM_NOT_FOUND:
            continue
        _check_result(result, "read")
        try:
            return validate_token(result.stdout.rstrip("\r\n"))
        except ValueError as exc:
            raise KeychainError(
                "The saved API token in macOS Keychain is invalid.",
                hint="Copy the current token from the agent and run 'jeballto auth login'.",
            ) from exc
    return None


def _quote_security_arg(value: str) -> str:
    # security -i parses one command per line and uses backslashes inside double quotes.
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def save_token(base_url: str, token: str) -> None:
    """Store a token through security's stdin, keeping its existing Keychain identity."""
    account = _token_accounts(base_url)[0]
    if any(character in account for character in "\r\n\0"):
        raise KeychainError("The agent URL contains an invalid Keychain account character.")
    secret = validate_token(token).encode("ascii").hex()
    label = _quote_security_arg(f"Jeballto CLI token for {account}")
    command = (
        f"add-generic-password -U -s {KEYCHAIN_SERVICE} -a {_quote_security_arg(account)} "
        f"-l {label} -X {secret}\n"
    )
    if len(command.encode("utf-8")) >= 4096:
        raise KeychainError("The agent URL is too long to save its token in macOS Keychain.")
    result = _run_security(["-q", "-i"], operation="save", command=command, timeout=10)
    _check_result(result, "save", secret=secret)


def delete_token(base_url: str) -> bool:
    """Delete saved credentials for the agent, including older loopback entries."""
    deleted = False
    # Remove legacy aliases first so a failed deletion leaves the active credential usable.
    for account in reversed(_token_accounts(base_url)):
        result = _run_security(
            ["delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account],
            operation="delete",
            timeout=10,
        )
        if result.returncode == ITEM_NOT_FOUND:
            continue
        _check_result(result, "delete")
        deleted = True
    return deleted


def validate_token(token: str) -> str:
    """Apply the same basic token constraints as the Jeballto agent."""
    if not 32 <= len(token.encode("utf-8")) <= 512:
        raise ValueError("API tokens must contain 32 to 512 printable ASCII characters")
    if any(not 0x21 <= ord(character) <= 0x7E for character in token):
        raise ValueError("API tokens must contain only printable ASCII without spaces")
    return token
