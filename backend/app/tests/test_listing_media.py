"""HTTP/service fakes; actual public eligibility/ownership SQL is covered by 0007 smoke."""

import io
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from pypdf import PdfWriter
from starlette.datastructures import UploadFile

from app.api.v1.endpoints.listing_media import get_media_service
from app.api.v1.endpoints.listings import get_listing_service
from app.core.errors import ApiError
from app.core.private_file_config import PrivateFileSettings
from app.main import app
from app.services.listing_media import ListingMediaService
from app.services.private_files import PrivateFileUploader
from app.tests.test_accounts_listings import ADMIN, AUTH, NOW, OWNER
from app.tests.test_verifications import FakeStorage, api, png  # noqa: F401 -- reused isolated HTTP fixture

LISTING = UUID("67000000-0000-4000-8000-000000000001")
PUBLIC_IMAGE = UUID("67000000-0000-4000-8000-000000000002")
MEDIA_ROOT = f"/api/v1/landlord/listings/{LISTING}/media"


class MediaRepository:
    def __init__(self):
        self.files = {}
        self.calls = []
        self.public_visible = True

    def command(self, name, actor, **p):
        self.calls.append((name, actor, p))
        if str(actor) != OWNER:
            raise ApiError(404, "RESOURCE_NOT_ACCESSIBLE", "Unavailable.")
        if name == "get_my_listing":
            return {"id": str(LISTING)}
        if name == "list_my_listing_media":
            return [
                {
                    k: v
                    for k, v in row.items()
                    if k not in {"owner_id", "resource_id", "storage_path"}
                }
                for row in self.files.values()
                if row["upload_status"] == "ready"
            ][p["p_offset"] : p["p_offset"] + p["p_limit"]]
        if name == "prepare_listing_media":
            ext = "png" if p["p_content_type"] == "image/png" else "jpg"
            row = {
                "file_id": p["p_file_id"],
                "owner_id": OWNER,
                "resource_id": str(LISTING),
                "original_filename": p["p_original_filename"],
                "detected_content_type": p["p_content_type"],
                "size_bytes": p["p_size_bytes"],
                "upload_status": "pending",
                "created_at": NOW,
                "storage_path": f"{OWNER}/{LISTING}/{p['p_file_id']}/source.{ext}",
            }
            self.files[row["file_id"]] = row
            return row
        row = self.files[p["p_file_id"]]
        if name == "transition_listing_media":
            if p["p_status"] == "discard":
                del self.files[p["p_file_id"]]
                return None
            row["upload_status"] = p["p_status"]
        return row

    def public(self, name, listing_id, **p):
        self.calls.append((name, None, p))
        if not self.public_visible or listing_id != LISTING:
            raise ApiError(404, "RESOURCE_NOT_ACCESSIBLE", "Unavailable.")
        if name == "list_public_room_images":
            return [{"image_id": str(PUBLIC_IMAGE), "display_order": 0, "alt_text": "[DEMO]"}]
        return next(iter(self.files.values()))


@pytest.fixture
def media(api):  # noqa: F811 -- pytest injects the imported fixture by name
    client, fake, storage = api
    repo = MediaRepository()
    app.dependency_overrides[get_media_service] = lambda: ListingMediaService(repo, storage)
    app.state.listing_media_settings = PrivateFileSettings(
        enabled=True,
        bucket="demo-listing-media",
        ip_requests=100,
        ip_window_seconds=60,
        user_requests=100,
        user_window_seconds=60,
    )
    return client, fake, storage, repo


def upload(client, data=None):
    return client.post(
        MEDIA_ROOT,
        headers=AUTH,
        files={"file": ("image.png", png() if data is None else data, "image/png")},
    )


def test_owner_media_identifier_survives_reload_and_never_exposes_path(media):
    client, fake, _, _ = media
    identifier = upload(client).json()["file_id"]
    page = client.get(MEDIA_ROOT, headers=AUTH)
    assert page.status_code == 200
    assert page.json()["items"][0]["file_id"] == identifier
    assert not {"storage_path", "owner_id", "resource_id"} & page.json()["items"][0].keys()
    assert client.get(MEDIA_ROOT + "?limit=1&offset=1", headers=AUTH).json()["items"] == []
    assert client.get(MEDIA_ROOT + "?limit=0", headers=AUTH).status_code == 422
    assert client.get(MEDIA_ROOT, headers={"Authorization": "Bearer demo-other"}).status_code == 403
    fake.roles["11000000-0000-4000-8000-000000000002"] = ["landlord"]
    assert client.get(MEDIA_ROOT, headers={"Authorization": "Bearer demo-other"}).status_code == 404
    assert client.get(MEDIA_ROOT).status_code == 401
    assert client.get("/api/v1/landlord/listings/abc/media", headers=AUTH).status_code == 422


def test_media_upload_preview_and_eligible_public_proxy(media):
    client, _, storage, repo = media
    response = upload(client)
    assert response.status_code == 201, response.text
    row = response.json()
    file_id = row["file_id"]
    assert not {"owner_id", "storage_path", "resource_id"} & row.keys()
    preview = client.get(f"{MEDIA_ROOT}/{file_id}/content", headers=AUTH)
    assert preview.status_code == 200 and preview.content == png()
    page = client.get(f"/api/v1/rooms/{LISTING}/images").json()
    assert (
        page["items"][0]["content_url"] == f"/api/v1/rooms/{LISTING}/images/{PUBLIC_IMAGE}/content"
    )
    response = client.get(page["items"][0]["content_url"])
    assert response.status_code == 200 and response.content == png()
    assert response.headers["cache-control"] == "no-store" and len(storage.objects) == 1
    repo.public_visible = False
    assert client.get(page["items"][0]["content_url"]).status_code == 404
    assert client.get(f"/api/v1/rooms/{LISTING}/images").status_code == 404


def test_pdf_valid_but_not_accepted_as_listing_photo(media):
    client, _, storage, repo = media
    writer = PdfWriter()
    writer.add_blank_page(width=20, height=20)
    source = io.BytesIO()
    writer.write(source)
    assert upload(client, source.getvalue()).status_code == 415
    assert not storage.objects and not repo.files


def test_media_size_limit_and_empty_file(media):
    client, _, storage, repo = media
    assert upload(client, b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert upload(client, b"").status_code == 422
    assert not storage.objects and not repo.files


def test_media_owner_role_and_uuid_validation(media):
    client, fake, storage, repo = media
    assert client.post(MEDIA_ROOT, content=b"bad").status_code == 401
    fake.roles["11000000-0000-4000-8000-000000000002"] = ["landlord"]
    response = client.post(
        MEDIA_ROOT, headers={"Authorization": "Bearer demo-other"}, files={"file": ("x.png", png())}
    )
    assert response.status_code == 404
    assert client.get("/api/v1/rooms/abc/images").status_code == 422
    assert not storage.calls and not repo.files


def test_private_uploader_reads_bounded_chunks_before_any_remote_write():
    class Source(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 65536
            return super().read(size)

    storage = FakeStorage()
    uploader = PrivateFileUploader(storage, max_bytes=10, allowed_types={"image/png"})
    with pytest.raises(ApiError) as captured:
        uploader.upload(
            UUID(OWNER),
            LISTING,
            UploadFile(Source(b"x" * 100)),
            reserve=lambda **kw: None,
            transition=lambda *a: None,
        )
    assert captured.value.status_code == 413 and not storage.calls


def test_unexpected_public_storage_path_never_downloaded(media):
    client, _, storage, repo = media
    assert upload(client).status_code == 201
    next(iter(repo.files.values()))["storage_path"] = "another-owner/private.pdf"
    before = len(storage.calls)
    response = client.get(f"/api/v1/rooms/{LISTING}/images/{PUBLIC_IMAGE}/content")
    assert response.status_code == 500 and len(storage.calls) == before
    assert "another-owner" not in response.text


def test_json_limit_does_not_intercept_valid_media_multipart(media):
    client, _, _, _ = media
    # Oversized relative to the JSON cap but under multipart cap; malformed bytes reach the file validator.
    response = upload(client, b"x" * (300 * 1024))
    assert response.status_code == 415


def test_media_feature_disabled_blocks_before_body(media):
    client, _, storage, _ = media
    app.state.listing_media_settings = PrivateFileSettings()
    assert client.post(MEDIA_ROOT, headers=AUTH, content=b"bad").status_code == 503
    assert not storage.calls


def test_archive_http_uses_verified_actor_and_no_owner_body(media):
    client, _, _, _ = media
    service = SimpleNamespace(archive=MagicMock())
    app.dependency_overrides[get_listing_service] = lambda: service
    response = client.delete(f"/api/v1/landlord/listings/{LISTING}", headers=AUTH)
    assert response.status_code == 204 and response.content == b""
    service.archive.assert_called_once_with(UUID(OWNER), LISTING)
    assert client.delete(f"/api/v1/landlord/listings/{LISTING}").status_code == 401


def test_archive_system_failure_is_safe_envelope(media):
    client, _, _, _ = media
    service = SimpleNamespace(archive=MagicMock(side_effect=RuntimeError("private-object-path")))
    app.dependency_overrides[get_listing_service] = lambda: service
    response = client.delete(f"/api/v1/landlord/listings/{LISTING}", headers=AUTH)
    assert response.status_code == 500 and "private-object-path" not in response.text
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


VERSION = UUID("67000000-0000-4000-8000-000000000003")
ADMIN_AUTH = {"Authorization": "Bearer demo-admin"}
ADMIN_URL = f"/api/v1/admin/listing-versions/{VERSION}/images/{PUBLIC_IMAGE}/content"


class AdminImageRepository:
    def __init__(self, **overrides):
        self.calls = []
        self.error = None
        self.row = {
            "file_id": str(PUBLIC_IMAGE),
            "owner_id": OWNER,
            "resource_id": str(LISTING),
            "original_filename": "image.png",
            "detected_content_type": "image/png",
            "size_bytes": len(png()),
            "upload_status": "ready",
            "created_at": NOW,
            "storage_path": f"{OWNER}/{LISTING}/{PUBLIC_IMAGE}/source.png",
        } | overrides

    def command(self, name, actor, **p):
        self.calls.append((name, actor, p))
        if self.error:
            raise self.error
        return self.row


@pytest.fixture
def admin_media(media):
    client, _, storage, _ = media
    repo = AdminImageRepository()
    app.dependency_overrides[get_media_service] = lambda: ListingMediaService(repo, storage)
    storage.objects[repo.row["storage_path"]] = png()
    return client, storage, repo


def test_admin_reads_submitted_version_image_bytes(admin_media):
    client, storage, repo = admin_media
    response = client.get(ADMIN_URL, headers=ADMIN_AUTH)
    assert response.status_code == 200 and response.content == png()
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert repo.calls == [
        (
            "get_admin_listing_version_image",
            UUID(ADMIN),
            {"p_version_id": str(VERSION), "p_image_id": str(PUBLIC_IMAGE)},
        )
    ]


@pytest.mark.parametrize("headers", [AUTH, {"Authorization": "Bearer demo-other"}])
def test_non_admin_cannot_read_admin_image_and_nothing_is_called(admin_media, headers):
    client, storage, repo = admin_media
    assert client.get(ADMIN_URL, headers=headers).status_code == 403
    assert client.get(ADMIN_URL).status_code == 401
    assert not repo.calls and not storage.calls


def test_admin_image_not_found_maps_to_404(admin_media):
    client, storage, repo = admin_media
    repo.error = ApiError(404, "RESOURCE_NOT_ACCESSIBLE", "Unavailable.")
    response = client.get(ADMIN_URL, headers=ADMIN_AUTH)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_ACCESSIBLE"
    assert not storage.calls


@pytest.mark.parametrize(
    "bad",
    [
        {"storage_path": "another-owner/private.png"},
        {"detected_content_type": "application/pdf"},
        {"size_bytes": 5242881},
        {"upload_status": "pending"},
    ],
)
def test_admin_image_bad_projection_never_downloaded(admin_media, bad):
    client, storage, repo = admin_media
    repo.row.update(bad)
    response = client.get(ADMIN_URL, headers=ADMIN_AUTH)
    assert response.status_code == 500 and not storage.calls
    assert "another-owner" not in response.text


def test_admin_image_flag_off_and_bad_ids(admin_media):
    client, storage, repo = admin_media
    assert (
        client.get(
            f"/api/v1/admin/listing-versions/abc/images/{PUBLIC_IMAGE}/content",
            headers=ADMIN_AUTH,
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"/api/v1/admin/listing-versions/{VERSION}/images/abc/content", headers=ADMIN_AUTH
        ).status_code
        == 422
    )
    app.state.listing_media_settings = PrivateFileSettings()
    response = client.get(ADMIN_URL, headers=ADMIN_AUTH)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "FEATURE_NOT_ENABLED"
    assert not repo.calls and not storage.calls
