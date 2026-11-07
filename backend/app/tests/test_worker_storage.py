"""Pinned Storage SDK returns bytes, with an immutable metadata length check."""

import httpx
import pytest
from supabase import ClientOptions, create_client

from app.integrations.supabase.contract_storage import ContractStorage


@pytest.mark.parametrize(
    "data,expected,valid", [(b"abc", 3, True), (b"abcd", 3, False), (b"", 3, False)]
)
def test_download_uses_private_contract_bucket_and_checks_actual_size(data, expected, valid):
    def handle(request):
        assert request.method == "GET"
        assert "/contracts/owner/id/source.jpg" in request.url.path
        assert request.headers["authorization"] == "Bearer fake-service-key"
        return httpx.Response(200, content=data)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        client = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http, auto_refresh_token=False, persist_session=False
            ),
        )
        storage = ContractStorage(client)
        if valid:
            assert storage.download("owner/id/source.jpg", expected) == data
        else:
            with pytest.raises(ValueError):
                storage.download("owner/id/source.jpg", expected)


def test_impossible_metadata_size_is_rejected_before_sdk():
    class NoSDK:
        @property
        def storage(self):
            raise AssertionError("SDK must not run")

    with pytest.raises(ValueError):
        ContractStorage(NoSDK()).download("unused", 21 * 1024 * 1024)
