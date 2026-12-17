"""Load only explicitly selected, trusted machine functions from beside the EXE."""
import re
import types
from dataclasses import dataclass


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


def action_path(base, file):
    path = (base / file).resolve(strict=True)
    if path.parent != base.resolve():
        raise ValueError("Action modules must be beside the EXE.")
    return path


def local_functions(base):
    modules = {}

    def resolve(file, function):
        if file not in modules:
            path = action_path(base, file)
            module = types.ModuleType(path.stem)
            module.__file__ = str(path)
            # Compile the current file directly, without creating stale .pyc files.
            exec(compile(path.read_bytes(), str(path), "exec"), vars(module))
            modules[file] = module
        return getattr(modules[file], function, None)

    return resolve


def bindings(profile):
    for step, spec in profile.all_steps().items():
        for event, name in step_bindings(spec):
            yield (step, event), name


def step_bindings(profile):
    if not isinstance(profile.actions, dict):
        raise ValueError("actions must map event names to registered functions.")
    for event, name in profile.actions.items():
        if event not in ("onDetection", "afterConfirmation"):
            raise ValueError(f"Unknown machine action event: {event}")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_]\w*\.py:[A-Za-z_]\w*", name):
            raise ValueError(f"Expected filename.py:function for {event}.")
        yield event, name


class Actions:
    def __init__(self, profile, resolve):
        self.profile = profile
        self.handlers = {}
        for event, name in bindings(profile):
            if profile.demo or profile.preview:
                continue
            handler = resolve(*name.split(":"))
            if not callable(handler):
                raise ValueError(f"Missing machine action {name}")
            self.handlers[event] = (name, handler)

    def run(self, event, item, audit):
        name, function = self.handlers[item.step, event]
        context = ActionContext(event, item.key, item.title, item.path, item.line, item.count,
                                item.step, item.chain)
        record = f"Action={name} | Event={event} | Incident={item.key} | Step={item.step} | Chain={item.chain}"
        audit.write("ACTION_START | " + record)
        try:
            result = function(context)
            target = self.profile.step(item.step).destination(result) if event == "afterConfirmation" else None
        except (Exception, SystemExit) as exc:
            # Never retry a click automatically. Its effect may already have occurred.
            error = f"ACTION_FAILED | {record} | {type(exc).__name__}"
            audit.write(error, "ERROR")
            raise ValueError(error) from exc
        audit.write(f"ACTION_DONE | {record} | Next={target}")
        return target
