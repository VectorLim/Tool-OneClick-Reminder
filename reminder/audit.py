"""Daily records, including recovery from the original .NET log format."""
import json
import os
import re
import time
from threading import Lock
from datetime import datetime

CHECKED = " | PopupCheck=complete"
ENTRY = re.compile(
    r"^\[([^]]+)\] \[(?:INFO|WARN)\] \[OneClickReminder\] "
    r"(POPUP|RESOLVED|DISMISSED|INTERRUPTED|UNRESOLVED) \| "
    r"(?:.*? \| )?Error=(.+) \| Incident=([0-9a-fA-F-]{36})"
    r"(?: \| Details=.*)?(?: \| State=(ON|OFF))?$")


class Audit:
    def __init__(self, directory):
        self.directory = directory
        self.lock = Lock()

    def write(self, message, level="INFO", when=None):
        now = (when or datetime.now()).astimezone()
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"oneclick-reminder-{now:%Y-%m-%d}.log"
        stamp = now.isoformat(" ", timespec="milliseconds")
        stamp = stamp[:-6] + " " + stamp[-6:]
        body = " ".join(message.splitlines())
        record = f"[{stamp}] [{level}] [OneClickReminder] {body}\r\n".encode()
        for attempt in range(6):
            try:
                with self.lock, path.open("ab", buffering=0) as stream:
                    if stream.write(record) != len(record):
                        raise OSError("Incomplete daily log write.")
                    os.fsync(stream.fileno())
                return
            except OSError:
                if attempt == 5:
                    raise
                time.sleep(.025 * (attempt + 1))

    def start(self, message):
        self.directory.mkdir(parents=True, exist_ok=True)
        active = {}
        closed = set()
        paths = sorted(self.directory.glob("oneclick-reminder-????-??-??.log"), reverse=True)
        for path in paths:
            for line in reversed(path.read_text(encoding="utf-8-sig").splitlines()):
                if line.endswith(CHECKED) and "[INFO] [OneClickReminder] Started (" in line:
                    break
                match = ENTRY.fullmatch(line)
                if not match:
                    continue
                stamp, action, title, key, state = match.groups()
                key = key.lower()
                if action == "POPUP":
                    if state != "OFF" and key not in closed:
                        active[key] = (stamp, title)
                elif state != "ON":
                    closed.add(key)
            else:
                continue
            break
        for key, (stamp, title) in active.items():
            self.write(f"UNRESOLVED | Abrupt stop suspected | WWID=NONE | StartedAt={stamp} | "
                       f"StoppedAt=UNKNOWN | Error={title} | Incident={key} | State=OFF", "WARN")
        self.write(message + CHECKED)

    def show(self, incident):
        if not incident.logged:
            self.write(f"POPUP | {incident.identity} | State=ON", when=incident.shown)
            incident.logged = True

    def finish(self, incident, action, wwid, duration, tasks=None):
        self.show(incident)
        message = f"{action} | WWID={wwid} | Duration={duration} | {incident.identity}"
        if tasks is not None:
            details = dict(OccurredAt=incident.when.isoformat(), Channel="Logfile:" + incident.title,
                           Provider="Logfile", EventId=0, RecordId=incident.number,
                           Correlation=incident.correlation, Occurrences=incident.count, Tasks=tasks,
                           Chain=incident.chain, Step=incident.step)
            if "ShiftCounts" in incident.fields:
                details["ShiftCounts"] = incident.fields["ShiftCounts"]
            message += " | Details=" + json.dumps(details, separators=(",", ":"))
        self.write(message + " | State=OFF", "INFO" if action == "RESOLVED" else "WARN")
