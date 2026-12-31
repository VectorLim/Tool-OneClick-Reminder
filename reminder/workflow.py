"""A popup links to another popup or END. Only compiled Python can choose a link."""
from dataclasses import dataclass
from typing import Callable, Optional


class FailureLimit:
    """One trigger per failure streak. The detector decides what resets it."""

    def __init__(self, limit):
        self.limit = limit
        self.reset()

    def reset(self):
        self.count = 0

    @property
    def reached(self):
        return self.count == self.limit

    def fail(self):
        if self.reached:
            return False
        self.count += 1
        return self.reached


@dataclass(eq=False)
class Node:
    name: str
    next: Optional["Node"] = None
    action: Optional[Callable] = None
    on_error: Optional["Node"] = None
    on_detection: Optional[Callable] = None


END = Node("end")


class ActionWarning(ValueError):
    """An operator-safe recovery instruction, never a raw system exception."""


def validate(start, profile):
    """Check static links before showing anything, visiting loops only once."""
    seen = set()
    pending = [start]
    while pending:
        node = pending.pop()
        if node is END or node in seen:
            continue
        if node.name != "start" and node.name not in profile.steps:
            raise ValueError(f"Missing popup text for {node.name}")
        seen.add(node)
        pending.extend(link for link in (node.next, node.on_error) if link is not None)


@dataclass(frozen=True)
class ActionContext:
    event: str
    incident_id: str
    title: str
    path: str
    line: str
    occurrences: int
    step: str
    chain_id: str


def run_action(event, item, function, audit, profile):
    context = ActionContext(event, item.key, item.title, item.path, item.line, item.count,
                            item.step, item.chain)
    name = getattr(function, "__name__", type(function).__name__)
    record = f"Action={name} | Event={event} | Incident={item.key} | Step={item.step} | Chain={item.chain}"
    audit.write("ACTION_START | " + record)
    try:
        result = function(context)
        target = END
        if event == "afterConfirmation":
            target = (item.node.next or END) if result is None else result
            if not isinstance(target, Node):
                raise ValueError("An action must return a Node, END or None.")
            validate(target, profile)
    except (Exception, SystemExit) as exc:
        # A failed click may already have taken effect. Never automatically repeat it.
        error = f"ACTION_FAILED | {record} | {type(exc).__name__}"
        if isinstance(exc, ActionWarning):
            audit.write(f"{error} | {exc}", "WARN")
            raise ValueError(str(exc)) from exc
        audit.write(error, "ERROR")
        raise ValueError(error) from exc
    related = ""
    if item.related and target is END:
        related = " | CoveredIncidents=" + ",".join(
            f"{kind}({count})/{key}" for key, (kind, count) in item.related.items())
    audit.write(f"ACTION_DONE | {record} | Next={target.name}{related}")
    return target
