"""Private contract objects. No public URL or download access is exposed."""

from pathlib import Path

from app.core.config import get_supabase_settings
from app.integrations.supabase.client import get_supabase_client


class ContractStorage:
    def __init__(self, client=None):
        self.bucket = "contracts"
        self.client = client

    def _sdk(self):
        return self.client if self.client is not None else get_supabase_client()

    def ensure_private(self) -> None:
        if get_supabase_settings().private_bucket != self.bucket:
            raise ValueError("Contract bucket configuration mismatch")
        bucket = self._sdk().storage.get_bucket(self.bucket)
        if bucket.id != self.bucket or bucket.public is not False:
            raise ValueError("Contract bucket must be private")

    def upload(self, storage_path: str, local_path: Path, content_type: str) -> None:
        with local_path.open("rb") as source:
            self._sdk().storage.from_(self.bucket).upload(
                storage_path,
                source,
                file_options={"content-type": content_type, "upsert": "false"},
            )

    def remove(self, storage_path: str) -> None:
        # Removal is scoped to exactly the newly generated object, never a prefix/bucket.
        self._sdk().storage.from_(self.bucket).remove([storage_path])

    def download(self, storage_path: str, expected_size: int | None = None) -> bytes:
        """Keep the OCR call signature; workers additionally verify immutable source size."""
        from app.integrations.contract_files import MAX_FILE_BYTES

        if expected_size is not None and not 1 <= expected_size <= MAX_FILE_BYTES:
            raise ValueError("Invalid stored size")
        data = self._sdk().storage.from_(self.bucket).download(storage_path)
        if (not isinstance(data, bytes) or not 1 <= len(data) <= MAX_FILE_BYTES
            or (expected_size is not None and len(data) != expected_size)):
            raise ValueError("Stored size differs from immutable upload metadata")
        return data
