"""Opt-in real HTTP/Auth/PostgREST/Storage with a NEW owned disposable local stack.

Not collected by default pytest. No cloud credentials, .env, real people or AI calls.
All CLI/provider output is captured; print only named assertions and safe status codes.
"""

import argparse
import io
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import httpx
from PIL import Image
from supabase import ClientOptions, create_client

from scripts.local_api_examples import LocalApiExamples
from scripts.local_mvp_stack import LocalMvpStack


def worker_command():
    """The explicit demo worker; with MVP_HTTP_DIAG the failing exception's traceback is printed (synthetic MOCK data only)."""
    command = [sys.executable, "-B", "-m", "scripts.run_contract_worker", "--allow-demo"]
    if not os.environ.get("MVP_HTTP_DIAG"):
        return command
    wrapper = chr(10).join([
        "import runpy,sys,traceback;import app.workers.contracts as c;o=c.ContractWorker._finish",
        "def f(self,task,status,error,report):",
        "    if error: traceback.print_exc()",
        "    return o(self,task,status,error,report)",
        "c.ContractWorker._finish=f;sys.argv=['run_contract_worker','--allow-demo']",
        "runpy.run_module('scripts.run_contract_worker',run_name='__main__')",
    ])
    return [sys.executable, "-B", "-c", wrapper]


class ValidationFailure(RuntimeError):
    pass


def application_environment(stack, url, anon, service):
    env = stack.env.copy()
    env.update(
        SUPABASE_URL=url,
        SUPABASE_ANON_KEY=anon,
        SUPABASE_SERVICE_ROLE_KEY=service,
        SUPABASE_PRIVATE_BUCKET="contracts",
        AI_WORKSPACE_ROOT=str(stack.root / "safenest-ai-workspaces"),
        CORS_ORIGINS="http://localhost:5173",
        MVP_REVIEW_API_ENABLED="true",
        REVIEW_CORPUS_VERSION="demo-local-http",
        MVP_VERIFICATION_API_ENABLED="true",
        VERIFICATION_PRIVATE_BUCKET="demo-verification",
        MVP_LISTING_MEDIA_API_ENABLED="true",
        LISTING_MEDIA_PRIVATE_BUCKET="demo-listing-media",
        PREAUTH_IP_REQUESTS="1000",
        UPLOAD_USER_REQUESTS="1000",
    )
    # Test-only values, not policy defaults or approval of production quotas.
    for scope in ("REVIEW", "VERIFICATION", "LISTING_MEDIA"):
        for key, value in {
            "IP_REQUESTS": "1000",
            "IP_WINDOW_SECONDS": "60",
            "USER_REQUESTS": "1000",
            "USER_WINDOW_SECONDS": "60",
        }.items():
            env[scope + "_" + key] = value
    return env


def png():
    output = io.BytesIO()
    Image.new("RGB", (3, 3), color="white").save(output, format="PNG")
    return output.getvalue()


def demo_pdf():
    import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text(
        (72, 72),
        "[DEMO] Synthetic rental agreement for local integration only. No real people or legal assessment.",
    )
    data = document.tobytes()
    document.close()
    return data


class Validation:
    def __init__(self, stack: LocalMvpStack):
        self.stack = stack
        self.stage = "initialization"
        self.passed = []
        self.examples = LocalApiExamples()

    def check(self, name, condition):
        self.stage = name
        if not condition:
            raise ValidationFailure(name)
        self.passed.append(name)
        print("PASS " + name, flush=True)

    def request(self, method, path, expected, *, actor=None, **kw):
        headers = kw.pop("headers", {})
        if actor:
            headers = {**headers, "Authorization": "Bearer " + self.tokens[actor]}
        response = self.http.request(method, "/api/v1" + path, headers=headers, **kw)
        if response.status_code != expected:
            # No response body/URL/token/exception; status is a checked integer.
            try:
                code = response.json()["error"]["code"]
            except Exception:  # noqa: BLE001 - diagnostic only; the envelope code is not a secret
                code = "none"
            print(f"HTTP mismatch expected={expected} actual={response.status_code} error_code={code}", flush=True)
            raise ValidationFailure(self.stage)
        return response

    def upload(self, path, *, actor="owner", expected=201, data=None):
        return self.request(
            "POST",
            path,
            expected,
            actor=actor,
            files={
                "file": ("[DEMO].png", png() if data is None else data, "application/octet-stream")
            },
        )

    def worker(self):
        self.stage = "local_mock_worker"
        result = subprocess.run(
            worker_command(),
            cwd=self.stack.backend,
            env=self.app_env,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if os.environ.get("MVP_HTTP_DIAG"):  # synthetic MOCK run only
            print("DIAG worker", result.returncode, result.stdout[-600:].replace(chr(10), " | "),
                  result.stderr[-1200:].replace(chr(10), " | "), flush=True)
        if result.returncode:
            import re

            for name in ("phase", "exception_type", "error_code", "status_code"):
                match = re.search(rf"\b{name}=([A-Za-z0-9_]{{1,80}})\b", result.stdout)
                if match:
                    print("worker_" + name + "=" + match.group(1), flush=True)
            raise ValidationFailure("local_mock_worker_failed")

    def run(self):
        self.stage = "create_local_fixtures"
        url, anon, service = self.stack.credentials()
        self.app_env = application_environment(self.stack, url, anon, service)
        os.environ.update(self.app_env)
        options = ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            postgrest_client_timeout=10,
            storage_client_timeout=20,
        )
        sdk = create_client(url, service, options=options)
        self.sdk = sdk
        self.tokens = {}
        self.users = {}
        if self.stack.sql("SELECT count(*) FROM auth.users;").strip() != "0":
            raise ValidationFailure("fresh_auth_required")
        for actor in ("owner", "other", "tenant", "admin"):
            password = secrets.token_urlsafe(24)
            email = f"{actor}-{uuid4().hex}@example.invalid"
            created = sdk.auth.admin.create_user(
                {
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"role": "admin"},
                }
            )  # Malicious metadata must not authorize admin.
            self.users[actor] = UUID(str(created.user.id))
            auth = create_client(url, anon, options=options)
            session = auth.auth.sign_in_with_password(
                {"email": email, "password": password}
            ).session
            self.tokens[actor] = session.access_token
        self.stack.sql(
            f"INSERT INTO public.user_roles(user_id,role) VALUES('{self.users['admin']}','admin');"
        )
        for bucket in ("contracts", "demo-verification", "demo-listing-media"):
            sdk.storage.create_bucket(bucket, options={"public": False})
        # Bind before starting Uvicorn: no race with another listener receiving tokens.
        import uvicorn

        from app.main import create_app

        if os.environ.get("MVP_HTTP_DIAG"):  # diagnostic only: safe provider code/status, never the message or payload
            from app.services import failures

            original = failures.error_metadata

            def traced(exc):
                data = original(exc)
                print(f"DIAG {type(exc).__name__} {data}", flush=True)
                return data

            failures.error_metadata = traced

            import sys
            import traceback

            from app.middleware import http_safety

            real_response = http_safety.api_error_response

            def traced_response(error):
                kind, _, tb = sys.exc_info()
                if kind is not None:  # exception class and code location only
                    frame = traceback.extract_tb(tb)[-1]
                    print(f"DIAG unhandled {kind.__name__} at {Path(frame.filename).name}:{frame.lineno} {frame.name}", flush=True)
                return real_response(error)

            http_safety.api_error_response = traced_response

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        server = uvicorn.Server(
            uvicorn.Config(create_app(), log_level=os.environ.get("MVP_HTTP_LOG_LEVEL", "critical"), access_log=False)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise ValidationFailure("http_startup_failed")
                threading.Event().wait(0.05)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{listener.getsockname()[1]}", timeout=30
            ) as self.http:
                self.check("health_real_tcp", self.http.get("/health").status_code == 200)
                preflight = self.http.options(
                    "/api/v1/contracts",
                    headers={
                        "Origin": "http://localhost:5173",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "authorization,content-type",
                    },
                )
                unauthorized = self.http.get(
                    "/api/v1/me", headers={"Origin": "http://localhost:5173"}
                )
                exposed = {
                    value.strip().lower()
                    for value in unauthorized.headers.get(
                        "access-control-expose-headers", ""
                    ).split(",")
                }
                self.check(
                    "cors_real_preflight_and_error_headers",
                    preflight.status_code == 200
                    and preflight.headers.get("access-control-allow-origin")
                    == "http://localhost:5173"
                    and unauthorized.status_code == 401
                    and unauthorized.headers.get("access-control-allow-origin")
                    == "http://localhost:5173"
                    and {"retry-after", "location"} <= exposed,
                )
                self.accounts_and_listings(url, anon)
                self.verification()
                self.contracts(url, anon)
                self.worker_faults()
                self.multi_record_discovery()
                self.amenities_integrity()
                self.coordinate_integrity()
                self.check("openapi_real_http", self.http.get("/openapi.json").status_code == 200)
        finally:
            server.should_exit = True
            thread.join(15)
            listener.close()
            if thread.is_alive():
                raise ValidationFailure("http_server_cleanup_incomplete")
        # Offline maintenance: HTTP writers are stopped and every worker subprocess joined.
        self.upload_recovery()
        return self.passed

    def coordinate_integrity(self):
        """Real merged-row validation, explicit nulls and concurrent RPC writers."""
        self.stage = "coordinate_integrity"
        body = {"title":"[DEMO] coordinates", "address_line":"[DEMO]", "province":"[DEMO]",
                "rent_vnd":3000000, "area_m2":"20.50", "availability":"available"}
        root = "/landlord/listings"
        listing = self.request("POST",root,201,actor="owner",json=body).json()
        listing_path = root + "/" + listing["id"]
        path = listing_path + "/versions/" + listing["versions"][0]["id"]

        def row():
            return self.request("GET",listing_path,200,actor="owner").json()["versions"][0]

        for patch in ({"latitude":10},{"longitude":106}):
            response = self.request("PATCH",path,422,actor="owner",json=patch)
            self.check("coordinate_missing_counterpart_" + next(iter(patch)),
                       response.json()["error"]["code"] == "VALIDATION_ERROR"
                       and row()["latitude"] is None and row()["longitude"] is None)
        self.request("PATCH",path,200,actor="owner",json={"latitude":10,"longitude":106})
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.request,"PATCH",path,200,actor="owner",json=patch)
                       for patch in ({"latitude":11},{"longitude":107})]
            for future in futures:
                future.result(timeout=30)
        current = row()
        self.check("coordinate_concurrent_partial_writers_no_lost_update",
                   float(current["latitude"]) == 11 and float(current["longitude"]) == 107)
        for patch in ({"latitude":None},{"longitude":None}):
            self.request("PATCH",path,422,actor="owner",json=patch)
        self.check("coordinate_single_null_rejected_without_update",row() == current)
        self.request("PATCH",path,200,actor="owner",json={"title":"[DEMO] coordinates retained"})
        current = row()
        self.check("coordinate_omission_preserves_pair",
                   float(current["latitude"]) == 11 and float(current["longitude"]) == 107)
        self.request("PATCH",path,200,actor="owner",json={"latitude":None,"longitude":None})
        self.check("coordinate_explicit_null_pair_clears",row()["latitude"] is None and row()["longitude"] is None)
        # Clear-vs-partial-update may serialize either way, but no invalid final pair or 409.
        self.request("PATCH",path,200,actor="owner",json={"latitude":10,"longitude":106})
        def race(patch):
            return self.http.patch("/api/v1" + path, json=patch,
                                   headers={"Authorization":"Bearer " + self.tokens["owner"]})
        with ThreadPoolExecutor(max_workers=2) as pool:
            clear = pool.submit(race,{"latitude":None,"longitude":None})
            partial = pool.submit(race,{"latitude":12})
            cleared, updated = clear.result(timeout=30), partial.result(timeout=30)
        current = row()
        self.check("coordinate_clear_partial_race_stays_valid",
                   cleared.status_code == 200 and updated.status_code in {200,422}
                   and current["latitude"] is None and current["longitude"] is None)

    def contact_admission_integrity(self):
        from unittest.mock import patch

        from app.repositories.contacts import ContactRepository

        self.stage = "contact_admission_integrity"
        original = ContactRepository.get
        calls = []
        lock = threading.Lock()
        def observed(repository, *args):
            with lock:
                calls.append(True)
            return original(repository, *args)  # Actual local RPC, no fabricated response.
        with patch.object(ContactRepository,"get",observed):
            for _ in range(19):  # This user already had one successful consent read.
                self.request("GET",f"/rooms/{self.listing}/contact",200,actor="tenant")
            with ThreadPoolExecutor(max_workers=16) as pool:
                responses = list(pool.map(lambda _: self.request(
                    "GET",f"/rooms/{self.listing}/contact",429,actor="tenant"),range(16)))
        self.check("contact_exhausted_quota_blocks_concurrent_real_rpc",
                   len(calls) == 19 and all(int(r.headers["retry-after"]) > 0 for r in responses))

    def amenities_integrity(self):
        """Run after the historical archive assertion, which expects an empty owner list."""
        self.stage = "amenities_integrity"
        root = "/landlord/listings"
        values = [f"amenity {i}" for i in range(20)]
        body = {
            "title": "[DEMO] amenities", "address_line": "[DEMO]", "province": "[DEMO]",
            "rent_vnd": 3000000, "area_m2": "20.50", "availability": "available",
            "amenities": values,
        }
        invalid = {**body, "amenities": values + ["amenity 20"]}
        before = self.stack.sql("SELECT count(*) FROM public.listing_versions;").strip()
        self.request("POST", root, 422, actor="owner", json=invalid)
        self.check("amenities_http_create_21_no_insert",
                   self.stack.sql("SELECT count(*) FROM public.listing_versions;").strip() == before)
        created = self.request("POST", root, 201, actor="owner", json=body).json()
        listing = root + "/" + created["id"]
        path = listing + "/versions/" + created["versions"][0]["id"]
        self.check("amenities_http_create_20", created["versions"][0]["amenities"] == values)
        self.request("PATCH", path, 422, actor="owner", json={"amenities": invalid["amenities"]})
        persisted = self.request("GET", listing, 200, actor="owner").json()
        self.check("amenities_http_patch_21_no_update", persisted["versions"][0]["amenities"] == values)
        values.reverse()
        self.request("PATCH", path, 200, actor="owner", json={"amenities": values})
        self.request("PATCH", path, 200, actor="owner", json={"title": "[DEMO] retained amenities"})
        persisted = self.request("GET", listing, 200, actor="owner").json()
        self.check("amenities_http_patch_20_and_omission_persisted", persisted["versions"][0]["amenities"] == values)
        from postgrest.exceptions import APIError

        try:
            self.sdk.rpc("create_my_listing", {
                "p_actor_id": str(self.users["owner"]), "p_content": invalid,
            }).execute()
        except APIError as exc:
            if exc.code != "23514":
                raise ValidationFailure("unexpected_amenities_database_error") from None
        else:
            raise ValidationFailure("privileged_rpc_bypassed_amenities_constraint")
        self.check("amenities_service_rpc_21_rejected_by_database", True)

    def multi_record_discovery(self):
        self.stage = "multi_record_discovery"
        province = "[DEMO] Multi record"
        rows = []
        for number, (rent, deposit, area, district, availability, amenities) in enumerate(
            (
                (1000000, None, "12.00", "D1", "available", ["wifi"]),
                (2000000, 0, "20.00", "D1", "available", ["wifi", "air"]),
                (2000000, 500000, "30.00", "D2", "occupied", ["air"]),
            )
        ):
            listing = self.request(
                "POST",
                "/landlord/listings",
                201,
                actor="owner",
                json={
                    "title": f"[DEMO] Discovery {number}",
                    "address_line": "[DEMO] private",
                    "province": province,
                    "district": district,
                    "rent_vnd": rent,
                    "deposit_vnd": deposit,
                    "area_m2": area,
                    "availability": availability,
                    "amenities": amenities,
                },
            ).json()
            listing_id, version = listing["id"], listing["versions"][0]["id"]
            self.request(
                "POST",
                f"/landlord/listings/{listing_id}/versions/{version}/submit",
                200,
                actor="owner",
            )
            self.request(
                "POST",
                f"/admin/listing-versions/{version}/moderation",
                204,
                actor="admin",
                json={"decision": "approved"},
            )
            self.request("POST", f"/landlord/listings/{listing_id}/show", 200, actor="owner")
            rows.append((listing_id, rent))

        def page(**parameters):
            return self.request(
                "GET", "/rooms", 200, params={"province": province, **parameters}
            ).json()

        orders = {
            "rent_asc": [row[0] for row in sorted(rows, key=lambda row: (row[1], row[0]))],
            "rent_desc": [row[0] for row in sorted(rows, key=lambda row: (-row[1], row[0]))],
            "newest": [row[0] for row in reversed(rows)],
        }
        for sort, expected in orders.items():
            self.check(
                "multi_record_sort_" + sort,
                [row["listing_id"] for row in page(sort=sort)["items"]] == expected,
            )
        pages = [page(sort="rent_asc", limit=1, offset=offset) for offset in range(4)]
        self.check(
            "multi_record_pagination_stable_and_has_more",
            [row["listing_id"] for result in pages for row in result["items"]] == orders["rent_asc"]
            and [result["has_more"] for result in pages] == [True, True, False, False],
        )
        for name, parameters, expected in (
            ("deposit_null_excluded", {"max_deposit_vnd": 0}, {rows[1][0]}),
            (
                "rent_range",
                {"min_rent_vnd": 2000000, "max_rent_vnd": 2000000},
                {rows[1][0], rows[2][0]},
            ),
            (
                "area_range",
                {"min_area_m2": "20.00", "max_area_m2": "30.00"},
                {rows[1][0], rows[2][0]},
            ),
            ("district", {"district": "D2"}, {rows[2][0]}),
            (
                "combined_amenities_availability",
                {"amenities": ["wifi", "air"], "availability": "available"},
                {rows[1][0]},
            ),
        ):
            self.check(
                "multi_record_filter_" + name,
                {row["listing_id"] for row in page(**parameters)["items"]} == expected,
            )
        page_response = self.request(
            "GET", "/rooms", 200, params={"province": province, "sort": "rent_asc", "limit": 1}
        )
        self.examples.record(
            "rooms_page",
            "GET",
            "/api/v1/rooms?province=[DEMO]%20Multi%20record&sort=rent_asc&limit=1",
            page_response,
            "RoomPage",
        )
        invalid_response = self.request(
            "GET", "/rooms", 422, params={"min_rent_vnd": 2, "max_rent_vnd": 1}
        )
        self.examples.record(
            "invalid_room_range",
            "GET",
            "/api/v1/rooms?min_rent_vnd=2&max_rent_vnd=1",
            invalid_response,
            "ErrorEnvelope",
        )
        invalid = invalid_response.json()
        self.check(
            "real_http_validation_envelope_and_request_id",
            invalid["error"]["code"] == "VALIDATION_ERROR"
            and UUID(invalid["error"]["request_id"]).version == 4,
        )

    def upload_recovery(self):
        self.stage = "offline_recovery_create_listing"
        owner = self.users["other"]
        contract_id, media_id, doc_id, conflict_id, before_storage_id = (uuid4() for _ in range(5))
        listing = (
            self.sdk.rpc(
                "create_my_listing",
                {
                    "p_actor_id": str(owner),
                    "p_content": {
                        "title": "[DEMO] recovery",
                        "address_line": "[DEMO]",
                        "province": "[DEMO]",
                        "rent_vnd": 3000000,
                        "area_m2": 20.5,
                        "availability": "available",
                    },
                },
            )
            .execute()
            .data
        )
        listing_id = UUID(listing["id"])
        self.stage = "offline_recovery_create_case"
        case = (
            self.sdk.rpc(
                "verification_case_command",
                {
                    "p_actor_id": str(owner),
                    "p_type": "rental",
                    "p_action": "create",
                    "p_case_id": None,
                    "p_listing_id": str(listing_id),
                    "p_decision": None,
                    "p_reason": None,
                },
            )
            .execute()
            .data
        )
        case_id = UUID(case["id"])
        for name, params in (
            (
                "prepare_listing_media",
                {"p_listing_id": str(listing_id), "p_file_id": str(media_id)},
            ),
            (
                "prepare_verification_document",
                {
                    "p_type": "rental",
                    "p_case_id": str(case_id),
                    "p_listing_id": str(listing_id),
                    "p_file_id": str(doc_id),
                },
            ),
        ):
            self.stage = "offline_recovery_" + name
            self.sdk.rpc(
                name,
                {
                    "p_actor_id": str(owner),
                    "p_original_filename": "[DEMO].png",
                    "p_content_type": "image/png",
                    "p_size_bytes": len(png()),
                    **params,
                },
            ).execute()
        # Crash fixtures: real reserved rows + real objects, before metadata finalization.
        self.stage = "offline_recovery_prepare_crash_fixtures"
        self.stack.sql(f"""INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes,created_at)
            SELECT id,'{owner}','{owner}/'||id::text||'/source.png','[DEMO].png','image/png',{len(png())},now()-interval '3 hours'
            FROM (VALUES('{contract_id}'::uuid),('{conflict_id}'::uuid),('{before_storage_id}'::uuid)) AS fixture(id);
            UPDATE public.contracts SET upload_status='cleanup_required' WHERE id='{conflict_id}';
            UPDATE public.listing_media SET created_at=now()-interval '3 hours' WHERE id='{media_id}';
            UPDATE public.verification_documents SET created_at=now()-interval '3 hours' WHERE id='{doc_id}';""")
        objects = [
            ("contracts", f"{owner}/{contract_id}/source.png"),
            ("demo-listing-media", f"{owner}/{listing_id}/{media_id}/source.png"),
            ("demo-verification", f"{owner}/{case_id}/{doc_id}/source.png"),
            ("contracts", f"{owner}/{conflict_id}/source.png"),
        ]
        for bucket, path in objects:
            self.sdk.storage.from_(bucket).upload(
                path, png(), file_options={"content-type": "image/png"}
            )
        # Simulate overlapping recovery claims, then a process crash AFTER Storage removal
        # but BEFORE database completion. The rerun must tolerate a missing object.
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(
                    lambda: (
                        self.sdk.rpc(
                            "claim_upload_recovery",
                            {
                                "p_kind": "contract",
                                "p_file_id": str(contract_id),
                            },
                        )
                        .execute()
                        .data
                    )
                )
                for _ in range(2)
            ]
            claims = [future.result(timeout=20) for future in futures]
        self.check("offline_recovery_claim_exclusion", sum(c is not None for c in claims) == 1)
        self.sdk.storage.from_("contracts").remove([objects[0][1]])
        # A second crash point leaves the claimed media object still present in Storage.
        media_claim = (
            self.sdk.rpc("claim_upload_recovery", {"p_kind": "media", "p_file_id": str(media_id)})
            .execute()
            .data
        )
        self.check("offline_recovery_crash_before_object_removal", media_claim is not None)
        self.stack.sql(
            f"UPDATE public.upload_recovery_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE file_id IN ('{contract_id}','{media_id}');"
        )

        def run_recovery(*flags):
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "scripts.recover_pending_uploads",
                    "--expected-port",
                    "55321",
                    *flags,
                ],
                cwd=self.stack.backend,
                env=self.app_env,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            if result.returncode:
                raise ValidationFailure("offline_recovery_cli_failed")
            return result.stdout

        preview = run_recovery()
        self.check(
            "offline_recovery_dry_run_preserves_objects",
            "candidates=4" in preview
            and all(
                self.sdk.storage.from_(bucket).download(path) == png()
                for bucket, path in objects[1:]
            ),
        )
        result = run_recovery("--apply", "--confirm-writers-stopped")
        self.check("offline_recovery_four_pending_uploads", "completed=4" in result)
        self.check(
            "offline_recovery_before_storage_write",
            self.sdk.storage.from_("contracts").list(f"{owner}/{before_storage_id}") == [],
        )
        for bucket, path in objects[:3]:
            self.check(
                "offline_recovery_removed_" + bucket,
                self.sdk.storage.from_(bucket).list(path.rsplit("/", 1)[0]) == [],
            )
        self.check(
            "offline_recovery_keeps_ambiguous_conflict",
            self.sdk.storage.from_("contracts").download(objects[3][1]) == png(),
        )
        self.check(
            "offline_recovery_metadata_consistency",
            self.stack.sql(f"""SELECT
            (SELECT count(*) FROM public.contracts WHERE id IN ('{contract_id}','{before_storage_id}'))+
            (SELECT count(*) FROM public.listing_media WHERE id='{media_id}')+
            (SELECT count(*) FROM public.verification_documents WHERE id='{doc_id}');""").strip()
            == "0",
        )
        self.check("offline_recovery_idempotent_rerun", "candidates=0" in run_recovery())
        self.check(
            "offline_recovery_preserves_ready_upload",
            self.sdk.storage.from_("contracts").download(self.ready_pdf[0]) == self.ready_pdf[1],
        )

    def accounts_and_listings(self, url, anon):
        self.stage = "auth_and_roles"
        missing_auth = self.request("GET", "/me", 401)
        self.examples.record(
            "missing_authentication", "GET", "/api/v1/me", missing_auth, "ErrorEnvelope"
        )
        self.request("GET", "/me", 401, headers={"Authorization": "Bearer not-a-token"})
        self.request("POST", "/me/roles", 422, actor="owner", json={"role": "admin"})
        self.request("GET", "/admin/listing-versions", 403, actor="tenant")
        for actor in ("owner", "other"):
            self.request("POST", "/me/roles", 200, actor=actor, json={"role": "landlord"})
        self.check("verified_auth_and_stored_roles", True)
        self.request("GET", "/me", 200, actor="owner")
        self.stage = "listing_write_read"
        payload = {
            "title": "[DEMO] HTTP public room",
            "address_line": "[DEMO] private address",
            "province": "[DEMO] Province",
            "rent_vnd": 3000000,
            "deposit_vnd": None,
            "area_m2": "20.50",
            "availability": "available",
            "costs": [{"cost_type": "water", "disclosure_status": "unknown", "amount_vnd": None}],
        }
        listing = self.request(
            "POST", "/landlord/listings", 201, actor="owner", json=payload
        ).json()
        self.listing = listing["id"]
        version = listing["versions"][0]["id"]
        root = f"/landlord/listings/{self.listing}"
        self.request("GET", root, 200, actor="owner")
        self.request("GET", root, 404, actor="other")
        self.request("GET", f"/rooms/{self.listing}", 404)
        media = self.upload(root + "/media").json()
        self.media_id = media["file_id"]
        self.check(
            "media_upload_private_metadata", "storage_path" not in media and "owner_id" not in media
        )
        media_page = self.request("GET", root + "/media", 200, actor="owner").json()
        self.check(
            "owner_media_reload_stable_id",
            media_page["items"][0]["file_id"] == self.media_id
            and "storage_path" not in media_page["items"][0],
        )
        self.request("GET", root + "/media", 404, actor="other")
        self.request("GET", root + f"/media/{self.media_id}/content", 404, actor="other")
        preview = self.request("GET", root + f"/media/{self.media_id}/content", 200, actor="owner")
        self.check(
            "owner_media_download",
            preview.content == png() and preview.headers["cache-control"] == "no-store",
        )
        self.request(
            "PATCH",
            root + f"/versions/{version}",
            200,
            actor="owner",
            json={
                "images": [{"media_id": self.media_id, "display_order": 0, "alt_text": "[DEMO]"}]
            },
        )
        self.request("POST", root + f"/versions/{version}/submit", 200, actor="owner")
        self.request("GET", "/admin/listing-versions?status=pending_review", 200, actor="admin")
        self.request("GET", f"/admin/listing-versions/{version}", 200, actor="admin")
        self.request("PATCH", root + f"/versions/{version}", 409, actor="owner", json={"costs": []})
        self.request(
            "POST",
            f"/admin/listing-versions/{version}/moderation",
            403,
            actor="owner",
            json={"decision": "approved"},
        )
        self.request(
            "POST",
            f"/admin/listing-versions/{version}/moderation",
            204,
            actor="admin",
            json={"decision": "approved"},
        )
        self.request("POST", root + "/show", 200, actor="owner")
        room = self.request("GET", f"/rooms/{self.listing}", 200).json()
        self.check(
            "public_snapshot_privacy_and_null_deposit",
            room["deposit_vnd"] is None
            and room["rent_vnd"] == 3000000
            and not {"address_line", "latitude", "longitude", "phone", "landlord_id"} & room.keys(),
        )
        images = self.request("GET", f"/rooms/{self.listing}/images", 200).json()["items"]
        content = self.http.get(images[0]["content_url"])
        self.check(
            "public_image_current_version", content.status_code == 200 and content.content == png()
        )
        self.request(
            "POST",
            f"/admin/listings/{self.listing}/emergency-hide",
            204,
            actor="admin",
            json={"reason": "[DEMO] test block"},
        )
        self.request("POST", root + "/show", 200, actor="owner")
        self.request("GET", f"/rooms/{self.listing}", 404)
        self.check(
            "admin_block_protects_image", self.http.get(images[0]["content_url"]).status_code == 404
        )
        self.request(
            "POST",
            f"/admin/listings/{self.listing}/emergency-unhide",
            204,
            actor="admin",
            json={"reason": "[DEMO] unblock"},
        )
        self.request(
            "PATCH",
            "/me",
            200,
            actor="owner",
            json={"phone": "0900000000", "phone_sharing_consent": True},
        )
        self.check(
            "contact_consent",
            self.request("GET", f"/rooms/{self.listing}/contact", 200, actor="tenant").json()[
                "phone"
            ]
            == "0900000000",
        )
        self.contact_admission_integrity()
        filters = self.request(
            "GET", "/rooms?province=%5BDEMO%5D%20Province&max_deposit_vnd=0", 200
        ).json()
        self.check("null_deposit_not_zero_filter", filters["items"] == [])
        new_version = self.request(
            "POST", root + "/versions", 201, actor="owner", json=payload
        ).json()
        history = self.request(
            "GET", root + "/versions?limit=1&offset=1", 200, actor="owner"
        ).json()
        cards = self.request("GET", "/landlord/listings", 200, actor="owner").json()
        self.check(
            "owner_version_history_and_cards",
            history["items"][0]["id"] == version
            and not cards["has_more"]
            and "versions" not in cards["items"][0]
            and new_version["versions"][0]["version_number"] == 2,
        )
        self.slots(root)
        for role in ("anon", "owner"):
            headers = {
                "apikey": anon,
                "Authorization": "Bearer " + (self.tokens["owner"] if role == "owner" else anon),
            }
            response = httpx.get(
                url + "/rest/v1/verification_documents?select=id", headers=headers, timeout=10
            )
            self.check(role + "_direct_private_table_acl", response.status_code in (401, 403))
        self.stage = "raw_storage_no_public_access"
        path = f"{self.users['owner']}/{self.listing}/{self.media_id}/source.png"
        response = httpx.get(
            url + "/storage/v1/object/demo-listing-media/" + path,
            headers={"apikey": anon, "Authorization": "Bearer " + self.tokens["tenant"]},
            timeout=10,
        )
        self.check(
            "private_storage_cross_user_denied", response.status_code in (400, 401, 403, 404)
        )

    def verification(self):
        self.stage = "identity_case"
        base = "/landlord/verification-cases"
        case = self.request("POST", base, 201, actor="owner").json()
        case_id = case["id"]
        root = base + "/" + case_id
        self.request("GET", base, 200, actor="owner")
        self.request("GET", root, 200, actor="owner")
        self.request(
            "GET", f"/admin/verification-cases/{case_id}?type=identity", 200, actor="admin"
        )
        self.request(
            "GET", "/admin/verification-cases?type=identity&status=draft", 200, actor="admin"
        )
        self.request("GET", root, 404, actor="other")
        for number in (1, 2, 3):
            self.stage = "identity_submission_" + str(number)
            file = self.upload(root + "/documents").json()
            self.request("GET", root + f"/documents/{file['file_id']}/content", 200, actor="owner")
            self.request("GET", root + f"/documents/{file['file_id']}/content", 404, actor="other")
            read = self.request(
                "GET",
                f"/admin/verification-cases/{case_id}/documents/{file['file_id']}/content?type=identity",
                200,
                actor="admin",
            )
            self.check("admin_private_evidence_read_" + str(number), read.content == png())
            state = self.request("POST", root + "/submit", 200, actor="owner").json()
            self.check("submission_counter_" + str(number), state["submission_count"] == number)
            decision = "verified" if number == 3 else "needs_more_info"
            self.request(
                "POST",
                f"/admin/verification-cases/{case_id}/decision?type=identity",
                200,
                actor="admin",
                json={"decision": decision, "reason": "[DEMO] evidence review"},
            )
            if number < 3:
                self.request("POST", root + "/submit", 409, actor="owner")
        reopened = self.request(
            "POST",
            f"/admin/verification-cases/{case_id}/reopen?type=identity",
            200,
            actor="admin",
            json={"reason": "[DEMO] recheck"},
        ).json()
        self.check("reopen_preserves_three_submissions", reopened["submission_count"] == 3)
        self.request("POST", root + "/submit", 409, actor="owner")
        self.upload(root + "/documents", expected=409)
        rental = f"/landlord/listings/{self.listing}/verification-cases"
        case_id = self.request("POST", rental, 201, actor="owner").json()["id"]
        self.request("GET", rental, 200, actor="owner")
        self.request("GET", rental + "/" + case_id, 200, actor="owner")
        self.upload(rental + "/" + case_id + "/documents")
        self.request("POST", rental + "/" + case_id + "/submit", 200, actor="owner")
        self.request(
            "POST",
            f"/admin/verification-cases/{case_id}/decision?type=rental",
            200,
            actor="admin",
            json={"decision": "verified"},
        )
        badges = self.request("GET", f"/rooms/{self.listing}/verification", 200).json()
        self.check(
            "public_verification_only_booleans",
            set(badges) == {"listing_id", "identity_verified", "rental_documents_verified"}
            and badges["identity_verified"] is False
            and badges["rental_documents_verified"] is True,
        )
        self.check(
            "admin_evidence_read_is_audited",
            int(
                self.stack.sql(
                    "SELECT count(*) FROM public.verification_audit_logs WHERE action='document_read';"
                )
            )
            == 3,
        )
        self.compensation()

    def compensation(self):
        self.stage = "real_storage_database_compensation"
        case_id = self.request("POST", "/landlord/verification-cases", 201, actor="other").json()[
            "id"
        ]
        self.stack.sql("""CREATE SCHEMA mvp_http_fault;
            CREATE FUNCTION mvp_http_fault.reject_ready() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF NEW.upload_status='ready' THEN RAISE EXCEPTION 'Synthetic finalize failure' USING ERRCODE='23514'; END IF; RETURN NEW; END $$;
            CREATE TRIGGER mvp_http_reject_ready BEFORE UPDATE ON public.verification_documents
                FOR EACH ROW EXECUTE FUNCTION mvp_http_fault.reject_ready();""")
        try:
            self.upload(
                "/landlord/verification-cases/" + case_id + "/documents",
                actor="other",
                expected=409,
            )
            count = self.stack.sql(
                f"SELECT count(*) FROM public.verification_documents WHERE identity_case_id='{UUID(case_id)}';"
            )
            objects = self.sdk.storage.from_("demo-verification").list(
                f"{self.users['other']}/{case_id}"
            )
            self.check(
                "finalization_failure_no_metadata_or_object", count.strip() == "0" and objects == []
            )
        finally:
            self.stack.sql(
                "DROP TRIGGER mvp_http_reject_ready ON public.verification_documents; DROP FUNCTION mvp_http_fault.reject_ready(); DROP SCHEMA mvp_http_fault;"
            )

    def contracts(self, url, anon):
        self.stage = "contract_upload_validation"
        self.upload("/contracts", actor=None, expected=401)
        self.upload("/contracts", expected=415, data=b"fake.pdf text")
        self.upload("/contracts", expected=422, data=b"")
        self.upload("/contracts", expected=413, data=b"x" * (20 * 1024 * 1024 + 1))
        uploaded_contract = self.upload("/contracts")
        self.examples.record(
            "contract_uploaded", "POST", "/api/v1/contracts", uploaded_contract, "ContractCreated"
        )
        contract = uploaded_contract.json()["contract_id"]
        jpeg = io.BytesIO()
        Image.new("RGB", (3, 3)).save(jpeg, format="JPEG")
        jpeg_contract = self.upload("/contracts", data=jpeg.getvalue()).json()
        pdf_bytes = demo_pdf()
        pdf_contract = self.upload("/contracts", data=pdf_bytes).json()
        self.ready_pdf = (
            f"{self.users['owner']}/{pdf_contract['contract_id']}/source.pdf",
            pdf_bytes,
        )
        self.check(
            "valid_pdf_jpeg_png_persisted_with_detected_types",
            jpeg_contract["detected_content_type"] == "image/jpeg"
            and pdf_contract["detected_content_type"] == "application/pdf"
            and self.sdk.storage.from_("contracts").download(
                f"{self.users['owner']}/{jpeg_contract['contract_id']}/source.jpg"
            )
            == jpeg.getvalue()
            and self.sdk.storage.from_("contracts").download(
                f"{self.users['owner']}/{pdf_contract['contract_id']}/source.pdf"
            )
            == pdf_bytes,
        )
        self.request("GET", "/contracts/" + contract, 200, actor="owner")
        self.request("GET", "/contracts", 200, actor="owner")
        self.request("GET", "/contracts/" + contract, 404, actor="other")
        self.check("contract_owner_and_file_validation", True)
        self.stage = "concurrent_http_idempotency"
        key = str(uuid4())
        path = f"/contracts/{contract}/reviews"

        def create():
            return self.http.post(
                "/api/v1" + path,
                headers={"Authorization": "Bearer " + self.tokens["owner"], "Idempotency-Key": key},
                json={},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: create(), range(2)))
        self.check(
            "http_concurrent_one_creation_one_replay",
            sorted(r.status_code for r in replies) == [200, 202],
        )
        review = replies[0].json()["review_id"]
        self.check("http_replay_same_id", replies[1].json()["review_id"] == review)
        self.request("GET", "/reviews/" + review, 404, actor="other")
        self.request("GET", f"/contracts/{contract}/reviews", 200, actor="owner")
        other_contract = self.upload("/contracts").json()["contract_id"]
        self.request(
            "POST",
            f"/contracts/{other_contract}/reviews",
            409,
            actor="owner",
            headers={"Idempotency-Key": key},
            json={},
        )
        self.check(
            "db_review_job_counts_atomic",
            self.stack.sql(
                "SELECT (SELECT count(*) FROM public.contract_reviews)::text||'/'||(SELECT count(*) FROM public.review_jobs)::text;"
            ).strip()
            == "1/1",
        )
        self.leases()
        self.worker()
        report_response = self.request("GET", "/reviews/" + review, 200, actor="owner")
        self.examples.record(
            "mock_review_result",
            "GET",
            "/api/v1/reviews/" + review,
            report_response,
            "ContractReviewResponse",
        )
        report = report_response.json()
        if os.environ.get("MVP_HTTP_DIAG"):  # synthetic MOCK data only
            body = report.get("report") or {}
            print("DIAG mock_review", report.get("status"), report.get("error_code"), (body.get("overall_assessment") or {}).get("overall_risk_level"),
                  [x[:60] for x in (body.get("overall_assessment") or {}).get("limitations", [])], flush=True)
        self.check(
            "real_worker_pipeline_explicit_mock",
            report["status"] == "needs_attention"
            and report["report"]["overall_assessment"]["overall_risk_level"] == "undetermined"
            and any("MOCK AI" in x for x in report["report"]["overall_assessment"]["limitations"]),
        )
        self.ocr_compatibility(pdf_contract["contract_id"], pdf_bytes)
        self.stage = "ocr_adapter_real_worker"
        ocr_review = self.request(
            "POST",
            f"/contracts/{pdf_contract['contract_id']}/reviews",
            202,
            actor="owner",
            json={},
            headers={"Idempotency-Key": str(uuid4())},
        ).json()["review_id"]

        def run_ocr_worker():
            return subprocess.run(
                [sys.executable, "-B", "-m", "scripts.local_ocr_worker_fixture"],
                cwd=self.stack.backend,
                env=self.app_env,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            processes = [pool.submit(run_ocr_worker) for _ in range(2)]
            workers = [process.result(timeout=50) for process in processes]
        if any(worker.returncode for worker in workers):
            raise ValidationFailure("local_ocr_adapter_worker_failed")
        self.check(
            "two_worker_processes_only_one_claims_ocr_job",
            sum("claimed=true" in worker.stdout for worker in workers) == 1,
        )
        ocr_result = self.request("GET", f"/reviews/{ocr_review}", 200, actor="owner").json()
        self.check(
            "ocr_adapter_job_completed_with_real_pdf_and_mock_candidate",
            ocr_result["status"] == "completed"
            and ocr_result["report"]["overall_assessment"]["overall_risk_level"] == "undetermined"
            and any(
                "MOCK AI" in item
                for item in ocr_result["report"]["overall_assessment"]["limitations"]
            ),
        )
        self.check(
            "ocr_adapter_does_not_duplicate_durable_extractions",
            self.sdk.table("contract_extractions")
            .select("id")
            .eq("contract_id", pdf_contract["contract_id"])
            .execute()
            .data
            == [],
        )
        extraction_id = uuid4()
        derived_path = f"{self.users['owner']}/{contract}/extractions/{extraction_id}.json"
        self.sdk.storage.from_("contracts").upload(
            derived_path,
            b'{"kind":"DEMO","text":"Synthetic only"}',
            file_options={"content-type": "application/json", "upsert": "false"},
        )
        self.sdk.table("contract_extractions").insert(
            {
                "id": str(extraction_id),
                "contract_id": contract,
                "review_id": review,
                "extractor_type": "synthetic-integration",
                "status": "completed",
                "extracted_text_path": derived_path,
            }
        ).execute()
        from scripts.local_restore_drill import LocalRestoreDrill

        drill = LocalRestoreDrill(
            self.stack,
            self.sdk,
            self.users.values(),
            [
                f"{self.users['owner']}/{contract}/source.png",
                derived_path,
            ],
        )
        drill.capture()
        self.stage = "contract_deletion"
        deletion = self.request("DELETE", "/contracts/" + contract, 202, actor="owner").json()
        self.request(
            "GET", "/deletion-requests/" + deletion["deletion_request_id"], 404, actor="other"
        )
        self.request("GET", "/contracts/" + contract, 404, actor="owner")
        self.request("GET", "/reviews/" + review, 404, actor="owner")
        self.worker()
        status = self.http.get(
            deletion["status_url"], headers={"Authorization": "Bearer " + self.tokens["owner"]}
        )
        self.check(
            "deletion_completed_after_cleanup",
            status.status_code == 200 and status.json()["status"] == "completed",
        )
        rows = self.sdk.table("contracts").select("id").eq("id", contract).execute().data
        objects = self.sdk.storage.from_("contracts").list(f"{self.users['owner']}/{contract}")
        extractions = (
            self.sdk.table("contract_extractions")
            .select("id")
            .eq("contract_id", contract)
            .execute()
            .data
        )
        self.check(
            "deletion_purges_database_and_storage",
            rows == [] and objects == [] and extractions == [],
        )
        self.stage = "logical_backup_restore_drill"
        try:
            drill.restore()
            self.check(
                "logical_app_backup_and_selected_bytes_restored",
                drill.created_database and drill.created_bucket,
            )
            drill.replay_and_check(
                self.users["owner"], contract, review, deletion["deletion_request_id"]
            )
            self.check("restored_snapshot_tombstone_blocks_reads_and_work", True)
            self.check("restore_replay_purges_bytes_metadata_and_preserves_acl", True)
        finally:
            drill.close()
        self.check(
            "owned_restore_database_and_bucket_removed",
            not drill.created_database and not drill.created_bucket,
        )
        self.stage = "archive_listing"
        root = "/landlord/listings/" + self.listing
        self.request("DELETE", root, 404, actor="other")
        self.request("DELETE", root, 204, actor="owner")
        self.request("DELETE", root, 204, actor="owner")
        self.request("GET", "/rooms/" + self.listing, 404)
        self.request("POST", root + "/show", 404, actor="owner")
        self.check(
            "archive_idempotent_and_unpublished",
            self.request("GET", "/landlord/listings", 200, actor="owner").json()["items"] == [],
        )

    def worker_faults(self):
        """Real processes, real Storage bytes and DB fences; explicit mock analysis only."""
        for boundary, crash in (
            ("before_download", False),
            ("during_download", False),
            ("after_download", False),
            ("during_download", True),
        ):
            self.stage = "worker_fault_" + boundary
            contract = UUID(self.upload("/contracts").json()["contract_id"])
            review = self.request(
                "POST",
                f"/contracts/{contract}/reviews",
                202,
                actor="owner",
                json={},
                headers={"Idempotency-Key": str(uuid4())},
            ).json()["review_id"]
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "scripts.local_worker_fault_fixture",
                    "--boundary",
                    boundary,
                ],
                cwd=self.stack.backend,
                env=self.app_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    ready = pool.submit(process.stdout.readline)
                    try:
                        marker = ready.result(timeout=20)
                    except Exception:
                        process.kill()
                        process.wait(10)
                        raise ValidationFailure("worker_fault_ready_timeout") from None
                self.check(
                    "worker_pause_" + boundary + ("_crash" if crash else ""),
                    marker.strip() == "READY",
                )
                self.stack.sql(
                    f"UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE review_id='{UUID(review)}';"
                )
                self.check(
                    "expired_active_execution_not_reclaimed_" + boundary + str(crash),
                    self.sdk.rpc(
                        "claim_review_job_v2", {"p_worker_id": str(uuid4()), "p_lease_seconds": 180}
                    )
                    .execute()
                    .data
                    is None,
                )
                deletion = self.request(
                    "DELETE", f"/contracts/{contract}", 202, actor="owner"
                ).json()["deletion_request_id"]
                self.stack.sql(
                    f"UPDATE public.review_jobs SET quiescence_until=clock_timestamp()-interval '1 second' WHERE review_id='{UUID(review)}';"
                )
                self.worker()
                state = self.request(
                    "GET", f"/deletion-requests/{deletion}", 200, actor="owner"
                ).json()
                self.check(
                    "live_execution_blocks_deletion_" + boundary + str(crash),
                    state["status"] == "accepted"
                    and self.sdk.storage.from_("contracts").download(
                        f"{self.users['owner']}/{contract}/source.png"
                    )
                    == png(),
                )
                if crash:
                    process.kill()
                    process.wait(10)
                else:
                    output, _ = process.communicate("resume\n", timeout=25)
                    self.check(
                        "resumed_worker_fenced_" + boundary,
                        process.returncode == 0 and "DONE" in output,
                    )
                self.worker()
                state = self.request(
                    "GET", f"/deletion-requests/{deletion}", 200, actor="owner"
                ).json()
                self.check(
                    "cleanup_ack_allows_deletion_" + boundary + str(crash),
                    state["status"] == "completed"
                    and self.stack.sql(
                        f"SELECT count(*) FROM public.review_executions WHERE contract_id='{contract}';"
                    ).strip()
                    == "0"
                    and self.sdk.storage.from_("contracts").list(
                        f"{self.users['owner']}/{contract}"
                    )
                    == [],
                )
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(10)
                for stream in (process.stdin, process.stdout, process.stderr):
                    stream.close()

    def leases(self):
        self.stage = "real_rpc_lease_fencing"

        def claim():
            return (
                self.sdk.rpc(
                    "claim_review_job_v2", {"p_worker_id": str(uuid4()), "p_lease_seconds": 180}
                )
                .execute()
                .data
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: claim(), range(2)))
        self.check(
            "rpc_concurrent_claim_only_one_worker", sum(row is not None for row in claims) == 1
        )
        first = next(row for row in claims if row is not None)
        job_id = UUID(first["job_id"])
        self.stack.sql(
            f"UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id='{job_id}';"
        )
        second = claim()
        self.check(
            "rpc_expired_lease_recovered",
            second["job_id"] == str(job_id) and second["lease_token"] != first["lease_token"],
        )
        accepted = (
            self.sdk.rpc(
                "finish_review_job",
                {
                    "p_job_id": str(job_id),
                    "p_lease_token": first["lease_token"],
                    "p_status": "failed",
                    "p_error_code": "PIPELINE_ERROR",
                    "p_report": None,
                },
            )
            .execute()
            .data
        )
        self.check("rpc_stale_token_cannot_finish", accepted is False)
        # Explicitly expire this test lease; no sleeps waiting for a window/lease.
        self.stack.sql(
            f"UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id='{job_id}';"
        )

    def slots(self, root):
        self.stage = "real_http_concurrency_slot"
        self.stack.sql("""CREATE SCHEMA mvp_http_slot;
            CREATE FUNCTION mvp_http_slot.hold_upload() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_advisory_xact_lock(78129401); RETURN NEW; END $$;
            CREATE TRIGGER mvp_http_hold_upload BEFORE INSERT ON public.listing_media
                FOR EACH ROW EXECUTE FUNCTION mvp_http_slot.hold_upload();""")
        holder = subprocess.Popen(
            [
                "docker",
                "--context",
                "desktop-linux",
                "exec",
                "-i",
                self.stack.db_container,
                "psql",
                "-X",
                "-q",
                "-At",
                "-U",
                "postgres",
                "--dbname",
                "postgres",
                "--set",
                "ON_ERROR_STOP=1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=self.stack.env,
        )
        reader = ThreadPoolExecutor(max_workers=1)
        try:
            holder.stdin.write("BEGIN; SELECT pg_advisory_xact_lock(78129401); SELECT 'held';\n")
            holder.stdin.flush()

            def marker():
                for line in holder.stdout:
                    if line.strip() == "held":
                        return True
                return False

            if reader.submit(marker).result(timeout=10) is not True:
                raise ValidationFailure("slot_fixture_lock_failed")
            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(self.upload, root + "/media")
                try:
                    deadline = time.monotonic() + 10
                    while (
                        self.stack.sql(
                            "SELECT count(*) FROM pg_stat_activity WHERE datname='postgres' AND wait_event='advisory';"
                        ).strip()
                        == "0"
                    ):
                        if first.done() or time.monotonic() > deadline:
                            raise ValidationFailure("slot_fixture_not_waiting")
                        threading.Event().wait(0.02)
                    blocked = self.request(
                        "POST", root + "/media", 429, actor="owner", content=b"not-multipart"
                    )
                    self.check(
                        "real_http_busy_slot_429_before_body",
                        blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                        and int(blocked.headers["retry-after"]) > 0,
                    )
                finally:
                    holder.stdin.write("COMMIT;\n\\q\n")
                    holder.stdin.flush()
                    holder.wait(timeout=10)
                self.check(
                    "slot_released_after_upload_finishes",
                    first.result(timeout=30).status_code == 201,
                )
        finally:
            if holder.poll() is None:
                holder.kill()
                holder.wait(timeout=10)
            holder.stdin.close()
            holder.stdout.close()
            reader.shutdown(wait=True, cancel_futures=True)
            self.stack.sql(
                "DROP TRIGGER mvp_http_hold_upload ON public.listing_media; DROP FUNCTION mvp_http_slot.hold_upload(); DROP SCHEMA mvp_http_slot;"
            )

    def ocr_compatibility(self, contract, source):
        self.stage = "merged_ocr_compatibility"

        from app.integrations.ai.extraction_evidence import evidence_from_extraction
        from app.schemas.reviews import OverallRiskLevelEnum
        from app.services.extractions import (
            DigitalPdfExtractor,
            ExtractionOrchestrator,
            ExtractionRouter,
        )

        class NoRemoteOcr:
            def extract_page(self, *args):
                raise ValidationFailure("unexpected_remote_ocr")

        with TemporaryDirectory(prefix="safenest-demo-ocr-") as directory:
            path = Path(directory) / "demo.pdf"
            path.write_bytes(source)
            extracted = ExtractionOrchestrator(
                ExtractionRouter(DigitalPdfExtractor(40), NoRemoteOcr())
            ).extract(UUID(contract), path, "application/pdf")
            evidence = evidence_from_extraction(
                extracted,
                contract_id=UUID(contract),
                evidence_sufficient=False,
                assessed_risk=OverallRiskLevelEnum.UNDETERMINED,
            )
            self.check(
                "pymupdf_ocr_bridge_no_provider_call",
                bool(evidence.pages) and extracted.metadata.provider == "pymupdf",
            )


def main():
    parser = argparse.ArgumentParser(
        description="New disposable local Supabase + real HTTP validation, synthetic data only"
    )
    parser.add_argument(
        "--run",
        action="store_true",
        required=True,
        help="Authorize creating/removing this tool's new local stack",
    )
    parser.parse_args()
    stack = LocalMvpStack(Path(__file__).resolve().parents[1])
    validator = Validation(stack)
    result = 1
    try:
        print("phase=start_owned_local_stack", flush=True)
        validator.stage = "start_owned_local_stack"
        stack.start()
        validator.stage = "apply_migrations"
        stack.apply_migrations()
        validator.stage = "validate_sql"
        validator.check("original_bootstrap_migrations_smokes", stack.validate_sql() == 33)  # +0017, 0019 and their smokes
        passed = validator.run()
        print(f"PASS local_http_assertions={len(passed)}", flush=True)
        result = 0
    except Exception as exc:
        print(f"FAIL phase={validator.stage} exception_type={type(exc).__name__}", flush=True)
        import re

        from scripts.local_mvp_stack import LocalStackError

        if isinstance(exc, LocalStackError) and re.fullmatch(r"[a-zA-Z0-9_]{1,200}", str(exc)):
            print("local_failure_code=" + str(exc), flush=True)
        from app.integrations.supabase.errors import error_metadata

        metadata = error_metadata(exc)
        print(
            f"error_code={metadata['error_code'] or 'none'} status_code={metadata['status_code'] or 'none'}",
            flush=True,
        )
    finally:
        try:
            stack.close()
            print("PASS owned_local_stack_removed", flush=True)
        except Exception as exc:
            print(f"FAIL owned_stack_cleanup exception_type={type(exc).__name__}", flush=True)
            result = 1
    if result == 0:
        validator.examples.write(
            stack.backend.parent / "docs/api/examples/backend-local.synthetic.json"
        )
        print("PASS sanitized_local_http_examples_written", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
