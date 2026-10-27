"""Private contract objects. No public URL or download access is exposed."""

from pathlib import Path

from app.core.config import get_supabase_settings
from app.integrations.supabase.client import get_supabase_client


class ContractStorage:
    def __init__(self):
        self.bucket = "contracts"

    def ensure_private(self) -> None:
        if get_supabase_settings().private_bucket != self.bucket:
            raise ValueError("Contract bucket configuration mismatch")
        bucket = get_supabase_client().storage.get_bucket(self.bucket)
        if bucket.id != self.bucket or bucket.public is not False:
            raise ValueError("Contract bucket must be private")

    def upload(self, storage_path: str, local_path: Path, content_type: str) -> None:
        with local_path.open("rb") as source:
            get_supabase_client().storage.from_(self.bucket).upload(
                storage_path,
                source,
                file_options={"content-type": content_type, "upsert": "false"},
            )

    def download(self, storage_path: str) -> bytes:
        """Read one caller-authorized private object. Never issue a public URL."""
        data = get_supabase_client().storage.from_(self.bucket).download(storage_path)
        if not isinstance(data, bytes):
            raise ValueError("Unexpected private storage response")
        return data

    def remove(self, storage_path: str) -> None:
        # Removal is scoped to exactly the newly generated object, never a prefix/bucket.
        get_supabase_client().storage.from_(self.bucket).remove([storage_path])
