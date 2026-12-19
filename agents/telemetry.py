"""Per-request telemetry. Never log prompts, credentials or connection settings."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

_current = ContextVar("trace", default=None)


@contextmanager
def recording():
    steps = []
    token = _current.set(steps)
    try:
        yield steps
    finally:
        _current.reset(token)


@contextmanager
def step(name, **args):
    start = perf_counter()
    event = {"step": name, "args": args}
    if _current.get() is not None:
        _current.get().append(event)
    try:
        yield event
    except Exception as exc:
        event["error"] = type(exc).__name__
        raise
    finally:
        event["seconds"] = round(perf_counter() - start, 4)


def generate(adapter, messages, phase):
    with step("llm", phase=phase, model=getattr(adapter, "model", None)) as event:
        answer = adapter.generate(messages)
        event["tokens"] = getattr(adapter, "tokens", None)
        return answer


def total_tokens(steps):
    values = [s.get("tokens") for s in steps if s["step"] == "llm"]
    return sum(values) if values and None not in values else None
