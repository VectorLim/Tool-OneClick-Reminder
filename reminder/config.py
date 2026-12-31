import codecs
import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Union

from apps import settings
from reminder.formatting import plain


@dataclass
class LogFile:
    directory: str
    filePattern: str
    contains: str = None
    fileRegex: str = None
    selectLatestBy: str = "name"
    pollIntervalMs: int = 500
    encoding: str = "utf-8"
    readExisting: bool = False
    failureLimit: int = 1
    resetContains: str = None

    def __post_init__(self):
        for value in (self.directory, self.filePattern):
            require_text(value)
        if type(self.failureLimit) is not int or self.failureLimit < 1:
            raise ValueError("failureLimit must be a positive integer.")
        if self.contains is None and (self.failureLimit != 1 or self.resetContains is not None):
            raise ValueError("failureLimit and resetContains require logFile.contains.")
        for marker in (self.contains, self.resetContains):
            if marker is not None:
                require_text(marker)
                if re.search(r"[\r\n]", marker):
                    raise ValueError("Use single-line log markers.")
        if any(c in self.filePattern for c in ("\\", "/", "..")):
            raise ValueError("Use a filename pattern.")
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
    instruction: Union[str, list]
    requireWwid: bool = False
    wwidInstruction: str = "Please resolve accordingly and enter your 8-digit WWID before continuing."

    def __post_init__(self):
        require_text(self.title)
        require_text(plain(self.title))
        if type(self.requireWwid) is not bool or not isinstance(self.wwidInstruction, str):
            raise ValueError("Use true or false for requireWwid and text for wwidInstruction.")
        plain(self.wwidInstruction)
        self.instructions = self.instruction if isinstance(self.instruction, list) else [self.instruction]
        if not self.instructions:
            raise ValueError("At least one instruction is required.")
        for text in self.instructions:
            require_text(text)
            require_text(plain(text))


@dataclass
class Profile(Step):
    logFile: LogFile = None
    correlationField: str = None
    steps: dict = field(default_factory=dict)
    logsDirectory: str = None
    demo: bool = None
    preview: bool = None
    fontFamily: str = "Segoe UI"
    fontSize: float = 19
    titleFontSize: float = 36
    wwidAutofillMinutes: int = 30
    app: object = None

    def __post_init__(self):
        super().__post_init__()
        if self.app is not None:
            self.app.validate(self)
        elif self.logFile:
            require_text(self.logFile.contains)
        if not isinstance(self.steps, dict) or {"start", "end"} & self.steps.keys():
            raise ValueError("Use named popups in steps. The names start and end are reserved.")
        self.steps = {name: Step(**data) for name, data in self.steps.items()}
        if self.correlationField not in (None, "Path", "Line"):
            raise ValueError("Log correlationField must be Path or Line.")
        require_text(self.fontFamily)
        if self.logsDirectory is not None:
            require_text(self.logsDirectory)
        for size in (self.fontSize, self.titleFontSize):
            if type(size) not in (int, float) or not math.isfinite(size) or size <= 0:
                raise ValueError("Font sizes must be positive numbers.")
        if type(self.wwidAutofillMinutes) is not int or self.wwidAutofillMinutes < 0:
            raise ValueError("wwidAutofillMinutes must be a nonnegative integer.")
        if any(v is not None and type(v) is not bool for v in (self.demo, self.preview)):
            raise ValueError("demo and preview must be true, false or null.")

    def step(self, name):
        return self if name == "start" else self.steps[name]

    def output(self, base):
        path = base / os.path.expandvars(self.logsDirectory) if self.logsDirectory else base
        if self.demo:
            path /= "demo"
        if self.preview:
            path /= "preview"
        return path


def read_profile(path, demo=False, preview=False):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or "logFile" not in data or "trigger" in data:
        raise ValueError("This version requires a logFile profile with manual tasks.")
    try:
        profile = Profile(logFile=LogFile(**data.pop("logFile")), app=settings(data, path), **data)
    except TypeError as exc:
        raise ValueError(f"Invalid machine profile: {exc}") from exc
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
