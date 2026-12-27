# Local Coding Agent

A terminal coding assistant that uses a local Ollama model to explore a
codebase, edit files and run tests. You can follow each model call, inspect
the exact tool results and watch independent investigations run in parallel.

**Each prompt starts a fresh conversation.** Projects created in `workspace/`
persist, so you can refer to them by path in a later prompt.

## Quick start

Use **x86-64 Linux or WSL 2** with [uv](https://docs.astral.sh/uv/),
Python 3.13 or newer, and a running [Ollama server](https://docs.ollama.com/quickstart).
The sandbox also uses the system's `/usr/bin/python3` for file operations
(Python 3.10 or newer). Run the following in a Linux terminal.

```bash
git clone https://github.com/hawks23/local_codingAgent.git
cd local_codingAgent
uv sync --locked
cp -n .env.example .env
uv run setup_sandbox.py
```

Pull the example [Qwen model](https://ollama.com/library/qwen3.5:9b) on the
machine running Ollama, or choose an installed tool-calling model in `.env`.

```bash
ollama pull qwen3.5:9b
```

| Setting | Example | Purpose |
| --- | --- | --- |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Server address reachable from Linux. If Ollama runs on Windows, check that WSL can reach this address. |
| `OLLAMA_MODEL` | `qwen3.5:9b` | Model used by the main agent, subagents and summarizer. |
| `CONTEXT_WINDOW` | `8192` | Token budget per model request. Larger windows need more memory. |

Start the [terminal UI](front-end/README.md) from the project root.

```bash
uv run python -m front-end
```

Try this first prompt.

> Create a Python temperature converter in demo/convert.py, add tests for
> freezing and boiling water, run them and report the results.

Look in `workspace/demo/` for the generated files. Press **Esc** to stop a
request, **Ctrl+J** for a newline or **Ctrl+Q** to quit.

## How a request runs

The [terminal](front-end/request.py) starts a separate process for each
prompt. The [agent loop](agent.py) loads skill descriptions once, then
appends a fresh [environment reminder](context.py) and any active checklist
to each model request. A reply with no tool calls ends the loop.

```mermaid
flowchart TD
    UI["Terminal prompt"] --> Agent["Main agent"]
    Agent --> Model["Ollama"]
    Model --> Decision{"Tool calls?"}
    Decision -->|No| Answer["Final answer in the terminal"]
    Decision -->|Yes| Dispatch["Tool dispatcher"]
    Dispatch --> Files["Sandboxed shell and files"]
    Dispatch --> Plan["Skills and checklist"]
    Dispatch --> Tasks["Up to 4 read-only subagents"]
    Files --> Results["Tool results"]
    Plan --> Results
    Tasks -->|Reports only| Results
    Results --> History["Update working history"]
    History --> Agent
```

| Tool | When the agent uses it |
| --- | --- |
| `bash` | Search, create directories or run tests in a fresh shell. |
| `read_file` | Inspect a file before editing or explaining it. |
| `write_file` | Create a file or replace its full contents. |
| `string_replace` | Apply an exact edit. A match must be unique unless all matches are requested. |
| `write_todos` | Track milestones for complex requests. Each update replaces the full list. |
| `read_skill` | Load instructions for a named skill on demand. |
| `task` | Delegate a self-contained research question to a separate agent. |

## Sandbox boundaries

The installer verifies the SHA-256 checksums of the Linux Codex and Bubblewrap
archives from [Codex v0.180.0](https://github.com/openai/codex/releases/tag/rust-v0.180.0).
It puts both executables under `.sandbox-bin/`. The agent runs the
[Linux sandbox helper](https://github.com/openai/codex/tree/rust-v0.180.0/codex-rs/linux-sandbox)
directly. Ollama still handles inference. The helper interface is internal to
Codex, so update the pinned release, digests and permission profile together.

The launcher in [tools/sandbox.py](tools/sandbox.py) adapts the
[Codex workspace-write profile](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/protocol/src/permissions.rs#L1030-L1076).

- Shell and file tools start in `workspace/`. This is the main agent's only
  writable directory. Its top-level `.git`, `.agents`, `.codex` and `.aws` paths
  are protected. The agent can inspect its own source via `../agent.py`.
- `TMPDIR` points to `workspace/.tmp/`. Scratch files persist until removed.
  The host's `/tmp` has no separate write grant.
- **Read access remains broad.** Tools can read files your Linux user can read,
  including secrets in files such as `.env`. Only a small set of environment
  variables is passed to the tools.
- Tool networking and Windows interop are restricted. If the sandbox fails
  to start, the tool reports an error. There is no unsandboxed retry.

The local `.env`, the installed executables in `.sandbox-bin/` and everything
under `workspace/` are ignored by Git. Back up generated projects separately.

## Parallel exploration

The main agent can call `task(description)` to investigate a self-contained
question. Each subagent starts with its own history and the same Ollama
model. It can search using read-only Bash, read files and load skills.
The dispatcher blocks nested tasks, edits and checklist changes. Only the
report goes back to the main conversation. After 12 model calls, the
subagent returns any partial findings and stops.

Try this prompt in the terminal.

> Issue two task calls together. Ask one subagent to trace compaction in
> ../compact.py and the other to trace tool output trimming in ../history.py.
> Explain how the two work together in ../agent.py.

Up to four consecutive `task` calls in one reply run at a time. Additional
calls wait for a free worker. Reports return in request order. Other tools
run sequentially so edits cannot overlap a batch of investigations.

Ollama can queue simultaneous requests. For concurrent model inference,
set `OLLAMA_NUM_PARALLEL=2` in the Ollama server environment and restart
the server if needed. Higher parallelism uses more memory. See the
[Ollama FAQ](https://docs.ollama.com/faq#how-does-ollama-handle-concurrent-requests).

## How long tasks fit in context

The terminal keeps the full tool trace. [History management](history.py)
limits how much of that trace goes back to Ollama. The agent reserves space
for tool definitions and the next reminder, using the last measured prompt
count and estimates for the new messages.

```mermaid
flowchart TD
    Result["New tool result"] --> Cap["Keep up to 10,000 characters inline"]
    Cap --> Budget{"Within the 85% prompt budget?"}
    Budget -->|Yes| Next["Next model call"]
    Budget -->|No| Strip["Shorten older results to 300 characters"]
    Strip --> Fit["Remove inline output oldest first as needed"]
    Fit --> Check{"Fits now?"}
    Check -->|Yes| Next
    Check -->|No| Summary["Summarize earlier work without tools"]
    Summary --> Keep["Keep system prompt, handoff and recent exchanges"]
    Keep --> Next
```

Oversized results are saved under `workspace/.tmp/` for the current request.
The agent can use `sed` or `grep` to inspect the rest. [Compaction](compact.py)
reserves roughly 35% of the window for recent exchanges and keeps tool calls
with their results. The handoff records goals, decisions, changed files,
current state and next steps. If summarization fails, the agent keeps the
trimmed history. The current checklist is refreshed independently.

## Adding a skill

Create one Markdown file per skill directly in `skills/`. For example, save
the following as `skills/explain-error.md`.

```markdown
---
name: explain-error
description: Diagnose a Python traceback and explain the cause of the error.
---

Identify the failing line and exception type. Read the surrounding code,
then explain which input caused the failure and suggest a focused fix.
```

Give each skill a unique name. The agent scans the files at the start of
each prompt and lists their names and descriptions in the system message.
When a skill matches, the model can call `read_skill` with that name to get
the complete file. You can see this call in the terminal trace.

Files without a valid YAML header and both text fields are skipped.

## Browser skill

The [Ego skill](skills/ego-browser.md) needs Windows interop. It stays on
disk but is omitted from the agent's available skills while sandboxed.

## Tests

After installing the sandbox, run the suite from the repository root.

```bash
uv run python -m unittest discover -s tests -v
```

The tests use scripted model replies and disposable workspaces. The live
sandbox checks require Linux and verify workspace writes, read-only subagents,
protected paths and network restrictions. They are skipped on other platforms.

This project follows the [NeuralCode tutorial](https://github.com/avbiswas/neural-code)
and adapts its agent loop, history management and exploration model for Ollama.
