from uuid import UUID

from pydantic import TypeAdapter
from starlette.datastructures import UploadFile

from app.integrations.supabase.private_files import PrivateFileStorage
from app.repositories.listing_media import ListingMediaRepository
from app.schemas.listing_media import OwnerMediaPage, PublicImage, PublicImagePage
from app.schemas.private_files import StoredFile, UploadedFile
from app.services.operations import operation
from app.services.private_files import PrivateFileUploader


class ListingMediaService:
    def __init__(self, repository: ListingMediaRepository, storage: PrivateFileStorage):
        self.repository = repository
        self.storage = storage

    def upload(self, actor: UUID, listing_id: UUID, file: UploadFile):
        operation(
            lambda: self.repository.command("get_my_listing", actor, p_listing_id=str(listing_id))
        )

        def reserve(**metadata):
            return self.repository.command(
                "prepare_listing_media", actor, p_listing_id=str(listing_id), **metadata
            )

        def transition(file_id, status):
            return self.repository.command(
                "transition_listing_media",
                actor,
                p_listing_id=str(listing_id),
                p_file_id=str(file_id),
                p_status=status,
            )

        return PrivateFileUploader(
            self.storage, max_bytes=5 * 1024 * 1024, allowed_types={"image/jpeg", "image/png"}
        ).upload(actor, listing_id, file, reserve=reserve, transition=transition)

    def list_owned(self, actor: UUID, listing_id: UUID, limit: int, offset: int):
        def read():
            rows = self.repository.command(
                "list_my_listing_media",
                actor,
                p_listing_id=str(listing_id),
                p_limit=limit + 1,
                p_offset=offset,
            )
            if not isinstance(rows, list) or len(rows) > limit + 1:
                raise ValueError("Invalid owner media page")
            return OwnerMediaPage(
                listing_id=listing_id,
                items=[UploadedFile.model_validate(row) for row in rows[:limit]],
                limit=limit,
                offset=offset,
                has_more=len(rows) > limit,
            )

        return operation(read)

    def list(self, listing_id: UUID):
        def execute():
            rows = self.repository.public("list_public_room_images", listing_id)
            if not isinstance(rows, list) or len(rows) > 30:
                raise ValueError("Invalid image list")
            items = []
            for row in rows:
                if not isinstance(row, dict) or set(row) != {
                    "image_id",
                    "display_order",
                    "alt_text",
                }:
                    raise ValueError("Unexpected image fields")
                image_id = TypeAdapter(UUID).validate_python(row["image_id"])
                items.append(
                    PublicImage(
                        **row, content_url=f"/api/v1/rooms/{listing_id}/images/{image_id}/content"
                    )
                )
            if len({i.image_id for i in items}) != len(items):
                raise ValueError("Duplicate images")
            return PublicImagePage(listing_id=listing_id, items=items)

        return operation(execute)

    def content(self, listing_id: UUID, image_id: UUID, actor: UUID | None = None):
        def execute():
            if actor:
                raw = self.repository.command(
                    "get_owned_listing_media",
                    actor,
                    p_listing_id=str(listing_id),
                    p_file_id=str(image_id),
                )
            else:
                raw = self.repository.public(
                    "get_public_room_image", listing_id, p_image_id=str(image_id)
                )
            row = StoredFile.model_validate(raw)
            if row.resource_id != listing_id or (
                actor and (row.owner_id != actor or row.file_id != image_id)
            ):
                raise ValueError("Unexpected image identity")
            return self._download_checked(row)

        return operation(execute)

    def admin_content(self, actor: UUID, version_id: UUID, image_id: UUID):
        def execute():
            raw = self.repository.command(
                "get_admin_listing_version_image",
                actor,
                p_version_id=str(version_id),
                p_image_id=str(image_id),
            )
            return self._download_checked(StoredFile.model_validate(raw))

        return operation(execute)

    def _download_checked(self, row: StoredFile):
        ext = {"image/jpeg": "jpg", "image/png": "png"}.get(row.detected_content_type)
        if (
            ext is None
            or row.upload_status != "ready"
            or row.size_bytes > 5242880
            or row.storage_path != f"{row.owner_id}/{row.resource_id}/{row.file_id}/source.{ext}"
        ):
            raise ValueError("Unexpected image identity")
        self.storage.ensure_private()
        return row, self.storage.download(row.storage_path, row.size_bytes)
