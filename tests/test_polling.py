"""Behavioral coverage for the shared operation watcher."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
import typer
from rich.console import Console

from jeballto_cli._context import CliContext
from jeballto_cli.client import JeballtoClient
from jeballto_cli.errors import CLIError
from jeballto_cli.polling import watch_status
from jeballto_cli.settings import OutputFormat, Settings, TokenSource
from tests.conftest import IMAGE_RESPONSE, JEBALLTOFILE_RESPONSE, VM_RESPONSE


def context_for(output: OutputFormat = OutputFormat.HUMAN, *, terminal: bool = False) -> CliContext:
    settings = Settings(
        base_url="http://test/v1",
        token=None,
        token_source=TokenSource.NONE,
        request_timeout=None,
        insecure=False,
        output=output,
        config_file=Path("unused"),
        details=False,
        no_input=True,
        debug=False,
    )
    return CliContext(
        settings=settings,
        console=Console(file=StringIO(), width=80),
        error_console=Console(
            file=StringIO(),
            width=40,
            force_terminal=terminal,
            force_interactive=terminal,
        ),
    )


def watch(
    context: CliContext, fetch: Any, *, resume: list[str] | None = None, **kwargs: Any
) -> dict[str, Any]:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=fetch())

    with JeballtoClient(context.settings, transport=httpx.MockTransport(handle)) as client:
        context._client = client
        return watch_status(
            context,
            "/images/pull/operations/operation-1",
            label="image pull",
            resume=resume or ["image", "operation", "wait", "operation-1"],
            terminal_statuses={"completed", "failed", "cancelled"},
            timeout=10,
            **kwargs,
        )


def test_redirected_progress_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jeballto_cli.polling.sleep", AsyncMock())
    context = context_for()
    values = iter(
        [{"status": "running", "progress": n / 100} for n in range(20)] + [{"status": "completed"}]
    )
    assert watch(context, lambda: next(values))["status"] == "completed"
    assert context.error_console.file.getvalue() == "Watching image pull...\n"
    assert context.console.file.getvalue() == ""


def test_completed_initial_response_is_not_polled() -> None:
    context = context_for()
    result = watch(
        context,
        lambda: pytest.fail("terminal response was fetched again"),
        initial={"status": "completed"},
    )
    assert result["status"] == "completed"
    assert context.error_console.file.getvalue() == ""


@pytest.mark.parametrize("terminal", ["completed", "failed", "cancelled"])
def test_terminal_payload_is_preserved(terminal: str) -> None:
    payload = {"status": terminal, "error": "agent detail", "operationId": "op"}
    assert watch(context_for(OutputFormat.JSON), lambda: payload) == payload


@pytest.mark.parametrize("output", [OutputFormat.HUMAN, OutputFormat.JSON])
def test_interrupt_explains_continuation_and_never_cancels(output: OutputFormat) -> None:
    context = context_for(output)

    def fetch() -> object:
        raise KeyboardInterrupt

    with pytest.raises(typer.Exit) as error:
        watch(context, fetch)
    assert error.value.exit_code == 130
    text = context.error_console.file.getvalue()
    if output == OutputFormat.JSON:
        payload = json.loads(text)
        assert payload["status"] == "watch_stopped"
        assert payload["resume"] == "jeballto image operation wait operation-1"
    assert "may still be running" in " ".join(text.split())
    assert context.console.file.getvalue() == ""


@pytest.mark.parametrize("stall", ["request", "interval", "fallback"])
def test_wait_budget_covers_status_io_and_delay(stall: str) -> None:
    requests: list[str] = []
    request_cancelled = False

    async def handle(request: httpx.Request) -> httpx.Response:
        nonlocal request_cancelled
        requests.append(request.url.path)
        assert request.method == "GET"
        if stall == "interval":
            return httpx.Response(200, json={"status": "running"})
        if stall == "fallback" and "/pull/" in request.url.path:
            return httpx.Response(404)
        try:
            await asyncio.sleep(1)
        except asyncio.CancelledError:
            request_cancelled = True
            raise
        return httpx.Response(200, json={"status": "completed"})

    context = context_for(OutputFormat.JSON)
    with (
        JeballtoClient(context.settings, transport=httpx.MockTransport(handle)) as client,
        pytest.raises(CLIError) as error,
    ):
        context._client = client
        watch_status(
            context,
            "/images/pull/operations/operation-1",
            fallback_path="/images/push/operations/operation-1",
            label="image transfer",
            resume=["image", "operation", "wait", "operation-1"],
            terminal_statuses={"completed"},
            timeout=0.1,
        )
    assert "Timed out" in error.value.message
    assert "jeballto image operation wait operation-1" in str(error.value.hint)
    assert len(requests) == (2 if stall == "fallback" else 1)
    assert request_cancelled is (stall != "interval")


def test_machine_watch_is_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jeballto_cli.polling.sleep", AsyncMock())
    context = context_for(OutputFormat.JSON)
    values = iter([{"status": "running"}, {"status": "completed"}])
    watch(context, lambda: next(values))
    assert context.error_console.file.getvalue() == ""


def test_interrupted_submission_has_status_recovery() -> None:
    from jeballto_cli.polling import start_request

    def submit() -> object:
        raise KeyboardInterrupt

    with pytest.raises(CLIError) as error:
        start_request(submit, recovery=["vm", "install", "status", "Dev VM"])
    assert error.value.exit_code == 130
    assert "may have started" in error.value.message
    assert "'Dev VM'" in str(error.value.hint)


def test_dumb_terminal_uses_quiet_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setattr("jeballto_cli.polling.sleep", AsyncMock())
    context = context_for(terminal=True)
    values = iter([{"status": "running"}, {"status": "completed"}])
    watch(context, lambda: next(values))
    assert not context.progress_enabled
    assert "Watching image pull..." in context.error_console.file.getvalue()


def test_resume_command_quotes_names() -> None:
    context = context_for(OutputFormat.JSON)

    def fetch() -> object:
        raise KeyboardInterrupt

    with pytest.raises(typer.Exit):
        watch(context, fetch, resume=["vm", "install", "status", "Dev VM"])
    assert "'Dev VM'" in json.loads(context.error_console.file.getvalue())["resume"]


def test_tty_handles_unknown_progress_and_long_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr("jeballto_cli.polling.sleep", AsyncMock())
    context = context_for(terminal=True)
    context.settings = replace(context.settings, details=True)
    values = iter(
        [
            {"status": "running", "stage": "x" * 200},
            {"status": "running", "progress": 0.5},
            {"status": "completed"},
        ]
    )
    watch(context, lambda: next(values))
    text = context.error_console.file.getvalue()
    assert "working" in text
    assert "50%" in text
    assert context.console.file.getvalue() == ""


@pytest.mark.parametrize("output", ["human", "json"])
@pytest.mark.parametrize(
    ("command", "resume"),
    [
        (["image", "pull", IMAGE_RESPONSE["reference"]], "image operation wait"),
        (
            ["image", "push", IMAGE_RESPONSE["reference"], "--vm", VM_RESPONSE["id"]],
            "image operation wait",
        ),
        (
            ["vm", "install", "wait", VM_RESPONSE["id"]],
            "vm install wait",
        ),
        (["run", "wait", JEBALLTOFILE_RESPONSE["id"]], "run wait"),
    ],
)
def test_all_workflows_interrupt_consistently(
    invoke: Any,
    monkeypatch: pytest.MonkeyPatch,
    output: str,
    command: list[str],
    resume: str,
) -> None:
    async def interrupt(*_args: Any, **_kwargs: Any) -> httpx.Response:
        raise KeyboardInterrupt

    def unexpected_cancel(*_args: Any, **_kwargs: Any) -> object:
        pytest.fail("Ctrl+C must not cancel agent work")

    monkeypatch.setattr(httpx.AsyncClient, "get", interrupt)
    monkeypatch.setattr(JeballtoClient, "cancel_image_operation", unexpected_cancel)
    monkeypatch.setattr(JeballtoClient, "cancel_jeballtofile", unexpected_cancel)
    result = invoke(["--output", output, *command])
    assert result.exit_code == 130
    assert result.stdout == ""
    assert resume in result.stderr
    if output == "json":
        assert json.loads(result.stderr)["status"] == "watch_stopped"
