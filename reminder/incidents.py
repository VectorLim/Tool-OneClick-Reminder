import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from reminder.workflow import END, Node, validate
from reminder.formatting import plain

DEBUG = "19570831"


def valid_input(value):
    return len(value) <= 8 and all("0" <= c <= "9" for c in value)


@dataclass
class Incident:
    title: str
    number: int
    when: datetime
    correlation: str = None
    path: str = ""
    line: str = ""
    node: Node = field(default_factory=lambda: Node("start", END))
    chain: str = ""
    resolved: bool = False
    key: str = field(default_factory=lambda: str(uuid.uuid4()))
    count: int = 1
    saving: bool = False
    logged: bool = False
    shown: datetime = None
    started: float = None
    warning: str = ""
    related: dict = field(default_factory=dict)
    fields: dict = field(default_factory=dict)

    @property
    def step(self):
        return self.node.name

    @property
    def identity(self):
        return f"Error={json.dumps(self.title)} | Incident={self.key}"

    def duration(self):
        seconds = max(0, time.monotonic() - self.started)
        minutes, sec = divmod(int(seconds), 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{sec:02} ({seconds:.1f}s)"


class Incidents:
    def __init__(self, profile, start=None):
        self.profile = profile
        self.start = start or Node("start", END)
        validate(self.start, profile)
        self.pending = []
        self.last_id = ""
        self.expires = 0

    @property
    def current(self):
        return self.pending[0] if self.pending else None

    @property
    def step(self):
        return self.profile.step(self.current.step) if self.current else self.profile

    def _incident(self, node, fields, number, when, correlation, chain=""):
        title = plain(self.profile.step(node.name).title, fields)
        return Incident(title, number, when, correlation, fields.get("Path", ""),
                        fields.get("Line", ""), node=node, chain=chain, fields=fields)

    def advance(self, target, action_succeeded=False):
        previous = self.pending.pop(0)
        if action_succeeded and target is END and previous.related:
            self.pending[:] = [item for item in self.pending if item.key not in previous.related]
        if target is not END:
            self.pending.insert(0, self._incident(target, previous.fields, previous.number,
                                                  previous.when, previous.correlation, previous.chain))

    @property
    def autofill(self):
        return self.last_id if time.monotonic() < self.expires else ""

    def receive(self, fields, number, when):
        field = self.profile.correlationField
        correlation = fields.get(field or "Correlation")
        if field and not correlation:
            return
        if "ShiftCounts" in fields:
            for pending in self.pending:
                if not pending.saving:
                    pending.fields["ShiftCounts"] = fields["ShiftCounts"]
                    if "Recovery" in fields:
                        pending.fields["Recovery"] = fields["Recovery"]
        for incident in self.pending:
            if (not incident.saving and incident.correlation == correlation
                    and not (self.current.saving and incident.key in self.current.related)):
                incident.count += 1
                return
        notice = fields.get("ReminderOnly") if self.profile.app else None
        node = Node(notice, END) if notice else self.start
        item = self._incident(node, fields.copy(), number, when, correlation)
        item.chain = item.key
        self.pending.append(item)
        return item

    def can_confirm(self, wwid, checked):
        if not self.current or self.current.saving:
            return False
        step = self.step
        if step.requireWwid:
            if len(wwid) != 8 or not valid_input(wwid):
                return False
            if wwid == DEBUG:
                return True
        elif wwid:
            return False
        return len(step.instructions) == 1 or all(i in checked for i in range(len(step.instructions)))

    def begin(self, wwid, checked):
        if not self.can_confirm(wwid, checked):
            raise ValueError("Complete the checklist and enter an eight-digit WWID.")
        item = self.current
        item.saving = True
        # Freeze the group at Confirm. Later arrivals need their own acknowledgement.
        if self.profile.app and not self.profile.demo and not self.profile.preview and wwid != DEBUG:
            item.related = self.profile.app.related(item, self.pending[1:])
        tasks = {str(i + 1): "manual" if len(self.step.instructions) == 1 or i in checked
                 else "pending" for i in range(len(self.step.instructions))}
        action, operator = ("DISMISSED", "DEBUG") if wwid == DEBUG else ("RESOLVED", wwid or "NONE")
        return item, action, operator, item.duration(), tasks

    def saved(self, wwid, wait_for_action=False):
        self.current.resolved = True
        if wwid == DEBUG or not self.profile.wwidAutofillMinutes:
            self.last_id = ""
        elif wwid and self.autofill != wwid:
            self.last_id = wwid
            self.expires = time.monotonic() + 60 * self.profile.wwidAutofillMinutes
        if not wait_for_action:
            self.advance(END if wwid == DEBUG else self.current.node.next or END)
