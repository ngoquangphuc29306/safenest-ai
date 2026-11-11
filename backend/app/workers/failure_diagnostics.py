"""Safe, structured description of an unexpected pipeline exception.

Allowed content: exception class names, an error code the exception itself carries (SQLSTATE / PGRST / UPPER_SNAKE code), the pydantic model
and error TYPES/field names that rejected a value, and the code location (file:line:function). NEVER exception messages, inputs, payloads,
provider output, contract text or secrets. The isolated child may send such a description to the parent; the parent re-sanitizes it with
``clean`` and trusts nothing it did not build itself.
"""

from __future__ import annotations

import json
import logging
import re
import traceback
from pathlib import Path

from pydantic import ValidationError

from app.integrations.supabase.errors import error_metadata

MAX_CHAIN = 4
MAX_ERRORS = 10
MAX_FACTS = 12
_CLASS = re.compile(r"[A-Za-z_][\w.<>]{0,119}")  # '<locals>' appears in the qualname of function-local classes
_WHERE = re.compile(r"[\w.\-]{1,100}:\d{1,6}:[\w<>.]{1,100}")
_CODE = re.compile(r"[A-Z][A-Z0-9_]{2,63}|[0-9A-Z]{5}|PGRST\d{3}")
_FIELD = re.compile(r"[a-z_][a-z0-9_]{0,40}")
_ERROR_TYPE = re.compile(r"[a-z_][a-z0-9_.]{0,60}")
_MODEL = re.compile(r"[A-Za-z_][\w]{0,60}")
_CATEGORY = re.compile(r"[a-z][a-z0-9_]{2,63}")  # e.g. the provider-failure category of an OCR error


def _facts(raw: object) -> dict:
    """Named counts and booleans an exception chooses to carry (for example page-level counts of a failed invariant); nothing else survives."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, value in list(raw.items())[:MAX_FACTS]:
        if isinstance(name, str) and _FIELD.fullmatch(name) and (type(value) is bool or (type(value) is int and 0 <= value <= 1_000_000)):
            out[name] = value
    return out


def _one(exc: BaseException) -> dict:
    name = f"{type(exc).__module__}.{type(exc).__qualname__}"
    if len(name) > 120:  # keep the tail: the class name matters more than the package path
        tail = name[-120:]
        name = tail[re.search(r"[A-Za-z_]", tail).start():]
    item = {"class": name}
    frames = traceback.extract_tb(exc.__traceback__)
    if frames:
        frame = frames[-1]
        item["where"] = f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
    if isinstance(exc, ValidationError):
        item["model"] = exc.title
        item["errors"] = [
            {"type": str(error["type"]), "loc": [part if isinstance(part, str) and _FIELD.fullmatch(part) else "*" for part in error["loc"]][:6]}
            for error in exc.errors(include_input=False, include_url=False, include_context=False)[:MAX_ERRORS]
        ]
    first = exc.args[0] if exc.args else None
    code = first if isinstance(first, str) and _CODE.fullmatch(first) else error_metadata(exc)["error_code"]
    if code:
        item["code"] = code
    category = getattr(exc, "category", None)
    if isinstance(category, str) and _CATEGORY.fullmatch(category):
        item["category"] = category
    facts = _facts(getattr(exc, "facts", None))
    if facts:
        item["facts"] = facts
    if type(getattr(exc, "retryable", None)) is bool:
        item["retryable"] = exc.retryable
    return item


def describe(exc: BaseException) -> list[dict]:
    """The exception and its cause/context chain (at most MAX_CHAIN), innermost cause last."""
    chain, seen, current = [], set(), exc
    while current is not None and len(chain) < MAX_CHAIN and id(current) not in seen:
        seen.add(id(current))
        chain.append(_one(current))
        current = current.__cause__ or current.__context__
    return clean(chain)


def clean(raw: object) -> list[dict]:
    """Rebuilds a description from untrusted JSON, keeping only values that match the strict patterns above."""
    out = []
    for entry in (raw if isinstance(raw, list) else [])[:MAX_CHAIN]:
        if not isinstance(entry, dict):
            continue
        item = {}
        for key, pattern in (("class", _CLASS), ("where", _WHERE), ("code", _CODE), ("model", _MODEL), ("category", _CATEGORY)):
            value = entry.get(key)
            if isinstance(value, str) and pattern.fullmatch(value):
                item[key] = value
        if type(entry.get("retryable")) is bool:
            item["retryable"] = entry["retryable"]
        facts = _facts(entry.get("facts"))
        if facts:
            item["facts"] = facts
        errors = []
        for error in (entry.get("errors") if isinstance(entry.get("errors"), list) else [])[:MAX_ERRORS]:
            if isinstance(error, dict) and isinstance(error.get("type"), str) and _ERROR_TYPE.fullmatch(error["type"]):
                loc = [p for p in error.get("loc", []) if isinstance(p, str) and (p == "*" or _FIELD.fullmatch(p))][:6] \
                    if isinstance(error.get("loc"), list) else []
                errors.append({"type": error["type"], "loc": loc})
        if errors:
            item["errors"] = errors
        if item:
            out.append(item)
    return out


def log_failure(logger: logging.Logger, review_id: object, phase: str, description: list[dict]) -> None:
    """One line, ``PIPELINE_DIAGNOSTIC {json}``; the owner-run tools collect it from the worker's output."""
    logger.warning("PIPELINE_DIAGNOSTIC %s", json.dumps(
        {"review_id": str(review_id), "phase": phase, "chain": description}, ensure_ascii=True, separators=(",", ":")))
