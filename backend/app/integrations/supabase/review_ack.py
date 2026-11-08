"""Opt-in LOCAL metadata ACK I/O; never used by production worker automatically.

Cancellation closes HTTP I/O, NOT a promise that PostgreSQL rolled back. Unknown
events retain their identity for explicit same-payload reconciliation in-budget.
No executor threads, candidate payloads, lifecycle calls or synthetic receipts.
"""

import asyncio
import json
import re
from dataclasses import dataclass, field
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import ValidationError

from app.integrations.ai.provenance import MetadataEvent, ProvenanceError
from app.workers.review_deadlines import ReviewDeadline


@dataclass(frozen=True, init=False)
class LocalAckTarget:
    url: str
    database: str
    statement_timeout_ms: int
    key: str = field(repr=False)

    def __init__(self):
        raise ProvenanceError("Owned disposable admission is required")


def _admitted_target(url, key, database, statement_timeout_ms):
    # Private issuance seam, called by the owned-stack gate. Not an OS sandbox
    # against malicious trusted Python importing this module's private names.
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or not parsed.port
        or not re.fullmatch(r"safenest_mvp_validation_[0-9a-f]{32}", database)
        or type(statement_timeout_ms) is not int
        or statement_timeout_ms <= 0
        or not key
    ):
        raise ProvenanceError("Invalid local ACK admission")
    target = object.__new__(LocalAckTarget)
    for name, value in dict(
        url=url.rstrip("/"), database=database, statement_timeout_ms=statement_timeout_ms, key=key
    ).items():
        object.__setattr__(target, name, value)
    return target


class UnknownAckOutcome(ProvenanceError):
    """No raw exception, body, headers, URL or key in this error."""

    def __init__(self, reason):
        if reason not in {"timeout", "transport", "http", "malformed", "late"}:
            raise ValueError("Unknown ACK classification")
        self.reason = reason
        super().__init__("Metadata acknowledgement outcome is unknown")


class BoundedMetadataRepository:
    def __init__(
        self,
        target: LocalAckTarget,
        deadline: ReviewDeadline,
        *,
        request_seconds=2.0,
        transport=None,
    ):
        if not isinstance(target, LocalAckTarget) or not isinstance(deadline, ReviewDeadline):
            raise ProvenanceError("Local target and job deadline are required")
        if request_seconds <= target.statement_timeout_ms / 1000 + 0.05:
            raise ValueError("ACK I/O must reserve the measured SQL timeout")
        self.target, self.deadline = target, deadline
        self.request_seconds, self.transport = request_seconds, transport
        self._scope = None
        self._completed = {}
        self._pending = {}

    @property
    def pending_identities(self):
        return tuple(self._pending)

    def rpc(self, name, **parameters):
        self.deadline.remaining()
        if name != "record_review_component_event" or set(parameters) != {
            "p_job_id",
            "p_lease_token",
            "p_event",
        }:
            raise ProvenanceError("Only metadata events are admitted")
        try:
            scope = (UUID(parameters["p_job_id"]), UUID(parameters["p_lease_token"]))
            event = MetadataEvent.model_validate(parameters["p_event"])
        except (ValueError, TypeError, ValidationError):
            raise ProvenanceError("Invalid metadata ACK envelope") from None
        body = dict(
            p_job_id=str(scope[0]),
            p_lease_token=str(scope[1]),
            p_event=event.model_dump(mode="json"),
        )
        wire = json.dumps(
            body, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        if len(wire) > 10_000 or (self._scope is not None and scope != self._scope):
            raise ProvenanceError("ACK scope or size mismatch")
        self._scope = scope
        identity = (str(event.call_id), event.kind)
        digest = sha256(wire).hexdigest()
        previous = self._completed.get(identity) or (
            self._pending[identity][0] if identity in self._pending else None
        )
        if previous is not None and previous != digest:
            raise ProvenanceError("Conflicting metadata replay")
        budget = self.deadline.remaining(cap=self.request_seconds)
        if budget <= self.target.statement_timeout_ms / 1000 + 0.05:
            raise TimeoutError("Insufficient ACK budget for SQL completion")
        # Even a completed exact replay must recheck SQL's live execution fence.
        # A cached True would hide deletion/lease revocation after the first ACK.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise ProvenanceError("Synchronous worker ACK requires its own event loop")
        self._pending[identity] = (digest, body)
        try:
            accepted = asyncio.run(self._send(wire, budget))
        except (TimeoutError, httpx.TimeoutException):
            raise UnknownAckOutcome("timeout") from None
        except httpx.TransportError:
            raise UnknownAckOutcome("transport") from None
        try:
            self.deadline.remaining()
        except TimeoutError:
            raise UnknownAckOutcome("late") from None
        if accepted is True:
            self._completed[identity] = digest
        self._pending.pop(identity, None)
        return accepted

    async def _send(self, wire, budget):
        async with asyncio.timeout(budget):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(budget),
                trust_env=False,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    self.target.url + "/rest/v1/rpc/record_review_component_event",
                    content=wire,
                    headers={
                        "Authorization": "Bearer " + self.target.key,
                        "apikey": self.target.key,
                        "Content-Type": "application/json",
                    },
                )
                if response.status_code != 200:
                    raise UnknownAckOutcome("http")
                try:
                    result = response.json()
                except ValueError:
                    raise UnknownAckOutcome("malformed") from None
                if type(result) is not bool:
                    raise UnknownAckOutcome("malformed")
                return result

    def reconcile(self, call_id: UUID, kind: str):
        # No automatic retry after timeout; no re-ID or new provider admission.
        # Expired budget refuses BEFORE posting a potentially not-yet-written event.
        self.deadline.remaining()
        pending = self._pending.get((str(call_id), kind))
        if pending is None:
            raise ProvenanceError("Unknown pending ACK identity")
        return self.rpc("record_review_component_event", **pending[1])
