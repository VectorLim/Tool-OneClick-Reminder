"""Combined DWV/FWM escalation, using machine-local time and OneClick's own audit."""
from datetime import datetime, timedelta
from threading import Lock


class ShiftCounter:
    def __init__(self, settings, audit=None):
        self.audit = audit
        self.lock = Lock()
        self.hour, self.minute = map(int, settings.shiftStart.split(":"))
        self.duration = timedelta(hours=settings.shiftHours)
        self.failure_limit = settings.shiftFailureLimit
        self.setup_limit = settings.promptedSetupLimit
        now = datetime.now()
        self.start = self.shift_start(now)
        self.dwv = self.fwm = self.setups = 0
        if audit:
            # A night shift may span two daily files. Never replay Fluidmove logs.
            prefix = f"[OneClickReminder] {self.prefix}"
            for day in sorted({self.start.date(), now.date()}):
                path = audit.directory / f"oneclick-reminder-{day}.log"
                try:
                    with path.open(encoding="utf-8-sig") as stream:
                        for line in stream:
                            if prefix in line:
                                # Earlier builds also logged the event type on each row.
                                self._increment(line.rsplit(" | ", 1)[-1].strip())
                except FileNotFoundError:
                    continue

    @property
    def prefix(self):
        return f"SHIFT | {self.start:%Y-%m-%d %H:%M} | "

    @property
    def failures(self):
        return self.dwv + self.fwm

    @property
    def summary(self):
        return f"DWV: {self.dwv}   FWM: {self.fwm}"

    def _increment(self, event):
        if event == "DWV":
            self.dwv += 1
        elif event == "FWM":
            self.fwm += 1
        elif event == "Prompted Setup":
            self.setups += 1
        else:
            raise ValueError("Unknown Asymtek shift event.")

    def shift_start(self, now):
        anchor = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        return anchor + ((now - anchor) // self.duration) * self.duration

    def _roll(self, now):
        start = self.shift_start(now)
        if start != self.start:
            self.start = start
            self.dwv = self.fwm = self.setups = 0

    def record(self, event):
        with self.lock:
            now = datetime.now()
            self._roll(now)
            self._increment(event)
            if self.audit:
                self.audit.write(f"{self.prefix}{self.failures}/{self.setups} | {self.summary} | {event}",
                                 when=now)
            return self.setups >= self.setup_limit

    def locked(self):
        with self.lock:
            self._roll(datetime.now())
            return self.setups >= self.setup_limit

    def direct(self):
        with self.lock:
            self._roll(datetime.now())
            return self.failures >= self.failure_limit
