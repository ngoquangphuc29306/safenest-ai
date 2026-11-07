"""One bounded, fenced RPC. Explicit local client only; no singleton or table reads."""

import json
from urllib.parse import urlsplit

import httpx
from postgrest.exceptions import APIError
from pydantic import ValidationError
from yarl import URL

from app.integrations.ai.provenance import report_digest
from app.schemas.citation_evidence import FrozenCitationContext
from app.schemas.legal_registry import MAX_REGISTRY_BYTES, RegistryEnvelope, RegistryScope


class RegistryReadError(RuntimeError):
    """Internal safe reason, not a new HTTP/review error code. Never carries data."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__("Trusted registry read failed: " + reason)


class RegistryTransportError(RegistryReadError):
    def __init__(self):
        super().__init__("transport_failure")


class LegalRegistryRepository:
    def __init__(self, client):
        # Ambient APP_ENV flags or a caller's policy JSON cannot prove dev safety.
        # B2 also requires the DB's disposable name/GUC inside the fenced RPC.
        endpoint = getattr(client, "supabase_url", None)
        if isinstance(endpoint, (URL, httpx.URL)):
            # Confirmed in supabase 2.33.0 source: supabase_url is yarl.URL.
            endpoint = str(endpoint)
        try:
            parsed = urlsplit(endpoint) if isinstance(endpoint, str) else None
            valid = (
                parsed is not None
                and parsed.scheme in {"http", "https"}
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
                and parsed.path in {"", "/"}
            )
            if parsed is not None:
                valid = valid and (parsed.port is None or 1 <= parsed.port <= 65535)
        except ValueError:
            valid = False
        if not valid:
            raise RegistryReadError("nonlocal_client")
        self.client = client

    def read(self, scope: RegistryScope) -> RegistryEnvelope:
        try:
            raw = (
                self.client.rpc(
                    "read_trusted_registry_b2",
                    {
                        "p_job_id": str(scope.job_id),
                        "p_lease_token": str(scope.lease_token),
                        "p_execution_id": str(scope.execution_id),
                    },
                )
                .execute()
                .data
            )
        except httpx.TransportError:
            raise RegistryTransportError() from None
        except APIError:
            raise RegistryReadError("database_failure") from None
        except (ValueError, AttributeError):
            raise RegistryReadError("malformed_response") from None
        try:
            encoded = json.dumps(
                raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
            if len(encoded) > MAX_REGISTRY_BYTES + 8192:
                raise RegistryReadError("response_too_large")
            if isinstance(raw, dict) and raw.get("payload") is not None:
                payload = json.dumps(
                    raw["payload"],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
                if len(payload) > MAX_REGISTRY_BYTES:
                    raise RegistryReadError("response_too_large")
                # Hash wire values BEFORE Pydantic normalizes dates/timestamps.
                if report_digest(raw["payload"]) != raw.get("payload_digest"):
                    raise RegistryReadError("payload_digest_mismatch")
            if isinstance(raw, dict) and isinstance(raw.get("identity"), dict):
                context = raw["identity"].get("context")
                if not isinstance(context, dict) or set(context) != set(
                    FrozenCitationContext.model_fields
                ):
                    raise RegistryReadError("invalid_context")
            result = RegistryEnvelope.model_validate(raw)
        except (ValidationError, ValueError, TypeError):
            raise RegistryReadError("malformed_response") from None
        if result.outcome not in {"loaded", "not_configured"}:
            if (
                result.identity is not None
                or result.payload is not None
                or result.payload_digest is not None
            ):
                raise RegistryReadError("malformed_response")
            raise RegistryReadError(result.outcome)
        return result
