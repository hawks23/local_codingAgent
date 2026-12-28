"""Run one prompt in a separate process so the terminal can stop it."""

import asyncio
import json
import os
import signal
import sys


def event_data(kind: str, data):
    """Serialize parent and subagent events using the same display rules."""
    if kind == "subagent":
        return {**data, "data": event_data(data["kind"], data["data"])}
    if kind in ("response", "waiting", "cutoff"):
        return data.model_dump(mode="json", exclude={"message": {"thinking"}})
    if kind == "tool_call":
        return data.model_dump()
    return data


def send_event(kind: str, data) -> None:
    """Forward previews, completed calls and tool events as they arrive."""

    # Prefix each event with its byte count. A single file can exceed the
    # default line length limit of asyncio's pipe reader.
    payload = json.dumps([kind, event_data(kind, data)], ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(f"{len(payload)}\n".encode("ascii"))
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


async def ask_agent(prompt: str, on_event) -> None:
    """Run the agent and forward its events to the transcript in order."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "front-end.request",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    errors = asyncio.create_task(process.stderr.read())
    try:
        process.stdin.write(prompt.encode("utf-8"))
        await process.stdin.drain()
        process.stdin.close()

        while size := await process.stdout.readline():
            payload = await process.stdout.readexactly(int(size))
            kind, data = json.loads(payload)
            await on_event(kind, data)

        await process.wait()
    finally:
        # Give the agent a chance to clean up saved results when Esc stops a request.
        if process.returncode is None:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGINT)
                try:
                    await asyncio.wait_for(process.wait(), timeout=3)
                except asyncio.TimeoutError:
                    os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            await process.stdout.read()
            await process.wait()
        error_output = await errors

    if process.returncode:
        details = error_output.decode(errors="replace").strip().splitlines()
        reason = details[-1].strip() if details else "Agent process exited unexpectedly."
        raise RuntimeError(f"Request failed · {reason}")


if __name__ == "__main__":
    from agent import generate

    prompt = sys.stdin.buffer.read().decode("utf-8")
    generate(prompt, on_event=send_event)
