"""Tests for Jeballtofile run commands."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from jeballto_cli.cli import app
from tests.conftest import JEBALLTOFILE_RESPONSE, patch_httpx_transport

EXECUTION_ID = JEBALLTOFILE_RESPONSE["id"]
STEPS = '[{"type":"install"},{"type":"start"},{"type":"execute","command":"echo hello"}]'


@pytest.mark.parametrize("input_mode", ["inline", "json", "yaml"])
def test_run_preserves_nullable_steps_and_unicode_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, input_mode: str
) -> None:
    """Inline and file blueprints pass nulls and valid Unicode names unchanged."""
    name = "e\u0301" * 100
    steps = [{"type": "install", "timeout": None}, {"type": "wait", "seconds": 1, "command": None}]
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        captured.append(json.loads(request.content))
        return httpx.Response(202, json=JEBALLTOFILE_RESPONSE)

    if input_mode == "inline":
        args = [name, "--steps", json.dumps(steps)]
    else:
        file_path = tmp_path / f"Jeballtofile.{input_mode}"
        # JSON is also valid YAML, exercising both file parsers with identical data.
        file_path.write_text(json.dumps({"name": name, "steps": steps}), encoding="utf-8")
        args = ["--file", str(file_path)]
    result = _invoke_with_handler(monkeypatch, ["run", "start", *args, "--detach"], handler)
    assert result.exit_code == 0, result.output
    assert len(captured) == 1
    assert captured[0]["name"] == name
    assert captured[0]["steps"] == steps


def test_run_help_explains_execution_and_new_vm(invoke: Any) -> None:
    group = invoke(["run", "--help"])
    assert group.exit_code == 0
    assert "manage their executions" in group.stdout
    assert "submit" not in group.stdout
    start = invoke(["run", "start", "--help"])
    assert start.exit_code == 0
    assert "VM_NAME" in start.stdout
    assert "Create a new VM" in start.stdout


@pytest.mark.parametrize("command", ["get", "wait", "cancel", "delete"])
def test_run_commands_use_run_id_in_help(invoke: Any, command: str) -> None:
    result = invoke(["run", command, "--help"])
    assert result.exit_code == 0
    assert "RUN_ID" in result.stdout
    assert "EXECUTION_ID" not in result.stdout
    assert "execution_id" not in result.stdout


def test_run_submit_is_removed(invoke: Any) -> None:
    result = invoke(["run", "submit", "--help"])
    assert result.exit_code == 2
    assert "No such command" in result.stderr


def test_run_start_waits_by_default(invoke: Any) -> None:
    """Start watches the run and prints its terminal payload by default."""
    result = invoke(["--output", "json", "run", "start", "my-vm", "--steps", STEPS])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["id"] == EXECUTION_ID
    assert payload["status"] == "completed"
    assert result.stderr == ""


def test_run_start_human_progress_uses_stderr(invoke: Any) -> None:
    """Human progress stays on stderr while the final result uses stdout."""
    result = invoke(["run", "start", "my-vm", "--steps", STEPS])

    assert result.exit_code == 0
    assert "Run Result" in result.stdout
    assert "completed" in result.stdout
    assert result.stderr == "Watching Jeballtofile run...\n"


def test_run_start_detach_returns_execution_id(invoke: Any) -> None:
    """Detached start returns the active run without polling."""
    result = invoke(["--output", "json", "run", "start", "my-vm", "--steps", STEPS, "--detach"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["id"] == EXECUTION_ID
    assert payload["status"] == "running"
    assert result.stderr == ""


def test_run_start_from_json_file(invoke: Any, tmp_path: Any) -> None:
    """Submit a JSON Jeballtofile."""
    file_path = tmp_path / "Jeballtofile.json"
    file_path.write_text(
        '{"name":"json-file-vm","steps":' + STEPS + "}",
        encoding="utf-8",
    )

    result = invoke(["--output", "json", "run", "start", "--file", str(file_path)])

    assert result.exit_code == 0
    assert json.loads(result.stdout)["status"] == "completed"


def test_run_start_from_yaml_file(invoke: Any, tmp_path: Any) -> None:
    """Submit a YAML Jeballtofile."""
    file_path = tmp_path / "Jeballtofile.yaml"
    file_path.write_text(
        (
            "name: yaml-file-vm\n"
            "steps:\n"
            "  - type: install\n"
            "  - type: start\n"
            "  - type: execute\n"
            '    command: "echo hello"\n'
        ),
        encoding="utf-8",
    )

    result = invoke(["--output", "json", "run", "start", "--file", str(file_path)])

    assert result.exit_code == 0
    assert json.loads(result.stdout)["status"] == "completed"


@pytest.mark.parametrize("suffix", ["json", "yaml"])
def test_run_file_preserves_integer_resources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
    suffix: str,
) -> None:
    """File resource sizes remain integer byte counts in the API request."""
    captured: list[dict[str, Any]] = []
    file_path = tmp_path / f"Jeballtofile.{suffix}"
    if suffix == "json":
        file_path.write_text(
            json.dumps(
                {
                    "name": "file-vm",
                    "resources": {
                        "cpuCount": 4,
                        "memorySize": 8589934592,
                        "diskSize": 68719476736,
                    },
                    "steps": [{"type": "install"}],
                }
            ),
            encoding="utf-8",
        )
    else:
        file_path.write_text(
            (
                "name: file-vm\n"
                "resources:\n"
                "  cpuCount: 4\n"
                "  memorySize: 8589934592\n"
                "  diskSize: 68719476736\n"
                "steps:\n"
                "  - type: install\n"
            ),
            encoding="utf-8",
        )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(202, json=JEBALLTOFILE_RESPONSE)

    result = _invoke_with_handler(
        monkeypatch,
        ["--output", "json", "run", "start", "--file", str(file_path), "--detach"],
        handler,
    )

    assert result.exit_code == 0
    assert captured[0]["resources"] == {
        "cpuCount": 4,
        "memorySize": 8589934592,
        "diskSize": 68719476736,
    }


def test_run_start_rejects_invalid_steps_json(invoke: Any) -> None:
    """Submit fails when --steps JSON is invalid."""
    result = invoke(["run", "start", "my-vm", "--steps", "{bad json}"])

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "Invalid steps JSON" in result.stderr


def test_run_start_requires_one_blueprint_source(invoke: Any, tmp_path: Any) -> None:
    """Start requires exactly one of inline steps and a file."""
    file_path = tmp_path / "Jeballtofile.json"
    file_path.write_text('{"name":"vm","steps":[{"type":"install"}]}', encoding="utf-8")

    missing = invoke(["run", "start", "my-vm"])
    both = invoke(
        [
            "run",
            "start",
            "my-vm",
            "--steps",
            '[{"type":"install"}]',
            "--file",
            str(file_path),
        ]
    )

    assert missing.exit_code != 0
    assert both.exit_code != 0
    assert "exactly one" in missing.stderr
    assert "exactly one" in both.stderr


def test_run_start_rejects_empty_steps(invoke: Any) -> None:
    """A blueprint must contain at least one step object."""
    empty = invoke(["run", "start", "my-vm", "--steps", "[]"])
    scalar = invoke(["run", "start", "my-vm", "--steps", '["start"]'])

    assert empty.exit_code != 0
    assert scalar.exit_code != 0
    assert "non-empty steps array" in empty.stderr
    assert "must be an object" in scalar.stderr


def test_run_start_explains_invalid_vm_lifecycle(invoke: Any) -> None:
    """Impossible step order fails locally with the expected and actual state."""
    result = invoke(["run", "start", "my-vm", "--steps", '[{"type":"start"}]'])

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "requires VM state stopped" in result.stderr
    assert "blueprint state is created" in result.stderr


def test_run_list_preserves_machine_envelope(invoke: Any) -> None:
    """Run list keeps executions and total in structured output."""
    result = invoke(["--output", "json", "run", "list"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["executions"][0]["id"] == EXECUTION_ID
    assert payload["total"] == 1


def test_run_get_uses_one_based_human_progress(invoke: Any) -> None:
    """Completed runs display all steps without exposing zero-based indexes."""
    result = invoke(["run", "get", EXECUTION_ID])

    assert result.exit_code == 0
    assert "completed (3/3)" in result.stdout
    assert "1. install" in result.stdout
    assert "2. start" in result.stdout
    assert "3. execute" in result.stdout


def test_run_wait(invoke: Any) -> None:
    """Wait observes an already submitted run."""
    result = invoke(["--output", "json", "run", "wait", EXECUTION_ID])

    assert result.exit_code == 0
    assert json.loads(result.stdout)["status"] == "completed"


@pytest.mark.parametrize("terminal_status", ["failed", "cancelled"])
def test_run_non_success_terminal_state_returns_one(
    monkeypatch: pytest.MonkeyPatch,
    terminal_status: str,
) -> None:
    """Failed and cancelled submitted runs return a nonzero exit status."""
    final = {
        **JEBALLTOFILE_RESPONSE,
        "status": terminal_status,
        "currentStep": 0,
        "error": "step did not complete" if terminal_status == "failed" else None,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json=JEBALLTOFILE_RESPONSE)
        return httpx.Response(200, json=final)

    result = _invoke_with_handler(
        monkeypatch,
        ["--output", "json", "run", "start", "my-vm", "--steps", STEPS],
        handler,
    )

    assert result.exit_code == 1
    assert json.loads(result.stdout)["status"] == terminal_status


def test_run_cancel_waits_by_default(invoke: Any) -> None:
    """Cancellation waits for the cooperative terminal response by default."""
    result = invoke(["--output", "json", "run", "cancel", EXECUTION_ID])

    assert result.exit_code == 0
    assert json.loads(result.stdout)["status"] == "completed"


def test_run_cancel_detach_returns_request(invoke: Any) -> None:
    """Detached cancellation returns after the API accepts the request."""
    result = invoke(["--output", "json", "run", "cancel", EXECUTION_ID, "--detach"])

    assert result.exit_code == 0
    assert json.loads(result.stdout)["success"] is True


def test_run_delete_confirmed(invoke: Any) -> None:
    """Delete a finished run with --yes."""
    result = invoke(["run", "delete", EXECUTION_ID, "--yes"])

    assert result.exit_code == 0
    assert "Done" in result.stdout or "deleted" in result.stdout.lower()


def test_run_delete_requires_yes_without_tty(invoke: Any) -> None:
    """Deletion fails safely without confirmation in non-interactive mode."""
    result = invoke(["run", "delete", EXECUTION_ID])

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "--yes" in result.stderr


def test_run_help_and_leftovers(invoke: Any) -> None:
    """Root help exposes run while the old Jeballtofile hierarchy is gone."""
    root_help = invoke(["--help"])
    run_help = invoke(["run", "--help"])
    leftover = invoke(["jeballtofile", "run"])

    assert root_help.exit_code == 0
    assert "run" in root_help.stdout
    assert run_help.exit_code == 0
    for command in ("start", "list", "get", "wait", "cancel", "delete"):
        assert command in run_help.stdout
    assert leftover.exit_code != 0


def _invoke_with_handler(
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    handler: Any,
) -> Any:
    """Invoke the CLI against one local mock handler."""
    monkeypatch.setenv("JEBALLTO_BASE_URL", "http://test:8011/v1")
    monkeypatch.setenv("JEBALLTO_TOKEN", "test-token")
    patch_httpx_transport(monkeypatch, httpx.MockTransport(handler))
    return CliRunner().invoke(app, args)
