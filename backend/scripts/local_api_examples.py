"""Selected schema-validated synthetic LOCAL HTTP examples; never request headers."""

import json
import re
from urllib.parse import urlsplit

from app.core.errors import ErrorEnvelope
from app.schemas.contracts import ContractCreated
from app.schemas.reviews import ContractReviewResponse
from app.schemas.rooms import RoomPage

MODELS = {
    model.__name__: model
    for model in (ErrorEnvelope, ContractCreated, ContractReviewResponse, RoomPage)
}
FORBIDDEN = {
    "access_token",
    "refresh_token",
    "password",
    "storage_path",
    "service_role_key",
    "phone",
    "address_line",
    "latitude",
    "longitude",
}
UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


class LocalApiExamples:
    def __init__(self):
        self.cases = []
        self.ids = {}

    def normalize(self, value):
        if isinstance(value, dict):
            if FORBIDDEN & value.keys():
                raise ValueError("Sensitive field in example")
            return {key: self.normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.normalize(item) for item in value]
        if isinstance(value, str):

            def substitute(match):
                identity = match.group(0)
                if identity not in self.ids:
                    self.ids[identity] = f"00000000-0000-4000-8000-{len(self.ids) + 1:012d}"
                return self.ids[identity]

            value = UUID_PATTERN.sub(substitute, value)
            if re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value
            ):
                return "2026-10-29T00:00:00Z"
        return value

    def record(self, name, method, path, response, model):
        target = urlsplit(str(response.request.url))
        if target.scheme != "http" or target.hostname != "127.0.0.1":
            raise ValueError("Only owned local HTTP examples allowed")
        body = MODELS[model].model_validate(response.json()).model_dump(mode="json")
        self.cases.append(
            self.normalize(
                {
                    "name": name,
                    "method": method,
                    "path": path,
                    "response_schema": model,
                    "response": {
                        "status": response.status_code,
                        "headers": {
                            key: response.headers[key]
                            for key in ("content-type", "location", "retry-after")
                            if key in response.headers
                        },
                        "body": body,
                    },
                }
            )
        )

    def write(self, path):
        if path.is_symlink() or path.is_junction() or len(self.cases) < 5:
            raise ValueError("Complete safe example set required")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "evidence": "observed_on_owned_disposable_local_stack",
                    "notice": "Synthetic local HTTP only. UUIDs/timestamps replaced. MOCK AI is not legal analysis. No tokens or request headers retained.",
                    "cases": self.cases,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
