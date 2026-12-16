"""VM VNC forwarding commands."""

from __future__ import annotations

from typing import Annotated

import typer

from jeballto_cli._context import CliContext, require_context
from jeballto_cli.references import resolve_vm_id
from jeballto_cli.render import render_output
from jeballto_cli.ui import forwarding_host, url_host, warn_forwarding_exposure

app = typer.Typer(no_args_is_help=True, rich_markup_mode="rich")


@app.command()
def info(
    ctx: typer.Context,
    vm: Annotated[str, typer.Argument(help="VM name or ID.")],
) -> None:
    """Show VNC host and port."""
    context = require_context(ctx)
    vm_id = resolve_vm_id(context, vm)
    data = context.client.vnc_info(vm_id)
    if context.human_output and isinstance(data, dict):
        _print_vnc_info(context, data, title="VNC")
        return
    render_output(context.console, data, output_format=context.settings.output, title="VNC Info")


@app.command()
def enable(
    ctx: typer.Context,
    vm: Annotated[str, typer.Argument(help="VM name or ID.")],
) -> None:
    """Turn on VNC access."""
    context = require_context(ctx)
    vm_id = resolve_vm_id(context, vm)
    data = context.client.vnc_enable(vm_id)
    if context.human_output and isinstance(data, dict):
        _print_vnc_info(context, data, title="VNC enabled")
        warn_forwarding_exposure(context, "VNC", data.get("port"))
        return
    render_output(context.console, data, output_format=context.settings.output, title="VNC Enabled")
    if isinstance(data, dict):
        warn_forwarding_exposure(context, "VNC", data.get("port"))


@app.command()
def disable(
    ctx: typer.Context,
    vm: Annotated[str, typer.Argument(help="VM name or ID.")],
) -> None:
    """Turn off VNC access."""
    context = require_context(ctx)
    vm_id = resolve_vm_id(context, vm)
    data = context.client.vnc_disable(vm_id)
    if context.human_output and isinstance(data, dict):
        status = data.get("status") or "disabled"
        context.console.print(f"VNC: {status}", highlight=False)
        return
    render_output(
        context.console,
        data,
        output_format=context.settings.output,
        title="VNC Disabled",
    )


def _print_vnc_info(context: CliContext, data: dict[str, object], *, title: str) -> None:
    status = data.get("status") or "unknown"
    host = forwarding_host(context.settings.base_url, data.get("host"))
    port = data.get("port")
    context.console.print(f"{title}: {status}", highlight=False)
    if host and port:
        context.console.print(
            f"connect: vnc://{url_host(host)}:{port}",
            highlight=False,
            markup=False,
        )
