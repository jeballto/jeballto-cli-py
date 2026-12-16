"""VM macOS installation commands."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from jeballto_cli._context import CliContext, require_context
from jeballto_cli.polling import start_request, watch_status
from jeballto_cli.references import resolve_vm_id
from jeballto_cli.render import render_output
from jeballto_cli.ui import format_progress, print_summary
from jeballto_cli.validation import require_int_range, validate_ipsw_source

app = typer.Typer(no_args_is_help=True, rich_markup_mode="rich")

INSTALL_TERMINAL_STATES = frozenset(
    {"not_started", "completed", "failed", "cancelled", "interrupted"}
)
DEFAULT_INSTALL_WAIT_TIMEOUT = 9_000


@app.command()
def start(
    ctx: typer.Context,
    vm: Annotated[str, typer.Argument(help="VM name or ID.")],
    source: Annotated[
        str | None,
        typer.Option(
            "--ipsw",
            "--source",
            help="Install from this IPSW path or HTTPS URL. Omit to download from Apple.",
        ),
    ] = None,
    wait: Annotated[
        bool,
        typer.Option(
            "--wait/--detach",
            help="Wait for installation, or return immediately after it starts.",
        ),
    ] = True,
    wait_timeout: Annotated[
        int,
        typer.Option(
            "--wait-timeout",
            help="Stop watching after this many seconds. Installation keeps running.",
        ),
    ] = DEFAULT_INSTALL_WAIT_TIMEOUT,
) -> None:
    """Install macOS in a VM."""
    context = require_context(ctx)
    source = validate_ipsw_source(source, name="--ipsw")
    wait_timeout = (
        require_int_range(wait_timeout, name="--wait-timeout", minimum=1, maximum=604800)
        or wait_timeout
    )
    vm_id = resolve_vm_id(context, vm)
    initial = start_request(
        lambda: context.client.install(vm_id, source=source),
        recovery=["vm", "install", "status", vm_id],
    )

    if not wait:
        _render_install_status(context, initial, title="Install Started")
        return

    result = _wait_for_install(
        context,
        vm_id,
        vm,
        wait_timeout=wait_timeout,
        initial=initial if isinstance(initial, dict) else None,
    )
    _render_install_status(context, result, title="Install Result")
    if result.get("status") != "completed":
        raise typer.Exit(code=1)


@app.command()
def status(
    ctx: typer.Context,
    vm: Annotated[str, typer.Argument(help="VM name or ID.")],
) -> None:
    """Show a snapshot of macOS installation progress."""
    context = require_context(ctx)
    vm_id = resolve_vm_id(context, vm)
    data = context.client.install_status(vm_id)
    _render_install_status(context, data, title="Install Status")


@app.command("wait")
def wait_for_install(
    ctx: typer.Context,
    vm: Annotated[str, typer.Argument(help="VM name or ID.")],
    wait_timeout: Annotated[
        int,
        typer.Option(
            "--wait-timeout",
            help="Stop watching after this many seconds. Installation keeps running.",
        ),
    ] = DEFAULT_INSTALL_WAIT_TIMEOUT,
) -> None:
    """Watch macOS installation until it finishes."""
    context = require_context(ctx)
    wait_timeout = (
        require_int_range(wait_timeout, name="--wait-timeout", minimum=1, maximum=604800)
        or wait_timeout
    )
    vm_id = resolve_vm_id(context, vm)

    result = _wait_for_install(context, vm_id, vm, wait_timeout=wait_timeout)
    _render_install_status(context, result, title="Install Result")
    if result.get("status") != "completed":
        raise typer.Exit(code=1)


def _wait_for_install(
    context: CliContext,
    vm_id: str,
    vm_ref: str,
    *,
    wait_timeout: int,
    initial: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Watch installation with TTY-safe progress and a resumable interrupt."""
    return watch_status(
        context,
        f"/vms/{vm_id}/install/status",
        label=f"macOS installation for {vm_ref}",
        resume=["vm", "install", "wait", vm_id],
        terminal_statuses=INSTALL_TERMINAL_STATES,
        timeout=wait_timeout,
        initial=initial,
    )


def _render_install_status(context: CliContext, data: object, *, title: str) -> None:
    """Render installation status with useful phase and transfer details."""
    if context.human_output and isinstance(data, dict):
        status_value = data.get("status") or "unknown"
        progress_text = format_progress(data.get("progress"))
        summary = f"{title}: {status_value}"
        if progress_text and status_value not in INSTALL_TERMINAL_STATES:
            summary = f"{summary} ({progress_text})"
        print_summary(
            context,
            summary,
            (
                ("phase", data.get("phase") if data.get("phase") != status_value else None),
                ("message", data.get("message") if status_value != "completed" else None),
                ("error", data.get("error")),
            ),
        )
        return

    render_output(
        context.console,
        data,
        output_format=context.settings.output,
        title=title,
    )
