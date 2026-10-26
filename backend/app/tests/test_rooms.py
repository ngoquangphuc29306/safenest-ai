"""HTTP/API + real Supabase SDK tests with mocked HTTP, never a remote database.

The fake view below models visibility rules, not PostgreSQL/RLS enforcement.
"""

from copy import deepcopy
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from supabase import ClientOptions, create_client

from app.main import app

LISTING = "20000000-0000-0000-0000-000000000001"
VERSION = "30000000-0000-0000-0000-000000000001"
OTHER = "20000000-0000-0000-0000-000000000002"
OTHER_VERSION = "30000000-0000-0000-0000-000000000002"


def room(listing_id=LISTING, version_id=VERSION, **changes):
    return {
        "listing_id": listing_id,
        "listing_version_id": version_id,
        "title": "Phòng thử nghiệm",
        "description": "Nội dung công khai",
        "province": "Đà Nẵng",
        "district": "Hải Châu",
        "rent_vnd": 3000000,
        "deposit_vnd": None,
        "area_m2": 20.5,
        "availability": "available",
        "available_from": None,
        "amenities": ["wifi", "parking"],
        "published_at": "2026-10-25T00:00:00Z",
        **changes,
    }


class FakePostgrest:
    def __init__(self):
        self.rooms = [room()]
        self.images = [{"listing_version_id": VERSION, "display_order": 0, "alt_text": "Ảnh phòng"}]
        self.costs = [
            {
                "listing_version_id": VERSION,
                "cost_type": "water",
                "disclosure_status": "unknown",
                "amount_vnd": None,
                "billing_period": "month",
                "notes": None,
            }
        ]
        self.requests = []
        self.error_table = None
        self.error_status = 500
        self.error_code = "PGRST002"
        self.network_error = False
        self.hidden = set()
        self.remove_on_recheck = False
        self.wrong_child_version = False
        self.invalid_data = False
        self.truncate_children = False
        self.republish_on_recheck = False
        self.fail_recheck = False

    def handle(self, request):
        self.requests.append(request)
        table = request.url.path.rsplit("/", 1)[-1]
        assert request.method == "GET"
        assert table in {"public_room_versions", "listing_images", "listing_costs"}
        if self.network_error:
            raise httpx.ConnectError("private-key https://private.invalid", request=request)
        if table == self.error_table:
            return httpx.Response(
                self.error_status,
                json={
                    "code": self.error_code,
                    "message": "private-key https://private.invalid",
                    "details": "secret-body",
                    "hint": "secret-header",
                },
            )
        if self.invalid_data:
            return httpx.Response(200, json={"unexpected": "private-key"})
        params = request.url.params
        if self.fail_recheck and params["select"] == "listing_id,listing_version_id":
            raise httpx.ReadTimeout("private-key", request=request)
        if table == "public_room_versions":
            # Simulates the DB view; never allows base table lookup for missing/nonpublic rooms.
            data = [r for r in self.rooms if r["listing_id"] not in self.hidden]
            if self.remove_on_recheck and params["select"] == "listing_id,listing_version_id":
                data = []
        else:
            data = self.images if table == "listing_images" else self.costs
        data = deepcopy(data)
        for key, expression in params.multi_items():
            if key in {"select", "order", "offset", "limit"}:
                continue
            op, value = expression.split(".", 1)
            if op == "eq":
                data = [r for r in data if str(r.get(key)) == value]
            elif op in {"gte", "lte"}:
                data = [
                    r
                    for r in data
                    if r.get(key) is not None
                    and (
                        Decimal(str(r[key])) >= Decimal(value)
                        if op == "gte"
                        else r.get(key) is not None and Decimal(str(r[key])) <= Decimal(value)
                    )
                ]
            elif op == "in":
                values = value.strip("()").replace('"', "").split(",")
                data = [r for r in data if str(r.get(key)) in values]
            elif op == "cs":
                values = value.strip("{}").replace('"', "").split(",")
                data = [r for r in data if set(values) <= set(r[key])]
            else:
                raise AssertionError("Unexpected query operator")
        for order in reversed(params.get("order", "").split(",")):
            if order:
                column, direction, *_ = order.split(".")
                data.sort(key=lambda r: r[column], reverse=direction == "desc")
        start = int(params.get("offset", 0))
        total = len(data)
        data = data[start : start + int(params.get("limit", len(data)))]
        if self.truncate_children and table != "public_room_versions":
            data = []
        if self.republish_on_recheck and params["select"] == "listing_id,listing_version_id":
            for row in data:
                row["listing_version_id"] = OTHER_VERSION
        if self.wrong_child_version and table == "listing_images":
            data = [{"listing_version_id": OTHER_VERSION, "display_order": 0}]
        # Deliberately return extra fields: the response schema must still whitelist output.
        return httpx.Response(200, json=data, headers={"content-range": f"*/{total}"})


@pytest.fixture
def api(monkeypatch):
    fake = FakePostgrest()
    with httpx.Client(transport=httpx.MockTransport(fake.handle)) as http:
        sdk = create_client(
            "https://example.supabase.co",
            "fake-test-key",
            options=ClientOptions(
                httpx_client=http,
                auto_refresh_token=False,
                persist_session=False,
            ),
        )
        monkeypatch.setattr("app.repositories.rooms.get_supabase_client", lambda: sdk)
        with TestClient(app) as client:
            yield client, fake


def test_empty_list(api):
    client, fake = api
    fake.rooms = []
    response = client.get("/api/v1/rooms")
    assert response.status_code == 200
    assert response.json() == {"items": [], "limit": 20, "offset": 0, "has_more": False}
    assert len(fake.requests) == 1  # No child reads when there are no public versions.


def test_valid_detail_whitelists_output_and_children(api):
    client, fake = api
    fake.rooms[0].update(
        {
            "phone": "private-phone",
            "address_line": "private-address",
            "latitude": 16.123456,
            "longitude": 108.123456,
            "ward": "private-ward",
            "reviewed_by": "private-reviewer",
            "rejection_reason": "private-reason",
            "landlord_id": "private-owner",
        }
    )
    fake.images[0]["storage_path"] = "private-path"
    fake.costs.append(
        {
            "listing_version_id": VERSION,
            "cost_type": "parking",
            "disclosure_status": "specified",
            "amount_vnd": 0,
        }
    )
    fake.images.append(
        {"listing_version_id": OTHER_VERSION, "display_order": 1, "alt_text": "private-image"}
    )
    response = client.get(f"/api/v1/rooms/{LISTING}")
    assert response.status_code == 200
    body = response.json()
    assert body["listing_id"] == LISTING
    assert body["deposit_vnd"] is None
    assert body["images"] == [{"display_order": 0, "alt_text": "Ảnh phòng"}]
    assert [(r["cost_type"], r["amount_vnd"]) for r in body["costs"]] == [
        ("parking", 0),
        ("water", None),
    ]
    assert "private-" not in response.text
    assert VERSION not in response.text
    assert "latitude" not in response.text and "longitude" not in response.text
    for request in fake.requests:
        selected = request.url.params["select"]
        assert "*" not in selected
        for forbidden in (
            "phone",
            "address_line",
            "latitude",
            "longitude",
            "reviewed_by",
            "storage_path",
            "ward",
        ):
            assert forbidden not in selected
        if request.url.path.endswith(("listing_images", "listing_costs")):
            assert request.url.params["listing_version_id"] == f"in.({VERSION})"


@pytest.mark.parametrize(
    "sort,expected", [("newest", LISTING), ("rent_asc", OTHER), ("rent_desc", LISTING)]
)
def test_pagination_and_sort(api, sort, expected):
    client, fake = api
    fake.rooms.append(room(OTHER, OTHER_VERSION, rent_vnd=2000000))
    response = client.get("/api/v1/rooms", params={"limit": 1, "sort": sort})
    assert response.status_code == 200
    assert response.json()["items"][0]["listing_id"] == expected
    assert response.json()["has_more"] is True
    order = fake.requests[0].url.params["order"]
    assert order.endswith("listing_id.asc")
    page2 = client.get("/api/v1/rooms", params={"limit": 1, "offset": 1, "sort": sort}).json()
    assert page2["has_more"] is False
    assert page2["items"][0]["listing_id"] != expected


def test_all_filters_use_sdk_queries(api):
    client, fake = api
    fake.rooms[0]["deposit_vnd"] = 1000000
    response = client.get(
        "/api/v1/rooms",
        params=[
            ("province", "Đà Nẵng"),
            ("district", "Hải Châu"),
            ("availability", "available"),
            ("min_rent_vnd", "2500000"),
            ("max_rent_vnd", "3000000"),
            ("min_deposit_vnd", "0"),
            ("max_deposit_vnd", "1000000"),
            ("min_area_m2", "20"),
            ("max_area_m2", "25"),
            ("amenities", "wifi"),
            ("amenities", "parking"),
        ],
    )
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    params = fake.requests[0].url.params
    assert params["province"] == "eq.Đà Nẵng"
    assert params.get_list("rent_vnd") == ["gte.2500000", "lte.3000000"]
    assert params["amenities"] == "cs.{wifi,parking}"
    assert client.get("/api/v1/rooms?min_rent_vnd=4000000").json()["items"] == []


def test_unknown_deposit_not_zero(api):
    client, _ = api
    assert client.get("/api/v1/rooms?max_deposit_vnd=0").json()["items"] == []


def test_version_uuid_cannot_be_used_as_listing_id(api):
    client, fake = api
    assert client.get(f"/api/v1/rooms/{VERSION}").status_code == 404
    assert len(fake.requests) == 1
    assert fake.requests[0].url.params["listing_id"] == f"eq.{VERSION}"


@pytest.mark.parametrize("field", ["disclosure_status", "amount_vnd"])
def test_inconsistent_cost_data_is_not_published(api, field):
    client, fake = api
    fake.costs[0][field] = "specified" if field == "disclosure_status" else 0
    assert client.get("/api/v1/rooms").status_code == 500


def test_postgrest_child_row_cap_does_not_silently_truncate(api):
    client, fake = api
    fake.truncate_children = True
    assert client.get("/api/v1/rooms").status_code == 500


def test_republish_during_hydration_does_not_expose_old_version(api):
    client, fake = api
    fake.republish_on_recheck = True
    assert client.get(f"/api/v1/rooms/{LISTING}").status_code == 404


def test_recheck_network_failure_is_not_404(api):
    client, fake = api
    fake.fail_recheck = True
    assert client.get(f"/api/v1/rooms/{LISTING}").status_code == 503


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "offset=-1",
        "offset=10001",
        "sort=internal_status",
        "min_rent_vnd=-1",
        "max_rent_vnd=1.5",
        "min_rent_vnd=5&max_rent_vnd=2",
        "min_deposit_vnd=5&max_deposit_vnd=2",
        "min_area_m2=5&max_area_m2=2",
        "min_area_m2=NaN",
        "min_area_m2=Infinity",
        "min_area_m2=0",
        "max_area_m2=1.234",
        "amenities=wifi,private",
        "availability=%20",
        "province=%20",
        "listing_version_id=" + VERSION,
        "unknown=private-key",
    ],
)
def test_invalid_queries_safe_and_no_database_call(api, query):
    client, fake = api
    response = client.get("/api/v1/rooms?" + query)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "private-key" not in response.text
    assert fake.requests == []


def test_invalid_uuid(api):
    client, fake = api
    response = client.get("/api/v1/rooms/private-invalid-id")
    assert response.status_code == 422
    assert "private-invalid-id" not in response.text
    assert fake.requests == []


@pytest.mark.parametrize("hidden", [False, True])
def test_missing_or_nonpublic_identical_404(api, hidden):
    client, fake = api
    if hidden:
        fake.hidden.add(LISTING)
    else:
        fake.rooms = []
    response = client.get(f"/api/v1/rooms/{LISTING}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_ACCESSIBLE"
    UUID(response.json()["error"]["request_id"])
    assert len(fake.requests) == 1
    assert client.get("/api/v1/rooms").json()["items"] == []


@pytest.mark.parametrize("path", ["/api/v1/rooms", "/api/v1/rooms/" + LISTING])
@pytest.mark.parametrize("table", ["public_room_versions", "listing_images", "listing_costs"])
def test_database_errors_never_empty_or_not_found(api, path, table):
    client, fake = api
    fake.error_table = table
    response = client.get(path)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "private-key" not in response.text and "secret-" not in response.text


@pytest.mark.parametrize(
    "status,code", [(403, "42501"), (404, "PGRST205"), (400, "42703"), (500, "XX000")]
)
def test_schema_and_backend_permission_errors_are_500(api, status, code):
    client, fake = api
    fake.error_table, fake.error_status, fake.error_code = "public_room_versions", status, code
    response = client.get(f"/api/v1/rooms/{LISTING}")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert code not in response.text


def test_network_failure(api):
    client, fake = api
    fake.network_error = True
    response = client.get("/api/v1/rooms")
    assert response.status_code == 503
    assert "private" not in response.text


@pytest.mark.parametrize(
    "path,expected", [("/api/v1/rooms", 200), ("/api/v1/rooms/" + LISTING, 404)]
)
def test_hidden_during_hydration_not_exposed(api, path, expected):
    client, fake = api
    fake.remove_on_recheck = True
    response = client.get(path)
    assert response.status_code == expected
    assert "Phòng thử nghiệm" not in response.text


@pytest.mark.parametrize("flag", ["wrong_child_version", "invalid_data"])
def test_bad_database_response_is_safe_error(api, flag):
    client, fake = api
    setattr(fake, flag, True)
    response = client.get("/api/v1/rooms")
    assert response.status_code == 500
    assert "private" not in response.text


def test_docs_and_health(api):
    client, _ = api
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert "/api/v1/rooms" in schema["paths"]
    assert "/api/v1/rooms/{listing_id}" in schema["paths"]
