"""Listing operations keep verified actor IDs separate from client-controlled snapshots."""

from uuid import UUID

from app.repositories.listings import ListingRepository
from app.schemas.listings import (
    ListingDraft,
    ListingPage,
    ListingPatch,
    ListingSummary,
    ManagedListing,
    ManagedVersion,
    ModerationDecision,
    ModerationQueue,
    ModerationQueueItem,
    VersionPage,
)
from app.services.operations import operation


class ListingService:
    def __init__(self, repository: ListingRepository):
        self.repository = repository

    def list(self, actor: UUID, limit: int, offset: int) -> ListingPage:
        def read() -> ListingPage:
            rows = self.repository.list_owned(actor, limit, offset)
            return ListingPage(
                items=[ListingSummary.model_validate(r) for r in rows[:limit]],
                limit=limit,
                offset=offset,
                has_more=len(rows) > limit,
            )

        return operation(read)

    def get(self, actor: UUID, listing_id: UUID) -> ManagedListing:
        def read():
            listing = ManagedListing.model_validate(self.repository.get_owned(actor, listing_id))
            if listing.id != listing_id:
                raise ValueError("Unexpected listing identity")
            return listing

        return operation(read)

    def versions(self, actor: UUID, listing_id: UUID, limit: int, offset: int):
        def read():
            rows = self.repository.command(
                "list_my_listing_versions",
                actor,
                p_listing_id=str(listing_id),
                p_limit=limit + 1,
                p_offset=offset,
            )
            if not isinstance(rows, list):
                raise ValueError("Invalid version page")
            items = [ManagedVersion.model_validate(row) for row in rows]
            return VersionPage(
                listing_id=listing_id,
                items=items[:limit],
                limit=limit,
                offset=offset,
                has_more=len(items) > limit,
            )

        return operation(read)

    def create(self, actor: UUID, body: ListingDraft) -> ManagedListing:
        return self._write("create_my_listing", actor, p_content=body.model_dump(mode="json"))

    def new_version(self, actor: UUID, listing_id: UUID, body: ListingDraft) -> ManagedListing:
        return self._write(
            "create_my_listing_version",
            actor,
            p_listing_id=str(listing_id),
            p_content=body.model_dump(mode="json"),
        )

    def patch(
        self, actor: UUID, listing_id: UUID, version_id: UUID, body: ListingPatch
    ) -> ManagedListing:
        return self._write(
            "patch_my_listing_version",
            actor,
            p_listing_id=str(listing_id),
            p_version_id=str(version_id),
            p_patch=body.model_dump(mode="json", exclude_unset=True),
        )

    def submit(self, actor: UUID, listing_id: UUID, version_id: UUID) -> ManagedListing:
        # New wrapper also validates the parent listing ID from the path.
        return self._write(
            "submit_my_listing_version",
            actor,
            p_listing_id=str(listing_id),
            p_version_id=str(version_id),
        )

    def archive(self, actor: UUID, listing_id: UUID):
        operation(
            lambda: self.repository.command(
                "archive_my_listing", actor, p_listing_id=str(listing_id)
            )
        )

    def visibility(self, actor: UUID, listing_id: UUID, visible: bool) -> ManagedListing:
        return self._write(
            "set_my_listing_visibility", actor, p_listing_id=str(listing_id), p_visible=visible
        )

    def _write(self, name: str, actor: UUID, **parameters) -> ManagedListing:
        def write():
            listing = ManagedListing.model_validate(
                self.repository.command(name, actor, **parameters)
            )
            expected = parameters.get("p_listing_id")
            if expected is not None and listing.id != UUID(expected):
                raise ValueError("Unexpected listing identity")
            return listing

        return operation(write)

    def queue(self, actor: UUID, status: str, limit: int, offset: int) -> ModerationQueue:
        def read() -> ModerationQueue:
            rows = self.repository.queue(actor, status, limit, offset)
            return ModerationQueue(
                items=[ModerationQueueItem.model_validate(r) for r in rows[:limit]],
                limit=limit,
                offset=offset,
                has_more=len(rows) > limit,
            )

        return operation(read)

    def moderate(self, actor: UUID, version_id: UUID, body: ModerationDecision) -> None:
        operation(
            lambda: self.repository.command(
                "moderate_listing_version",
                actor,
                p_version_id=str(version_id),
                p_decision=body.decision,
                p_reason=body.reason,
            )
        )

    def moderation_version(self, actor: UUID, version_id: UUID) -> ManagedVersion:
        def read():
            result = ManagedVersion.model_validate(
                self.repository.command(
                    "get_listing_moderation_version", actor, p_version_id=str(version_id)
                )
            )
            if result.id != version_id:
                raise ValueError("Unexpected version identity")
            return result

        return operation(read)

    def block(self, actor: UUID, listing_id: UUID, hidden: bool, reason: str) -> None:
        operation(
            lambda: self.repository.command(
                "set_listing_admin_block",
                actor,
                p_listing_id=str(listing_id),
                p_hidden=hidden,
                p_reason=reason,
            )
        )
