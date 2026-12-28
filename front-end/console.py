"""Plain terminal output for the small example in agent.py."""

import sys


def run_example(generate):
    preview = ""

    def display(kind, data):
        nonlocal preview
        if kind == "budget":
            print(
                f"Context ~{data['input']:,} / {data['window']:,} · "
                f"Output limit {data['generation']:,}",
                file=sys.stderr,
            )
        elif kind == "preview":
            preview += data
            print(data, end="", flush=True)
        elif kind in ("response", "waiting", "cutoff"):
            if kind == "response":
                # Only the stop explanation or a reply held for reports may be missing.
                content = data.message.content or ""
                if content.startswith(preview):
                    print(content[len(preview):])
                elif not data.done:
                    # An invalid continuation may have been visible before its stop reason.
                    print("\n" + content.rsplit("\n\n", 1)[-1])
                preview = ""
            if data.prompt_eval_count is not None:
                print(
                    f"\nPrompt tokens: {data.prompt_eval_count} · Completion tokens: {data.eval_count}",
                    file=sys.stderr,
                )
                cached = getattr(data, "prompt_eval_cached_count", None)
                print(f"Cached tokens: {cached if cached is not None else 'unavailable'}", file=sys.stderr)

    generate("What LLM is being used in llm.py ?", on_event=display)
