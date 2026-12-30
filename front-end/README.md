# Local Agent terminal

Complete the [quick start](../README.md#quick-start) once. With Ollama running,
start the terminal from the project root in Linux or WSL 2.

```bash
uv run python -m front-end
```

Type a prompt or select a suggested prompt to edit it before sending.
Each submission calls `agent.generate()` with a fresh conversation.
Earlier replies stay on screen for reference until you clear them or quit.
The agent can still use [project instructions and local notes](../README.md#project-instructions-and-memory).
Clearing the transcript leaves saved notes on disk.

| Key | Action |
| --- | --- |
| Enter | Send the prompt |
| Ctrl+J | Insert a line break |
| Page Up / Page Down | Scroll through replies |
| Esc | Stop the active request |
| Ctrl+L | Clear the transcript while idle |
| Ctrl+Q | Quit |

While Ollama responds, the terminal shows the estimated context usage and
output limit. The estimate includes visible text as it arrives. Private reasoning
stays out of the preview. At the end of each call, Ollama's reported input and
output counts replace the estimate.

A length cutoff can trigger up to three text-only continuations. One live
preview becomes one formatted answer. **Stopped** marks an incomplete answer
and explains why the agent could not continue.

A call marked **Tool request only** returned no accompanying text. Tool **2.1** is the
first tool requested by model call 2. Its arguments appear before it runs,
followed by its result. Select **Show full result** to expand a long preview.
Preview limits only affect the display. The trace keeps the original results
even when the agent later summarizes its working history.

The final answer has its own heading. Elapsed time covers the whole request.
Cached tokens appear only when the client reports them.

## Following progress

Expand **Task progress** under a prompt to see the latest checklist, edited
and read paths, recent command outcomes and subagent report counts. The same
panel updates in place. If a command fails, its last error line stays visible
across compaction until the command succeeds or newer failures displace it.
This record belongs to one request.

To check what carries over, look for a successful `remember` tool result.
It shows the saved topic and path. In a later request, a `read_file` call
under `../memory/` shows which note the agent retrieved.

## Reading parallel investigations

The `task` tool immediately returns an ID such as `agent_01`. Each panel
keeps that ID across main-agent calls and shows elapsed time, status, model
calls, token counts and tool results. Three investigations can run at once.
Further tasks display **Queued** until a worker is free. Press **Esc** to
stop the request and its background investigations.

```mermaid
sequenceDiagram
    participant UI as Terminal
    participant Main as Main agent
    participant A as agent_01
    participant B as agent_02
    UI->>Main: Investigate two parts of the code
    Main->>A: Start compaction investigation
    Main->>B: Start history investigation
    Main->>Main: Inspect the main loop
    B-->>UI: Completed
    B-->>Main: Report before next inference
    Main->>Main: Use findings from agent_02
    Main->>A: Wait only if blocked
    A-->>UI: Completed
    A-->>Main: Report on compaction
    Main-->>UI: Answer using both reports
```

## Context compaction

The terminal keeps the full result of each tool call. The agent limits what
it sends to Ollama in three steps.

1. For results over 10,000 characters, keep the first 10,000 and save the
   complete text under `workspace/.tmp/`. The agent can inspect sections with
   `sed`, `tail` or `grep` until the request ends.
2. Above 75% of the context window, shorten large successful edit arguments
   and older tool results. The main agent aims for 55% of the window including
   the instructions, goal, tools and live progress.
3. When needed, summarize earlier exchanges and keep recent calls paired with
   their results. If the prompt still exceeds 75%, remove inline results oldest
   first and save oversized new results for later inspection.

Answer continuations can summarize all earlier tool rounds. The system prompt
and original goal stay in place and the progress record is refreshed.
The trace reports each reduction. Temporary output files are cleaned up when
the request finishes. Other scratch files are left alone.

The default window is 8,192 tokens. Set `CONTEXT_WINDOW` in the project
`.env` to change the window for Ollama calls. See the [budget calculation](../README.md#how-long-tasks-fit-in-context). Compaction works within
one running request. Each new prompt still starts fresh.

## Terminal source

The layout and key bindings live in `__main__.py`, the colors and spacing in
`terminal.tcss`, and the transcript widgets in `trace.py`. The process in
`request.py` forwards events from the agent to the terminal. The plain `agent.py` example uses `console.py`.
