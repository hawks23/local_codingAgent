"""Run filesystem tools through the official Codex Linux sandbox helper."""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKSPACE = REPO / "workspace"
BIN = REPO / ".sandbox-bin"
HELPER = BIN / "codex-linux-sandbox"


def permission_profile(*, read_only: bool = False) -> dict:
    """Adapt Codex's workspace-write profile, keeping temporary files in the workspace."""
    # See workspace_write_template in openai/codex v0.180.0, protocol/src/permissions.rs.
    def rule(path: Path, access: str) -> dict:
        return {"path": {"type": "path", "path": str(path)}, "access": access}

    root = {"type": "special", "value": {"kind": "root"}}
    entries = [{"path": root, "access": "read"}]
    if not read_only:
        entries.append(rule(WORKSPACE, "write"))
        for name in (".git", ".agents", ".codex", ".aws"):
            entries.append(rule(WORKSPACE / name, "read"))

    return {
        "type": "managed",
        "network": "restricted",
        "file_system": {"type": "restricted", "entries": entries},
    }


def prepare_workspace() -> None:
    """Never let a symlink choose the writable root or the scratch directory."""
    for directory in (WORKSPACE, WORKSPACE / ".tmp"):
        if directory.is_symlink():
            raise OSError(f"Refusing a symlink at {directory}")
        directory.mkdir(mode=0o700, exist_ok=True)


def run_in_sandbox(
    command: list[str], input_text: str = "", *, read_only: bool = False
) -> subprocess.CompletedProcess:
    """Start a fresh sandbox for each call. Never retry a failed command on the host."""
    try:
        if sys.platform != "linux":
            raise OSError("Run the agent in Linux or WSL 2.")
        for program in (HELPER, BIN / "bwrap"):
            if not program.is_file():
                raise OSError("Run 'uv run setup_sandbox.py' to install the Linux sandbox.")
            # Files installed through the Windows WSL share may lack the execute bit.
            if not os.access(program, os.X_OK):
                program.chmod(0o755)

        prepare_workspace()
        # Only pass the variables needed by the tools, keeping host credentials out.
        environment = {
            "PATH": f"{BIN}:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(WORKSPACE),
            "TMPDIR": str(WORKSPACE / ".tmp"),
            "LANG": "C.UTF-8",
        }
        return subprocess.run(
            [
                str(HELPER),
                "--sandbox-policy-cwd", str(WORKSPACE),
                "--command-cwd", str(WORKSPACE),
                "--permission-profile", json.dumps(permission_profile(read_only=read_only)),
                "--", *command,
            ],
            cwd=WORKSPACE,
            env=environment,
            input=input_text,
            capture_output=True,
            encoding="utf-8",
            errors="backslashreplace",
        )
    except OSError as error:
        return subprocess.CompletedProcess(command, 126, "", f"Sandbox unavailable: {error}")


def run_file_tool(name: str, **arguments) -> str:
    """Send file contents as JSON on stdin so quotes and line endings survive."""
    worker = Path(__file__).with_name("file_worker.py").resolve()
    result = run_in_sandbox(
        ["/usr/bin/python3", "-I", "-B", str(worker), name],
        json.dumps(arguments),
    )
    if result.returncode:
        return f"Error running {name}: {result.stderr.strip()}"
    return json.loads(result.stdout)
