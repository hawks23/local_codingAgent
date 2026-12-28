"""Manage background investigations for a single user request."""

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from threading import Event, Lock

from . import explorer

MAX_WORKERS = 3


@dataclass
class Investigation:
    description: str
    future: Future
    delivered: bool = False

    @property
    def status(self) -> str:
        if self.future.cancelled():
            return "stopped"
        if self.future.done():
            return self.future.result()[0]
        return "running" if self.future.running() else "queued"


class SubagentManager:
    """Workers return reports. Only the main loop updates delivery state and history."""

    def __init__(self, client, model: str, window: int, on_event=None):
        self.client = client
        self.model = model
        self.window = window
        self.tasks: dict[str, Investigation] = {}
        self.pool = ThreadPoolExecutor(max_workers=MAX_WORKERS)
        self.stop = Event()
        self.on_event = on_event
        self.event_lock = Lock()

    def emit(self, kind, data):
        # Parent and worker threads share the terminal's length-prefixed event stream.
        if self.on_event:
            with self.event_lock:
                if not self.stop.is_set():
                    self.on_event(kind, data)

    def spawn(self, description: str = "") -> str:
        if not isinstance(description, str) or not description.strip():
            return "Error: task requires a non-empty description."

        task_id = f"agent_{len(self.tasks) + 1:02d}"
        self.emit("subagent", {"id": task_id, "kind": "queued", "data": description})
        future = self.pool.submit(self._explore, task_id, description)
        self.tasks[task_id] = Investigation(description, future)
        return f"Started {task_id}. Continue independent work. Its report will arrive automatically."

    def _explore(self, task_id: str, description: str) -> tuple[str, str]:
        def emit(kind, data):
            self.emit("subagent", {"id": task_id, "kind": kind, "data": data})

        emit("running", None)
        try:
            report = explorer.task(
                description, self.client, self.model, self.window, emit, stop=self.stop
            )
            status = "completed"
        except Exception as error:
            # Report a failed investigation without cancelling unrelated work.
            status = "failed"
            report = f"{type(error).__name__}: {error}"
        emit(status, report)
        return status, report

    def prompt(self) -> str:
        """Only active tasks belong in the temporary reminder."""
        lines = []
        for task_id, task in self.tasks.items():
            status = task.status
            if status in ("queued", "running"):
                lines.append(f"- [{status}] {task_id}: {task.description}")
        return "\n".join(lines)

    def delivery_summary(self) -> str:
        """Count automatic and explicit deliveries without repeating the reports."""
        if not self.tasks:
            return ""
        delivered = [task for task in self.tasks.values() if task.delivered]
        failed = sum(task.status == "failed" for task in delivered)
        return f"Subagent reports delivered: {len(delivered)}/{len(self.tasks)} ({failed} failed)."

    def _deliver(self, task_id: str) -> str:
        """Both automatic collection and explicit waits consume the same report."""
        task = self.tasks[task_id]
        status, report = task.future.result()
        task.delivered = True
        return (
            f'<subagent_result id="{task_id}" status="{status}">\n'
            f"Question: {task.description}\n{report}\n</subagent_result>"
        )

    def collect_results(self) -> list[str]:
        """Pick up finished work without waiting for any slower siblings."""
        return [
            self._deliver(task_id)
            for task_id, task in self.tasks.items()
            if not task.delivered and task.future.done()
        ]

    def wait_for_agent(self, task_id: str = "") -> str:
        if task_id == "all":
            reports = [self._deliver(key) for key, task in self.tasks.items() if not task.delivered]
            return "\n\n".join(reports) or "No outstanding reports."
        if not isinstance(task_id, str) or task_id not in self.tasks:
            return "Unknown task ID. Use the ID returned by task or 'all'."
        if self.tasks[task_id].delivered:
            return f"The report for {task_id} was already delivered."
        return self._deliver(task_id)

    def outstanding(self) -> list[Future]:
        """Include reports that finished during the main agent's latest inference."""
        return [task.future for task in self.tasks.values() if not task.delivered]

    def wait_for_next(self) -> None:
        wait(self.outstanding(), return_when=FIRST_COMPLETED)

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.stop.set()
