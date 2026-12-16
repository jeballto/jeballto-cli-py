"""Shared polling for asynchronous agent operations."""

from __future__ import annotations

import asyncio
import shlex
from asyncio import sleep
from collections.abc import Awaitable, Callable, Collection
from contextlib import nullcontext
from typing import Any, TypeVar

import typer
from rich.console import Group
from rich.live import Live
from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
from rich.text import Text

from jeballto_cli._context import CliContext
from jeballto_cli.errors import CLIError
from jeballto_cli.render import render_output
from jeballto_cli.ui import progress_percent

StatusPayload = dict[str, Any]
T = TypeVar("T")


def start_request(action: Callable[[], T], *, recovery: list[str]) -> T:
    """Keep an interrupted submission from being mistaken for cancellation."""
    try:
        return action()
    except KeyboardInterrupt:
        command = shlex.join(["jeballto", *recovery])
        raise CLIError(
            "Request interrupted. The agent may have started the operation.",
            hint=f"Inspect its status before retrying: {command}",
            exit_code=130,
        ) from None


async def poll_status(
    fetch: Callable[[], Awaitable[object]],
    *,
    operation: str,
    terminal_statuses: Collection[str],
    interval: float = 2.0,
    on_update: Callable[[StatusPayload], None] | None = None,
    initial: StatusPayload | None = None,
) -> StatusPayload:
    """Poll a status endpoint until it reaches a terminal state."""
    previous_snapshot: tuple[object, ...] | None = None

    while True:
        had_initial = initial is not None
        payload = initial if initial is not None else await fetch()
        initial = None
        if not isinstance(payload, dict):
            raise CLIError(
                f"The agent returned an invalid {operation} status response.",
                hint="Rerun with --debug and inspect the agent logs.",
            )

        status = payload.get("status")
        if not isinstance(status, str) or not status:
            raise CLIError(
                f"The agent returned {operation} status without a status field.",
                hint="Rerun with --debug and inspect the agent logs.",
            )

        snapshot = (
            status,
            payload.get("progress"),
            payload.get("stage"),
            payload.get("stageProgress"),
            payload.get("phaseProgress"),
            payload.get("bytesCompleted"),
            payload.get("bytesDownloaded"),
            payload.get("chunksCompleted"),
            payload.get("currentStep"),
            payload.get("totalSteps"),
            payload.get("message"),
        )
        if on_update is not None and snapshot != previous_snapshot:
            on_update(payload)
        previous_snapshot = snapshot

        if status in terminal_statuses:
            return payload
        if not had_initial:
            await sleep(interval)


def watch_status(
    context: CliContext,
    path: str,
    *,
    label: str,
    resume: list[str],
    terminal_statuses: Collection[str],
    timeout: float | None,
    fallback_path: str | None = None,
    initial: StatusPayload | None = None,
    measure: Callable[[StatusPayload], float | None] | None = None,
) -> StatusPayload:
    """Watch agent work with one bounded display and consistent recovery guidance."""
    command = shlex.join(["jeballto", *resume])
    headline = Text(label, overflow="ellipsis", no_wrap=True)
    progress = Progress(
        BarColumn(bar_width=None),
        TextColumn("{task.fields[value]}", markup=False),
        TimeElapsedColumn(),
        console=context.error_console,
        expand=True,
        auto_refresh=False,
    )
    task = progress.add_task(label, total=None, value="working")
    announced = False

    display = Live(
        Group(headline, progress),
        console=context.error_console,
        transient=True,
        refresh_per_second=4,
    )
    with display if context.progress_enabled else nullcontext():

        def on_update(payload: StatusPayload) -> None:
            nonlocal announced
            status = str(payload.get("status") or "unknown")
            if status in terminal_statuses:
                return
            phase = payload.get("stage") or payload.get("phase") or status
            if context.progress_enabled:
                headline.plain = f"{label}: {phase}"
                percent = measure(payload) if measure else progress_percent(payload.get("progress"))
                progress.update(
                    task,
                    total=100 if percent is not None else None,
                    completed=percent or 0,
                    value=f"{percent:.0f}%" if percent is not None else "working",
                )
                display.update(Group(headline, progress), refresh=True)
            elif context.is_human and not announced:
                context.error_console.print(f"Watching {label}...", markup=False, highlight=False)
                announced = True

        async def wait() -> StatusPayload:
            async with asyncio.timeout(timeout) as budget:
                async with context.client.status_reader(path, fallback_path=fallback_path) as fetch:
                    result = await poll_status(
                        fetch,
                        operation=label,
                        terminal_statuses=terminal_statuses,
                        interval=3.0,
                        initial=initial,
                        on_update=on_update if context.is_human else None,
                    )
                deadline = budget.when()
                if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError
                return result

        try:
            return asyncio.run(wait())
        except TimeoutError as exc:
            if timeout is None:
                raise
            raise CLIError(
                f"Timed out while waiting for {label} after {timeout:g} seconds.",
                hint=f"Resume watching: {command}",
            ) from exc
        except KeyboardInterrupt:
            if context.progress_enabled:
                display.stop()
            message = "Stopped watching. Work may still be running on the agent."
            if context.is_human:
                context.error_console.print(message, markup=False, highlight=False)
                context.error_console.print(f"Resume: {command}", markup=False, highlight=False)
            else:
                render_output(
                    context.error_console,
                    {"status": "watch_stopped", "message": message, "resume": command},
                    output_format=context.settings.output,
                )
            raise typer.Exit(code=130) from None
        except CLIError as exc:
            raise CLIError(exc.message, hint=f"Resume watching: {command}") from exc
