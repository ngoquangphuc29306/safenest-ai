"""Operator-selected adapter factory; never accept a module path from an HTTP request."""

import importlib
import re

from app.integrations.ai.adapter import AIAdapter, MockAIAdapter


def create_adapter(*, demo: bool, app_env: str, factory: str = "") -> AIAdapter:
    if demo:
        if app_env != "development":
            raise ValueError("Mock AI is restricted to development")
        return MockAIAdapter()
    if not re.fullmatch(
        r"app\.integrations\.ai\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*", factory
    ):
        raise ValueError("A trusted application adapter factory is required")
    module, name = factory.split(":")
    adapter = getattr(importlib.import_module(module), name)()
    if isinstance(adapter, MockAIAdapter):
        raise ValueError("Mock AI requires explicit demo mode")
    if not callable(getattr(adapter, "analyze", None)):
        raise ValueError("Factory must return an AI adapter")
    return adapter
