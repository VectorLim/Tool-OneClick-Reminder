"""Compiled app registrations. JSON selects settings, never an import path."""
from apps import asymtek
from examples.chain import sample
from reminder.workflow import END, Node


def settings(data):
    if "asymtek" in data:
        return asymtek.Settings(**data.pop("asymtek"))
    return None


def workflow(filename):
    if filename == "checklist.json":
        return sample.start_node()
    return Node("start", END)
