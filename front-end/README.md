# Local Agent terminal

Complete the [quick start](../README.md#quick-start) once. With Ollama running,
start the terminal from the project root in Linux or WSL 2.

```bash
uv run python -m front-end
```

Type a prompt or select a suggested prompt to edit it before sending.
Each submission calls `agent.generate()` with a fresh conversation.
Earlier replies stay on screen for reference until you clear them or quit.

| Key | Action |
| --- | --- |
| Enter | Send the prompt |
| Ctrl+J | Insert a line break |
| Page Up / Page Down | Scroll through replies |
| Esc | Stop the active request |
| Ctrl+L | Clear the transcript while idle |
| Ctrl+Q | Quit |

Each model call shows its reply and reported token counts. A call marked
**Tool request only** returned no accompanying text. Tool **2.1** is the
first tool requested by model call 2. Its arguments appear before it runs,
followed by its result. Select **Show full result** to expand a long preview.
Preview limits only affect the display. The trace keeps the original results
even when the agent later summarizes its working history.

The final answer has its own heading. Elapsed time covers the whole request.
Cached tokens appear only when the client reports them.

## Reading parallel investigations

Each `task` call has a separate subagent panel. If the main agent requests
two investigations in its first reply, look for **1.1** and **1.2**. Each
panel tracks its own model calls, token counts and tool results. The main
agent receives just the reports, in request order.

```mermaid
sequenceDiagram
    participant UI as Terminal
    participant Main as Main agent
    participant A as Subagent 1.1
    participant B as Subagent 1.2
    UI->>Main: Investigate two parts of the code
    par First question
        Main->>A: Trace context compaction
        A-->>UI: Calls and results for panel 1.1
        A-->>Main: Report on compaction
    and Second question
        Main->>B: Trace history trimming
        B-->>UI: Calls and results for panel 1.2
        B-->>Main: Report on trimming
    end
    Main-->>UI: Answer using both reports
```

## Context compaction

The terminal keeps the full result of each tool call. The agent limits what
it sends to Ollama in three steps.

1. For results over 10,000 characters, keep the first 10,000 and save the
   complete text under `workspace/.tmp/`. The agent can inspect sections with
   `sed`, `tail` or `grep` until the request ends.
2. When the next prompt would exceed 85% of the context window, shorten
   older results the model has already seen to 300-character previews.
3. If necessary, remove inline output oldest first. Keep each tool call paired
   with its result and preserve references to saved files. If a batch of new
   results is too large, save those that need to be removed before the next call.

If these steps still leave too much history, the same model summarizes older
work without tools. Recent complete exchanges have a 35% budget. The system
prompt stays in place and the current checklist is added again on the next call.
The trace reports each reduction. Temporary output files are cleaned up when
the request finishes. Other scratch files are left alone.

The default window is 8,192 tokens. Set `CONTEXT_WINDOW` in the project
`.env` to change the window for both Ollama calls. Compaction works within
one running request. Each new prompt still starts fresh.

## Terminal source

The layout and key bindings live in `__main__.py`, the colors and spacing in
`terminal.tcss`, and the transcript widgets in `trace.py`. The process in
`request.py` forwards events from the agent to the terminal.
