import json
from pathlib import Path

from fastapi.routing import APIRoute, iter_route_contexts

from app.core.security import get_current_user_id
from app.main import create_app


def test_openapi_artifact_matches_all_routes_and_binary_success_is_documented():
    schema = create_app().openapi()
    artifact = Path(__file__).resolve().parents[3] / "docs/api/schemas/backend-mvp.openapi.json"
    assert json.loads(artifact.read_text(encoding="utf-8")) == schema
    for path, operations in schema["paths"].items():
        if path.endswith("/content"):
            content = operations["get"]["responses"]["200"]["content"]
            assert "image/png" in content and "application/json" not in content, path
        for method, operation in operations.items():
            if method in {"get", "post", "patch", "delete"} and path.startswith("/api/v1/landlord"):
                assert operation["security"] == [{"HTTPBearer": []}], path
    assert "/health" in schema["paths"]
    assert schema["components"]["schemas"]["ContractReviewReport"]


def test_openapi_covers_runtime_operations_and_auth_dependencies():
    app = create_app()
    schema = app.openapi()
    documented = {
        (path, method)
        for path, ops in schema["paths"].items()
        for method in ops
        if method in {"get", "post", "patch", "delete"}
    }
    actual = set()

    def needs_auth(dependency):
        return dependency.call is get_current_user_id or any(
            needs_auth(child) for child in dependency.dependencies
        )

    # Installed FastAPI includes routers lazily; inspect effective prefixed routes.
    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute) or not route.include_in_schema:
            continue
        for method in route.methods:
            actual.add((route.path, method.lower()))
            operation = schema["paths"][route.path][method.lower()]
            if needs_auth(route.dependant):
                assert operation["security"] == [{"HTTPBearer": []}], route.path
                assert "401" in operation["responses"], route.path
            for status in ("413", "429", "500", "503"):
                assert operation["responses"][status]["content"]["application/json"]["schema"] == {
                    "$ref": "#/components/schemas/ErrorEnvelope"
                }, (route.path, status)
    assert actual == documented
    ids = [
        operation["operationId"] for ops in schema["paths"].values() for operation in ops.values()
    ]
    assert len(ids) == len(set(ids))


def test_validation_errors_document_project_envelope_instead_of_fastapi_default():
    for path, operations in create_app().openapi()["paths"].items():
        for operation in operations.values():
            if "422" in operation["responses"]:
                assert operation["responses"]["422"]["content"]["application/json"]["schema"] == {
                    "$ref": "#/components/schemas/ErrorEnvelope"
                }, path


def test_listing_create_and_patch_document_the_same_amenities_limit():
    schemas = create_app().openapi()["components"]["schemas"]
    assert schemas["ListingDraft"]["properties"]["amenities"]["maxItems"] == 20
    patch = schemas["ListingPatch"]["properties"]["amenities"]
    array_schema = next(option for option in patch["anyOf"] if option.get("type") == "array")
    assert array_schema["maxItems"] == 20
    assert "amenities" not in schemas["ListingPatch"].get("required", [])


def test_admin_listing_image_content_documents_image_types_only():
    operation = create_app().openapi()["paths"][
        "/api/v1/admin/listing-versions/{version_id}/images/{image_id}/content"
    ]["get"]
    assert set(operation["responses"]["200"]["content"]) == {"image/jpeg", "image/png"}
