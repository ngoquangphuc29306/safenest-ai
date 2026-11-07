"""Configured private proof/media bucket, independent of the contracts bucket."""

from pathlib import Path

from app.integrations.supabase.client import get_supabase_client


class PrivateFileStorage:
    def __init__(self, bucket: str):
        self.bucket = bucket

    def ensure_private(self):
        bucket = get_supabase_client().storage.get_bucket(self.bucket)
        if bucket.id != self.bucket or bucket.public is not False:
            raise ValueError("Expected private file bucket")

    def upload(self, path: str, file: Path, content_type: str):
        with file.open("rb") as source:
            get_supabase_client().storage.from_(self.bucket).upload(
                path, source, file_options={"content-type": content_type, "upsert": "false"}
            )

    def remove(self, path: str):
        get_supabase_client().storage.from_(self.bucket).remove([path])

    def download(self, path: str, expected_size: int) -> bytes:
        if not 1 <= expected_size <= 20 * 1024 * 1024:
            raise ValueError("Invalid private file size")
        data = get_supabase_client().storage.from_(self.bucket).download(path)
        if not isinstance(data, bytes) or len(data) != expected_size:
            raise ValueError("Stored file size mismatch")
        return data
