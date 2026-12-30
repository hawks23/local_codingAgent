# Local Coding Agent

A terminal coding assistant that uses a local Ollama model to explore a
codebase, edit files and run tests. You can follow each model call, inspect
the exact tool results and watch independent investigations run in parallel.

**Each prompt starts a fresh conversation.** [Project instructions and saved
notes](#project-instructions-and-memory) carry over, as do files in `workspace/`.
To continue a task, name the project and describe what remains to be done.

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
prompt. The [agent loop](agent.py) loads project instructions, skill descriptions
and the local memory index at startup. Before each main model call, it rebuilds
the [reminder](context/reminder.py) with the environment, saved topic paths,
task progress, checklist and active subagents. Only complete tool batches run. A
plain answer can span several calls once all reports have arrived.

```mermaid
flowchart TD
    UI["Terminal prompt"] --> Load["Load AGENT.md, skills and memory index"]
    Load --> Agent["Refresh main agent context"]
    Agent --> Budget{"Enough room after trimming?"}
    Budget -->|No| Stop["Show partial answer and reason"]
    Budget -->|Yes| Model["Stream from Ollama"]
    Model --> Complete{"Complete tool batch or text?"}
    Complete -->|No| Stop
    Complete -->|Yes| Decision{"Tool calls?"}
    Decision -->|No| Pending{"Unseen reports?"}
    Pending -->|No| End{"Plain answer cut short?"}
    End -->|No| Answer["Final answer in the terminal"]
    End -->|Yes| Resume["Save draft and recheck budget without tools"]
    Resume --> Budget
    Pending -->|Yes| Wait["Wait for the next report"]
    Wait --> Agent
    Decision -->|Yes| Dispatch["Tool dispatcher"]
    Dispatch --> Files["Sandboxed shell and files"]
    Dispatch --> Memory["Validate a user quote and save a local note"]
    Dispatch --> Plan["Skills and checklist"]
    Dispatch --> Tasks["Background task manager"]
    Files --> Results["Tool results"]
    Memory --> Results
    Plan --> Results
    Tasks -->|Immediate task ID| Results
    Tasks -->|Up to three workers| Workers["Read-only investigations"]
    Workers -->|Reports as available| Agent
    Results --> Progress["Record outcomes before trimming"]
    Progress --> History["Update working history"]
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
| `remember` | Save a short user quote under a stable topic for future requests. |
| `task` | Start a background investigation and get a task ID immediately. |
| `wait_for_agent` | Wait for a specific task ID or `all` when further work depends on the findings. |

## Project instructions and memory

| What you want to keep | Where it lives | Who receives it |
| --- | --- | --- |
| Shared coding and testing conventions | [AGENT.md](AGENT.md), tracked by Git | Main agent and explorers at startup |
| Local preferences, corrections and decisions | `memory/`, ignored by Git | Main agent gets topic paths and reads matching notes on demand |
| Current goal, checklist and tool history | Running request | Main agent for this request only |

### Set project rules

Edit [AGENT.md](AGENT.md) to set coding conventions, build commands and other
instructions for this repository. The main agent and explorers load the first
3,000 characters when they start. Keep the most important rules first. The
file is optional. A missing, unreadable or symlinked file is skipped.

### Save and recall a preference

Try these two requests in separate conversations.

> Remember this preference. I prefer short, runnable examples when learning Python.

> Explain Python generators using my preferred example style.

On the first request, the main model can call [`remember`](tools/remember.py)
with a topic such as `python-examples` and an exact quote from your prompt.
The [memory code](context/memory.py) checks the quote and topic before saving.
The model chooses what to save during its normal tool loop. Look for
`Remembered python-examples in ../memory/python-examples.md` in the tool
trace to confirm the save. The topic name may vary.

The local `memory/` directory is ignored by Git and shared by all projects
in this checkout. Only the main agent has the memory tool. It can write
one topic file and refresh the generated index outside the sandbox.
Shell and file tools retain their usual sandbox permissions.

```text
memory/
├── MEMORY.md            Generated links to saved topics
└── python-examples.md   The user's words about examples
```

On the second request, the main agent sees `../memory/python-examples.md`
in `<memory_index>` and can use `read_file` to retrieve the quote. Only the
paths count toward the reminder budget. A note enters the conversation when
the agent reads it. The index is refreshed in the reminder after compaction.
The current request and project instructions take priority over saved notes.

### Review, correct or forget a note

- **Review** the Markdown files in `memory/`. The generated `MEMORY.md` lists
  up to 24 topics, most recently saved first. Each note holds one exact,
  printable excerpt of up to 400 characters from a single user prompt.
- **Correct** a preference by asking the agent to reuse its topic. This
  replaces the previous quote, even when the index is full.
- **Forget** a preference by deleting its topic file before the next request.
  The agent skips missing files and drops stale links on the next save.
  When all 24 slots are occupied, remove a note before adding a new topic.

Keep secrets out of notes. The credential check catches only common patterns.
The files are plain text and any process with read access can inspect them.

## Sandbox boundaries

The installer verifies the SHA-256 checksums of the Linux Codex and Bubblewrap
archives from [Codex v0.180.0](https://github.com/openai/codex/releases/tag/rust-v0.180.0).
It puts both executables under `.sandbox-bin/`. The agent runs the
[Linux sandbox helper](https://github.com/openai/codex/tree/rust-v0.180.0/codex-rs/linux-sandbox)
directly. Ollama still handles inference. The helper interface is internal to
Codex, so update the pinned release, digests and permission profile together.

The launcher in [tools/sandbox.py](tools/sandbox.py) adapts the
[Codex workspace-write profile](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/protocol/src/permissions.rs#L1030-L1076).

- Shell and file tools start in `workspace/`. This is their only
  writable directory. Its top-level `.git`, `.agents`, `.codex` and `.aws` paths
  are protected. The agent can inspect its own source via `../agent.py`.
- `TMPDIR` points to `workspace/.tmp/`. Scratch files persist until removed.
  The host's `/tmp` has no separate write grant.
- **Read access remains broad.** Tools can read files your Linux user can read,
  including secrets in files such as `.env`. Only a small set of environment
  variables is passed to the tools.
- Tool networking and Windows interop are restricted. If the sandbox fails
  to start, the tool reports an error. There is no unsandboxed retry.

Git ignores `.env`, `.sandbox-bin/`, `memory/` and `workspace/`. Back up
generated projects and any local notes you want to keep separately.

## Parallel exploration

The main agent can call `task(description)` to investigate a self-contained
question. Each subagent starts with its own history and the same Ollama
model. It can search using read-only Bash, read files and load skills.
The dispatcher blocks nested tasks, edits and checklist changes. Only the
report goes back to the main conversation. After 12 model calls, the
subagent returns any partial findings and stops.

Try this prompt in the terminal.

> Start two background tasks. Ask one subagent to trace compaction in
> ../context/compact.py and the other to trace output trimming in ../context/history.py.
> While they run, inspect ../agent.py yourself. Use their reports to explain
> when a model call for summarization can be avoided.

The [manager](subagents/manager.py) runs three investigations at a time and
queues the rest. The main agent can keep working across model calls. Each
worker reads the same workspace, so recheck findings about files edited
while the worker was running.

The `<subagents>` reminder lists active investigations. Each finished report
or error enters the main history once, either as a `<subagent_result>` before
the next model call or through an explicit wait. For example,
`wait_for_agent("agent_02")` waits for just that task. If the main agent
tries to finish early, it resumes with the next available report.

Ollama can queue simultaneous requests. For concurrent model inference,
set `OLLAMA_NUM_PARALLEL=2` in the Ollama server environment and restart
the server if needed. Higher parallelism uses more memory. See the
[Ollama FAQ](https://docs.ollama.com/faq#how-does-ollama-handle-concurrent-requests).

## Tracking a task

Each request has a [progress record](context/progress.py) outside the conversation
history. Expand **Task progress** under the terminal prompt to inspect it alongside
the current checklist. The agent sees the same observations in `<task_state>`
on each call, including calls after a summary.

The record keeps the six most recently edited paths, three recent reads, three
successful commands and three recent failures. It captures the last error line
before trimming tool output. A successful retry of the same command clears its
failure. Running `ls` after a failed test leaves the test failure visible. For file
operations a retry is matched by tool and path. The background manager supplies
the delivered and failed report counts separately from the active worker list.

The optional `<todos>` checklist supplies completed, active and pending steps.
Only the agent updates the checklist. A successful file write does not prove a
step is complete. These records last until the request ends.

## How long tasks fit in context

Before every main call, including the first, the [budget](context/budget.py)
estimates tokens for the system instructions, original goal, history, tools and
live reminders. It uses roughly four characters per token and adds any previous
underestimate measured by Ollama. Above 75% of the window, the main agent aims
to reduce the full prompt to 55% and measures it again. With an 8,192-token
window, that means starting above 6,144 tokens and aiming for about 4,506.
The original instructions, goal and unseen evidence take priority over the target.

1. [History management](context/history.py) shortens old results and large
   successful edit arguments in the working copy. The terminal keeps the full trace.
2. [Compaction](context/compact.py) budgets the recent exchanges after accounting
   for the fixed prompt, tool schemas, reminders and a handoff of up to 512 tokens.
   Tool calls stay paired with results. If the summary fails, the trimmed history
   remains available. If still over the trigger, the agent can move large new
   outputs to `workspace/.tmp/` until the request ends.
3. The generation limit is `num_ctx - estimated_prompt - safety_margin`.
   The margin is 1/16 of the window, capped at 512 tokens. For example,
   an 8,192-token window with a 5,092-token prompt allows 2,588 output tokens.
   If fewer than 128 remain, the agent explains the stop without sending
   an oversized request.

The [stream reader](generation/stream.py) previews visible text and waits for
the final chunk before dispatching tools. The terminal replaces estimates with
the reported counts for that call. A truncated tool batch is discarded as a unit.

If a plain answer reaches `done_reason="length"`, the [answer loop](generation/answer.py)
keeps the draft in memory, summarizes older work and sends only the last 1,200
characters of the draft alongside the goal and refreshed context. Up to three
additional calls can finish the text with tools disabled. The agent stops with
the available text and a reason if progress stalls, a structured response is
cut off, or the budget runs out. Drafts last for one request.

Run `uv run agent.py` for the plain terminal example. The separate `uv run llm.py`
example still demonstrates a basic non-streaming request.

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

To check project instructions and memory alone, run
`uv run python -m unittest tests.test_memory -v`. The [memory tests](tests/test_memory.py)
use a temporary directory to check recall across requests, corrections,
compaction, rejected saves and recovery from an interrupted write.

This project follows the [NeuralCode tutorial](https://github.com/avbiswas/neural-code)
and adapts its agent loop, history management and exploration model for Ollama.
