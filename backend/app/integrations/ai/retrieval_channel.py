"""Stdlib-only holder for the isolated child's retrieval transport (the child imports this at startup).

Only ``bounded_ai._child`` installs a transport, and only inside the spawned child; in any other process
``current_transport()`` is None and retrieval fails closed. Nothing here can name a database, URL or credential.
"""

from collections.abc import Callable

_transport: Callable[[dict], dict] | None = None


def install_transport(transport: Callable[[dict], dict] | None) -> None:
    global _transport
    _transport = transport


def current_transport() -> Callable[[dict], dict] | None:
    return _transport
