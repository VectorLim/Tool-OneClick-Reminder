"""A compiled example with no machine input. Each loop waits for the operator."""
from reminder.workflow import END, Node


def start_node():
    start = Node("start")
    attempts = {}

    def check(context):
        attempt = attempts.get(context.chain_id, 0) + 1
        if attempt == 1:
            attempts[context.chain_id] = attempt
            raise RuntimeError("Simulated failure")
        if attempt == 2:
            attempts[context.chain_id] = attempt
            return start
        del attempts[context.chain_id]
        return END

    retry = Node("retry", action=check)
    retry.on_error = retry
    start.next = Node("verify", action=check, on_error=retry)
    return start
