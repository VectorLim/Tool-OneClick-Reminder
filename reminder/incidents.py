import html
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

DEBUG = "19570831"
TAGS = re.compile(r"<(/?)(b|strong|i|em|u)\s*>|<br\s*/?\s*>", re.I)


def valid_input(value):
    return len(value) <= 8 and all("0" <= c <= "9" for c in value)


def runs(text):
    styles = []
    start = 0
    for match in TAGS.finditer(text):
        yield html.unescape(text[start:match.start()]), set(styles)
        close, name = match.groups()
        if not name:
            yield "\n", set(styles)
        else:
            name = name.lower()
            if not close:
                styles.append(name)
            elif name in styles:
                styles.remove(name)
        start = match.end()
    yield html.unescape(text[start:]), set(styles)


@dataclass
class Incident:
    title: str
    number: int
    when: datetime
    correlation: str = None
    path: str = ""
    line: str = ""
    step: str = "start"
    chain: str = ""
    resolved: bool = False
    key: str = field(default_factory=lambda: str(uuid.uuid4()))
    count: int = 1
    saving: bool = False
    logged: bool = False
    shown: datetime = None
    started: float = None

    @property
    def identity(self):
        return f"Error={json.dumps(self.title)} | Incident={self.key}"

    def duration(self):
        seconds = max(0, time.monotonic() - self.started)
        minutes, sec = divmod(int(seconds), 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{sec:02} ({seconds:.1f}s)"


class Incidents:
    def __init__(self, profile):
        self.profile = profile
        self.title = "".join(text for text, _ in runs(profile.title))
        self.pending = []
        self.last_id = ""
        self.expires = 0

    @property
    def current(self):
        return self.pending[0] if self.pending else None

    @property
    def step(self):
        return self.profile.step(self.current.step) if self.current else self.profile

    def advance(self, target):
        previous = self.pending.pop(0)
        if target is not None:
            step = self.profile.step(target)
            title = "".join(text for text, _ in runs(step.title))
            self.pending.insert(0, Incident(title, previous.number, previous.when,
                                            previous.correlation, previous.path, previous.line,
                                            step=target, chain=previous.chain))

    @property
    def autofill(self):
        return self.last_id if time.monotonic() < self.expires else ""

    def receive(self, fields, number, when):
        field = self.profile.correlationField
        correlation = fields.get(field) if field else None
        if field and not correlation:
            return
        for incident in self.pending:
            if not incident.saving and incident.correlation == correlation:
                incident.count += 1
                return
        item = Incident(self.title, number, when, correlation,
                        fields.get("Path", ""), fields.get("Line", ""))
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
        return len(step.tasks) == 1 or all(t["id"] in checked for t in step.tasks)

    def begin(self, wwid, checked):
        if not self.can_confirm(wwid, checked):
            raise ValueError("Complete the checklist and enter an eight-digit WWID.")
        item = self.current
        item.saving = True
        tasks = {t["id"]: "manual" if len(self.step.tasks) == 1 or t["id"] in checked
                 else "pending" for t in self.step.tasks}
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
            self.advance(None if wwid == DEBUG or isinstance(self.step.next, dict) else self.step.next)
