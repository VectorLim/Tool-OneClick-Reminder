"""Shared confirmation workflow for log-triggered desktop automation."""
import threading

from reminder.workflow import ActionWarning, END, Node


class NavigationBlocked(ActionWarning):
    """A foreground obstruction requires operator intervention, not a retry."""


class Automation:
    def __init__(self, settings, ui):
        self.settings = settings
        self.ui = ui
        self.caught_up = threading.Event()

    def workflow(self, audit, stop, preview_run=False):
        def guard():
            if stop.is_set():
                raise ActionWarning("Application is stopping.")
            if not preview_run and (not self.caught_up.wait(1) or stop.is_set()):
                raise ActionWarning("Wait for log monitoring to resume, then click Confirm.")
            self.check_ready()

        def redirect(context):
            def record(message):
                audit.write(f"REDIRECT | Incident={context.incident_id} | {message}")

            # Require a fresh poll after Confirm, except when no monitor is running.
            self.caught_up.clear()
            self.on_confirm(context, guard, record, stop)

        start = Node("start", END, action=redirect)
        start.on_error = start
        return start

    def check_ready(self):
        """Raise ActionWarning if machine state no longer permits navigation."""

    def on_confirm(self, context, guard, record, stop):
        self.ui.redirect(guard, record)
