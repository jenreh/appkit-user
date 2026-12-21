"""Run event handlers in tests and read the events they answer with."""

from collections.abc import AsyncIterator
from typing import Any

from reflex.event import EventSpec


async def run_handler(handler: AsyncIterator[Any]) -> list[Any]:
    """Run an event handler to its end and return everything it yielded."""
    return [event async for event in handler]


def toast_text(event: Any) -> str | None:
    """Message of a toast, or None for any other event."""
    if not isinstance(event, EventSpec):
        return None
    call = getattr(dict_of_args(event).get("function"), "_return_expr", None)
    if call is None or "__toast" not in str(call):
        return None
    return call._args[0]  # noqa: SLF001


def redirect_path(event: Any) -> str | None:
    """Target of a redirect, or None for any other event."""
    if not isinstance(event, EventSpec) or event.handler.fn.__qualname__ != "_redirect":
        return None
    return dict_of_args(event)["path"]._var_value  # noqa: SLF001


def dict_of_args(event: EventSpec) -> dict[str, Any]:
    """Arguments of an event by name."""
    return {str(name): value for name, value in event.args}
