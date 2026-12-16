# jeballto-cli

`jeballto` is the command-line client for the Jeballto VM Agent. It manages
macOS virtual machines, OCI images, registry credentials, agent settings, and
Jeballtofile automation from a terminal or CI job.

> [!IMPORTANT]
> Jeballto and this CLI are currently in public beta. Pin versions in critical
> workflows and review release notes before upgrading.

## Requirements

- Apple Silicon Mac
- macOS 26.0+
- Python 3.11+
- Running Jeballto VM Agent

Some examples use `jq` to extract IDs from JSON output.

## Installation

Install the CLI from a local checkout with `uv`:

```bash
git clone https://github.com/jeballto/jeballto-cli-py.git
cd jeballto-cli-py
uv tool install .
jeballto --version
```

For development, run it directly in the project environment:

```bash
uv sync --dev
uv run jeballto --help
```

## First Run

Copy the API token from the Jeballto menu-bar app, then run:

```bash
jeballto auth login
jeballto doctor
jeballto vm list
```

`auth login` prompts without displaying the token, verifies it against the
selected agent, and stores it in the macOS Keychain. The saved credential is
scoped to the agent base URL. Tokens are never stored in the CLI config file.
For local HTTP URLs, `localhost` and `127.0.0.1` share a saved token at the
same port and API path. Use `JEBALLTO_TOKEN` to authenticate in CI without
accessing the login Keychain.

Use these commands to inspect or remove the saved credential:

```bash
jeballto auth status
jeballto auth logout
```

For a remote or non-default agent, select the URL before logging in:

```bash
jeballto --base-url https://agent.example.com/v1 auth login
```

## Quick Start

```bash
# Check connectivity and authentication
jeballto health
jeballto auth status

# Create a VM and capture its ID
VM_ID=$(jeballto --output json vm create dev-vm \
  --cpu 4 --memory 8GB --disk 64GB | jq -r '.id')

# Install macOS from Apple's latest available IPSW
jeballto vm install start "$VM_ID" --wait

# Start the VM and open GUI
jeballto vm start "$VM_ID" --wait
jeballto vm gui open "$VM_ID"

# Run a command over SSH
jeballto vm execute "$VM_ID" "sw_vers"

# Stop and delete the VM
jeballto vm stop "$VM_ID" --wait
jeballto vm delete "$VM_ID" --yes
```

## Common Workflows

### Create From Image

```bash
jeballto image pull registry.example.com/macos:latest
VM_ID=$(jeballto --output json vm create ci-vm \
  --image registry.example.com/macos:latest --ephemeral | jq -r '.id')
jeballto vm start "$VM_ID" --wait
```

When creating from an image, custom CPU, memory, or disk values are applied after create.

### Push VM Image

```bash
jeballto vm stop "$VM_ID" --wait
jeballto image push registry.example.com/macos:backup --vm "$VM_ID"
```

`image push` requires exactly one source:

- `--vm "$VM_ID"`
- `--image <image-id>`

### Long Image Operations

```bash
jeballto image pull registry.example.com/macos:latest --timeout 3600
jeballto image push registry.example.com/macos:backup --vm "$VM_ID" --timeout 7200
```

Without `--timeout`, image operations use no client-side timeout and the API operation timeout is omitted.

### Ephemeral VMs

```bash
jeballto vm create ci-vm --image registry.example.com/macos:latest --ephemeral
jeballto vm create short-lived --cpu 4 --memory 8GB --disk 64GB --ephemeral --lifetime 3600
```

Ephemeral VMs are intended for disposable workloads.

### Jeballtofile

Run inline steps:

```bash
jeballto jeballtofile run dev-vm \
  --steps '[{"type":"start"},{"type":"execute","command":"echo hello"}]' \
  --wait
```

Run from disk:

```bash
jeballto jeballtofile run --file ./Jeballtofile.yaml --wait
```

`--steps` and `--file` are mutually exclusive.

## CLI Configuration

Settings resolve in this order:

1. Global command-line flags
2. Environment variables
3. `~/.config/jeballto-cli/config.toml`
4. Local Jeballto Agent config at `~/Library/Application Support/Jeballto/config.json`
5. Built-in defaults

The local agent config is used only to discover its host and port when no base
URL was selected earlier. A URL without a scheme receives `http://`, and a URL
without a path receives `/v1`.

Minimal CLI config:

```toml
[client]
base_url = "http://localhost:8011/v1"
output = "human"
details = false
insecure = false
```

When upgrading from beta.1, remove `client.token` and use `jeballto auth login`
or `JEBALLTO_TOKEN`. Rename `client.timeout` to `client.request_timeout`,
`JEBALLTO_TIMEOUT` to `JEBALLTO_REQUEST_TIMEOUT`, and the global `--timeout`
flag to `--request-timeout`. Replace `output = "table"` with `output = "human"`.

An optional request timeout applies to each API request:

```toml
[client]
request_timeout = 30
```

Omitting `request_timeout` leaves requests unbounded apart from operation-level
timeouts. The HTTP connection phase still has its own safety limit.

Available environment variables:

| Variable | Purpose |
|---|---|
| `JEBALLTO_BASE_URL` | Agent API base URL |
| `JEBALLTO_TOKEN` | API token for the current process |
| `JEBALLTO_REQUEST_TIMEOUT` | Per-request timeout in seconds |
| `JEBALLTO_INSECURE` | Disable TLS certificate verification |
| `JEBALLTO_OUTPUT` | `human`, `json`, `jsonl`, or `yaml` |
| `JEBALLTO_DETAILS` | Include all fields in human output |
| `JEBALLTO_AGENT_CONFIG` | Alternate local Agent config path |

The token precedence is `--token`, `JEBALLTO_TOKEN`, then the macOS Keychain.

## Output Contract

Select a format with the global `--output` or `-o` option:

```bash
jeballto vm list
jeballto --output json vm list
jeballto --output yaml vm list
jeballto --output jsonl vm list
```

| Format | Intended use |
|---|---|
| `human` | Concise, colored terminal output. This is the default. |
| `json` | One formatted JSON document for scripts and API inspection. |
| `jsonl` | One compact JSON value per line, especially for streams. |
| `yaml` | One YAML document for readable structured output. |

Pipe stdout to tools such as `jq` when using structured output. CLI errors go to stderr.

Use `--details` to include less common API fields in human output. Structured
formats preserve the complete response regardless of this setting.

## Automation and Exit Codes

Pass `--yes` to approve destructive actions explicitly in scripts.

```bash
vm_id=$(jeballto --output json vm create ci \
  --cpu 4 --memory 8GB --disk 64GB | jq -r '.id')

jeballto --no-input --output json vm delete "$vm_id" --yes
```

To authenticate in CI without writing to Keychain, pass the token directly
to the command:

```bash
JEBALLTO_TOKEN="$TOKEN" jeballto --no-input --output json vm list
```

Common exit statuses:

| Status | Meaning |
|---|---|
| `0` | Command completed successfully. |
| `1` | API failure, local validation failure, failed terminal state, or partial bulk failure. |
| `2` | Invalid command syntax or options. |

`doctor` and `auth status` return 1 when the agent is not ready or authentication
is not valid.

Machine-readable errors are emitted on stderr in the selected structured format.
Use `--debug` only when diagnosing a CLI defect that requires a Python traceback.

## Command Map

| Command | Purpose |
|---|---|
| `health` | Check whether the agent is reachable. |
| `doctor` | Diagnose URL, connection, authentication, and virtualization. |
| `auth login/status/logout` | Manage and verify the API token in Keychain. |
| `vm` | Create, inspect, clone, update, and control VMs. |
| `vm install` | Start or observe macOS installation. |
| `vm ssh`, `vm vnc`, `vm gui` | Manage remote and local VM access. |
| `image` | Inspect local images and start pull or push transfers. |
| `registry` | Sign in to or out of OCI registries. |
| `config` | Read or update Agent runtime settings. |
| `jeballtofile` | Run and inspect Jeballtofile blueprints. |
| `system reset` | Delete local Agent state with explicit confirmation. |

Run `jeballto <command> --help` at any level for the complete argument and option
reference.

## Development

```bash
uv sync --dev
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
```

## License

This project is licensed under the Mozilla Public License 2.0. See
[LICENSE](LICENSE).
