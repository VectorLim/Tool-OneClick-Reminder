"""Compiled app registrations. JSON selects settings, never an import path."""
from apps import asymtek
from reminder.workflow import END, Node


def settings(data, path):
    if "asymtek" in data:
        return asymtek.Settings(**data.pop("asymtek"), fwmFailureLimit=asymtek.failure_limit(path))
    return None


def workflow(filename):
    return Node("start", END)
