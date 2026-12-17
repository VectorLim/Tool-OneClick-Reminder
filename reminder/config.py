import codecs
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LogFile:
    directory: str
    filePattern: str
    contains: str
    fileRegex: str = None
    selectLatestBy: str = "name"
    pollIntervalMs: int = 500
    encoding: str = "utf-8"
    readExisting: bool = False

    def __post_init__(self):
        for value in (self.directory, self.filePattern, self.contains):
            require_text(value)
        if any(c in self.filePattern for c in ("\\", "/", "..")) or re.search(r"[\r\n]", self.contains):
            raise ValueError("Use a filename pattern and single-line contains text.")
        self.selectLatestBy = self.selectLatestBy.lower()
        if self.selectLatestBy not in ("name", "lastwrite"):
            raise ValueError("selectLatestBy must be name or lastWrite.")
        if type(self.pollIntervalMs) is not int or not 100 <= self.pollIntervalMs <= 60000:
            raise ValueError("pollIntervalMs must be 100 to 60000.")
        if type(self.readExisting) is not bool:
            raise ValueError("readExisting must be true or false.")
        codecs.getincrementaldecoder(self.encoding)()
        b"".decode(self.encoding)
        self.pattern = re.compile(self.fileRegex, re.I) if self.fileRegex else None


def require_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text in the machine profile.")


@dataclass
class Step:
    title: str
    tasks: list
    requireWwid: bool = True
    wwidInstruction: str = "Please resolve accordingly and enter your 8-digit WWID before continuing."
    actions: dict = field(default_factory=dict)
    next: object = None
    onError: str = None
    confirmText: str = "Confirm"

    def __post_init__(self):
        require_text(self.title)
        require_text(self.confirmText)
        if type(self.requireWwid) is not bool or not isinstance(self.wwidInstruction, str):
            raise ValueError("Use true or false for requireWwid and text for wwidInstruction.")
        if not isinstance(self.tasks, list) or not self.tasks:
            raise ValueError("At least one manual task is required.")
        ids = set()
        for task in self.tasks:
            if not isinstance(task, dict) or set(task) != {"id", "instruction"}:
                raise ValueError("Only manual tasks with id and instruction are supported.")
            require_text(task["id"])
            require_text(task["instruction"])
            ids.add(task["id"].casefold())
        if len(ids) != len(self.tasks):
            raise ValueError("Duplicate task ID.")

    def destination(self, result=None):
        if not isinstance(self.next, dict):
            return self.next
        if not isinstance(result, str) or result not in self.next:
            raise ValueError("Action returned an unknown route.")
        return self.next[result]


@dataclass
class Profile(Step):
    logFile: LogFile = None
    correlationField: str = None
    steps: dict = field(default_factory=dict)
    logsDirectory: str = None
    demo: bool = None
    preview: bool = None
    fontFamily: str = "Segoe UI"
    fontSize: float = 20
    titleFontSize: float = None
    wwidAutofillMinutes: int = 30

    def __post_init__(self):
        super().__post_init__()
        if not isinstance(self.steps, dict) or "start" in self.steps:
            raise ValueError("steps must be an object. The first popup is already named start.")
        raw = self.steps
        self.steps = {}
        for name, data in raw.items():
            require_text(name)
            self.steps[name] = Step(**{"requireWwid": self.requireWwid,
                                      "wwidInstruction": self.wwidInstruction, **data})
        for name, step in self.all_steps().items():
            if not isinstance(step.actions, dict):
                raise ValueError("actions must be an object.")
            if name != "start" and "onDetection" in step.actions:
                raise ValueError("Only the start popup receives log detections.")
            if isinstance(step.next, dict):
                if not step.next or "afterConfirmation" not in step.actions:
                    raise ValueError("Named routes require an afterConfirmation action.")
                for route in step.next:
                    require_text(route)
                targets = step.next.values()
            else:
                targets = [step.next]
            if step.onError is not None and "afterConfirmation" not in step.actions:
                raise ValueError("onError requires an afterConfirmation action.")
            for target in [*targets, step.onError]:
                if target is not None and (not isinstance(target, str) or target not in self.all_steps()):
                    raise ValueError(f"Unknown next step in {name}: {target}")
        if self.correlationField not in (None, "Path", "Line"):
            raise ValueError("Log correlationField must be Path or Line.")
        require_text(self.fontFamily)
        if self.logsDirectory is not None:
            require_text(self.logsDirectory)
        if self.titleFontSize is None:
            self.titleFontSize = self.fontSize * 3.8
        for size in (self.fontSize, self.titleFontSize):
            if type(size) not in (int, float) or not math.isfinite(size) or size <= 0:
                raise ValueError("Font sizes must be positive numbers.")
        if type(self.wwidAutofillMinutes) is not int or self.wwidAutofillMinutes < 0:
            raise ValueError("wwidAutofillMinutes must be a nonnegative integer.")
        if any(v is not None and type(v) is not bool for v in (self.demo, self.preview)):
            raise ValueError("demo and preview must be true, false or null.")

    def all_steps(self):
        return {"start": self, **self.steps}

    def step(self, name):
        return self if name == "start" else self.steps[name]

    def output(self, base):
        path = (base / os.path.expandvars(self.logsDirectory) if self.logsDirectory
                else Path(os.environ["LOCALAPPDATA"]) / "OneClickReminder")
        if self.demo:
            path /= "demo"
        if self.preview:
            path /= "preview"
        return path if self.logsDirectory else path / "logs"


def read_profile(path, demo=False, preview=False):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or "logFile" not in data or "trigger" in data:
        raise ValueError("This version requires a logFile profile with manual tasks.")
    profile = Profile(logFile=LogFile(**data.pop("logFile")), **data)
    if profile.demo is None:
        profile.demo = demo
    if profile.preview is None:
        profile.preview = preview
    return profile


def adjacent(base):
    paths = [p for p in base.glob("*.json") if p.is_file()]
    if len(paths) != 1:
        raise ValueError("Keep exactly one machine JSON beside OneClickReminder.exe.")
    return paths[0]
