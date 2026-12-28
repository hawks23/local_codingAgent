"""Keep a small record of observed tool outcomes for one request."""

from html import escape


def brief(text: str, limit: int = 120) -> str:
    """Keep both ends of a long path or command on one line."""
    line = " ".join(text.split())
    if len(line) > limit:
        half = limit // 2
        line = f"{line[:half]} ... {line[-half:]}"
    return escape(line, quote=False)


def remember(entries: dict, key, value: str, limit: int):
    """Repeated reads and retries should refresh one entry, never grow a log."""
    entries.pop(key, None)
    entries[key] = value
    if len(entries) > limit:
        del entries[next(iter(entries))]


class TaskProgress:
    def __init__(self):
        self.edits = {}
        self.reads = {}
        self.commands = {}
        self.failures = {}

    def record(self, name: str, arguments: dict, result: str):
        """Read the real result before history previews remove error details."""
        if name == "bash":
            self.record_command(arguments["command"], result)
        elif name in ("write_file", "string_replace", "read_file"):
            self.record_file(name, arguments["path"], result)

    def record_file(self, name: str, path: str, result: str):
        key = (name, path)
        if result.startswith(("Error:", "Error reading ", "Error editing ", "Error writing ", "Error running ")):
            remember(self.failures, key, brief(result, 180), 3)
            return

        self.failures.pop(key, None)
        if name == "read_file":
            remember(self.reads, path, brief(path), 3)
        elif result.startswith(("Wrote ", "Replaced ")):
            remember(self.edits, path, brief(path), 6)

    def record_command(self, command: str, result: str):
        status, _, output = result.partition("\n")
        if not status.startswith("Exit code: "):
            return

        # A successful directory listing says nothing about a failed test run.
        key = ("bash", command)
        if status == "Exit code: 0":
            self.failures.pop(key, None)
            remember(self.commands, command, brief(command), 3)
            return

        self.commands.pop(command, None)
        stdout, _, stderr = output.partition("\nstderr:\n")
        details = stderr.strip() or stdout.removeprefix("stdout:\n").strip()
        # The exception usually follows the traceback, beyond the inline preview.
        last_line = details.rsplit("\n", 1)[-1]
        failure = f"{brief(command)} ({brief(status)}) {brief(last_line, 180)}"
        remember(self.failures, key, failure, 3)

    def prompt(self, reports: str = "") -> str:
        lines = []
        if self.edits:
            lines.append("Files written or edited: " + ", ".join(self.edits.values()))
        if self.reads:
            lines.append("Recently read: " + ", ".join(self.reads.values()))
        if self.commands:
            lines.append("Recent commands with exit 0:")
            lines.extend(f"- {command}" for command in self.commands.values())
        if reports:
            lines.append(reports)
        if self.failures:
            lines.append("Recent failures without a successful retry:")
            lines.extend(f"- {failure}" for failure in self.failures.values())
        return "\n".join(lines)
