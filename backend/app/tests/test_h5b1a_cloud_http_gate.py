"""Phase III-H5-B.1a Cloud HTTP gate tool: offline only (httpx.MockTransport, a temp backup file); no network, no secret."""

import base64
import json

import httpx
import pytest

from scripts import h5b1a_cloud_http_gate as gate

PAYLOAD = {"model_id": "m", "dataset_kind": "corpus"}


def _jwt(**claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"h.{body}.s"


def _client(handler):
    return httpx.Client(base_url=gate.BASE_URL, transport=httpx.MockTransport(handler))


def test_plan_is_exactly_90_sequential_calls_to_the_three_read_rpcs_with_exact_dense_scan():
    plan = gate.build_plan(PAYLOAD)
    assert len(plan) == 90
    assert {n for n, _ in plan} == set(gate.ALLOWED)
    dense = [b for n, b in plan if n == "legal_rag_search"]
    assert all(b["p_approximate"] is False and len(b["p_query"]) == 768 for b in dense)
    assert all(b["p_namespace_id"] == gate.NAMESPACE_ID for _, b in plan)


def test_key_must_be_a_service_role_jwt_of_the_expected_project():
    assert gate.check_key(_jwt(ref=gate.PROJECT_REF, role="service_role"))
    for bad in (_jwt(ref="other", role="service_role"), _jwt(ref=gate.PROJECT_REF, role="anon"), "sb_secret_x", ""):
        with pytest.raises(gate.GateError) as caught:
            gate.check_key(bad)
        assert bad not in str(caught.value) or not bad


def test_all_green_passes_and_results_carry_no_rows():
    plan = gate.build_plan(PAYLOAD)
    run = gate.run_plan(_client(lambda r: httpx.Response(200, json=[{"secret": "x"}] * 3)), plan)
    out = gate.summarize(run)
    assert out["verdict"] == "PASS" and all(v["http_200"] == 30 for v in out["per_rpc"].values())
    assert "secret" not in json.dumps(out)


def test_first_error_stops_the_run_without_retry():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500, json={"code": "57014", "message": "canceling statement"})

    out = gate.summarize(gate.run_plan(_client(handler), gate.build_plan(PAYLOAD)))
    assert len(calls) == 1 and out["verdict"].startswith("STOP") and out["stopped"]["code"] == "57014"


def test_p95_above_threshold_is_a_stop():
    run = {"results": {n: {"ms": [100] * 28 + [2000, 2000], "http": [200] * 30, "rows": [1] * 30} for n in gate.ALLOWED}, "stopped": None}
    assert gate.summarize(run)["verdict"] == "STOP: p95 above threshold"


def test_disallowed_rpc_is_refused_before_any_request():
    with pytest.raises(gate.GateError):
        gate.run_plan(_client(lambda r: pytest.fail("no request expected")), [("legal_rag_finish_run", {})])


def test_namespace_payload_comes_from_the_backup_row_and_checks_the_id(tmp_path):
    row = json.dumps({**PAYLOAD, "namespace_id": gate.NAMESPACE_ID})
    ok = tmp_path / "d.sql"
    ok.write_text(f"COPY public.legal_rag_namespaces (a) FROM stdin;\n{gate.NAMESPACE_ID}\t{row}\t...\n\\.\n", encoding="utf-8")
    assert gate.namespace_payload(ok) == PAYLOAD
    bad = tmp_path / "b.sql"
    bad.write_text(ok.read_text(encoding="utf-8").replace(gate.NAMESPACE_ID, "0" * 64, 1), encoding="utf-8")
    with pytest.raises(gate.GateError):
        gate.namespace_payload(bad)


def test_non_json_error_body_is_a_clean_stop_not_a_crash():
    out = gate.summarize(gate.run_plan(_client(lambda r: httpx.Response(502, text="<html>bad gateway</html>")), gate.build_plan(PAYLOAD)))
    assert out["verdict"].startswith("STOP") and out["stopped"]["reason"] == "HTTP 502"


def test_run_refuses_an_oversized_plan_or_a_client_for_another_host():
    with pytest.raises(gate.GateError):
        gate.run_plan(_client(lambda r: httpx.Response(200, json=[])), gate.build_plan(PAYLOAD) * 2)
    other = httpx.Client(base_url="https://example.invalid/rest/v1", transport=httpx.MockTransport(lambda r: pytest.fail("no request")))
    with pytest.raises(gate.GateError):
        gate.run_plan(other, gate.build_plan(PAYLOAD))


def test_only_posts_to_the_three_rpcs_and_the_result_has_no_key_vector_or_text():
    seen, key = [], _jwt(ref=gate.PROJECT_REF, role="service_role")

    def handler(request):
        seen.append((request.method, request.url.host, request.url.path))
        return httpx.Response(200, json=[{"text": "LEGAL TEXT", "embedding": [0.1] * 768}])

    client = httpx.Client(base_url=gate.BASE_URL, headers={"Authorization": f"Bearer {key}"}, transport=httpx.MockTransport(handler))
    text = json.dumps(gate.summarize(gate.run_plan(client, gate.build_plan(PAYLOAD))))
    assert len(seen) == 90 and {m for m, _, _ in seen} == {"POST"} and {h for _, h, _ in seen} == {f"{gate.PROJECT_REF}.supabase.co"}
    assert {p for _, _, p in seen} == {f"/rest/v1/rpc/{n}" for n in gate.ALLOWED}
    assert key not in text and "LEGAL TEXT" not in text and "0.1" not in text and "SYNTHETIC" in text


def test_the_tool_never_reads_env_files_or_environment_credentials():
    source = gate.__file__
    code = open(source, encoding="utf-8").read()
    assert not any(w in code for w in ("os.environ", "getenv", ".env\"", ".mcp.json", "keyring", "Credential"))
    assert "getpass.getpass" in code
