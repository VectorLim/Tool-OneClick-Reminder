"""Offline demonstration. No machine access or mouse input."""
_previous_chain = None
_attempt = 0


def check(context):
    global _previous_chain, _attempt
    if _previous_chain != context.chain_id:
        _previous_chain = context.chain_id
        _attempt = 0
    _attempt += 1
    if _attempt == 1:
        raise RuntimeError("Simulated failure")
    return "repeat" if _attempt == 2 else "done"
