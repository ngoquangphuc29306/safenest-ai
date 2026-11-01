"""B3 admission/relay/cleanup tests; NO Docker, network, service or dotenv access."""

import base64
from unittest.mock import Mock

import pytest

from scripts import test_citation_fullstack as runner
from scripts.local_citation_stack import (
    B3StackError,
    LocalCitationStack,
    relay_frame,
    relay_response,
    relay_target,
)


def test_default_b3_cli_has_no_side_effects(monkeypatch, capsys):
    factory = Mock()
    monkeypatch.setattr(runner, "LocalCitationStack", factory)
    assert runner.main([]) == 0
    factory.assert_not_called()
    assert "--run" in capsys.readouterr().out


@pytest.mark.parametrize(
    "flag", ["--url", "--database", "--container", "--network", "--cloud", "--project"]
)
def test_b3_cli_cannot_choose_a_target(flag, monkeypatch):
    factory = Mock()
    monkeypatch.setattr(runner, "LocalCitationStack", factory)
    with pytest.raises(SystemExit) as failed:
        runner.main(["--run", flag, "forbidden"])
    assert failed.value.code == 2
    factory.assert_not_called()


@pytest.mark.parametrize(
    "path",
    [
        "//evil.invalid/rest/v1/x",
        "https://evil.invalid/rest/v1",
        "/unknown",
        "/rest/v1x",
        "/rest/v1/x\r\nHost: evil.invalid",
        "/rest/v1/x#fragment",
        "/rest/v1\\evil.invalid",
    ],
)
def test_gateway_cannot_be_used_as_an_arbitrary_proxy(path):
    with pytest.raises(B3StackError):
        relay_target(path)


@pytest.mark.parametrize(
    "path,target",
    [
        ("/rest/v1/rpc/read_trusted_registry_b2", "http://rest:3000/rpc/read_trusted_registry_b2"),
        ("/auth/v1/token?grant_type=password", "http://auth:9999/token?grant_type=password"),
        (
            "/storage/v1/object/contracts/source.pdf",
            "http://storage:5000/object/contracts/source.pdf",
        ),
    ],
)
def test_gateway_routes_only_to_fixed_internal_service_origins(path, target):
    assert relay_target(path) == target


@pytest.mark.parametrize(
    "origin",
    [
        "https://rest:3000/x",
        "http://evil.invalid:3000/x",
        "http://rest:9999/x",
        "http://user:password@rest:3000/x",
        "http://rest:3000/x#fragment",
    ],
)
def test_relay_rejects_nonlocal_or_credentialed_origins(origin):
    with pytest.raises(B3StackError):
        relay_frame("POST", origin, {}, b"")


def test_binary_pdf_and_headers_go_through_stdin_without_curl_config_injection():
    body = b"%PDF-1.7\x00\xff\r\n[DEMO]"
    frame = relay_frame(
        "POST",
        "http://storage:5000/object/contracts/source.pdf",
        {"Authorization": "Bearer synthetic-only", "X-Demo": 'a"b\\c'},
        body,
    )
    config, data = frame.splitlines()
    assert base64.b64decode(data) == body
    assert b"synthetic-only" not in frame
    decoded = base64.b64decode(config)
    assert b'url = "http://storage:5000/object/contracts/source.pdf"' in decoded
    assert b'X-Demo: a\\"b\\\\c' in decoded
    assert decoded.count(b"\nurl = ") == 0


@pytest.mark.parametrize("headers", [{"Authorization": "x\r\nurl = evil"}, {"X-\n": "test"}])
def test_relay_rejects_header_line_injection(headers):
    with pytest.raises(B3StackError):
        relay_frame("GET", "http://rest:3000/", headers, b"")


def test_relay_preserves_status_binary_and_strips_hop_headers():
    raw = b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 100\r\nContent-Type: application/pdf\r\n\r\n%PDF\x00\xff"
    status, headers, data = relay_response(raw)
    assert status == 200 and data == b"%PDF\x00\xff"
    assert headers == [("Content-Type", "application/pdf")]


def test_nonlocal_docker_context_stops_before_images_or_resources(tmp_path):
    stack = LocalCitationStack(tmp_path)
    stack.command = Mock(return_value=b"tcp://not-local.invalid:2375")
    stack.docker = Mock()
    with pytest.raises(B3StackError, match="nonlocal_docker_context"):
        stack.start()
    stack.docker.assert_not_called()
    assert not stack.root.exists()


def test_foreign_attachment_prevents_destructive_cleanup(tmp_path):
    stack = LocalCitationStack(tmp_path)
    stack.network = "synthetic-network"
    stack.containers = {"db": "owned-id"}
    stack.inspect_network = Mock(return_value={"Containers": {"foreign-id": {}}})
    stack.docker = Mock()
    with pytest.raises(B3StackError, match="foreign_network_attachment"):
        stack.close()
    stack.docker.assert_not_called()


@pytest.mark.parametrize("error", [RuntimeError("synthetic-failure"), KeyboardInterrupt()])
def test_setup_failure_or_cancel_always_attempts_owned_cleanup(error, monkeypatch):
    stack = Mock()
    stack.start.side_effect = error
    monkeypatch.setattr(runner, "LocalCitationStack", lambda *_: stack)
    if isinstance(error, KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            runner.main(["--run"])
    else:
        assert runner.main(["--run"]) == 1
    stack.close.assert_called_once()


def test_unknown_container_identity_fails_closed_before_delete(tmp_path):
    stack = LocalCitationStack(tmp_path)
    stack.containers = {"db": "owned-id"}
    stack.inspect_container = Mock(side_effect=B3StackError("unsafe_container"))
    stack.docker = Mock()
    with pytest.raises(B3StackError, match="unsafe_container"):
        stack.close()
    stack.docker.assert_not_called()


def test_foreign_filesystem_owner_marker_is_not_deleted(tmp_path):
    stack = LocalCitationStack(tmp_path)
    stack.root.mkdir(parents=True)
    marker = stack.root / "owner.txt"
    marker.write_text("somebody-else", encoding="utf-8")
    with pytest.raises(B3StackError, match="unsafe_local_cleanup"):
        stack.close()
    assert marker.exists()


@pytest.mark.parametrize("mode", ["lost", "malformed"])
def test_ack_fault_injection_preserves_null_metadata_and_real_rpc_first(mode):
    validation = Mock()
    validation.rpc.return_value = True
    sink = runner.FaultAcknowledgements(validation, mode)
    event = {"kind": "finish", "metadata": None, "artifact_digest": None}
    assert sink.rpc("record_review_component_event", p_event=event) is True
    validation.rpc.assert_called_once_with("record_review_component_event", p_event=event)
    event = {"kind": "start", "metadata": {"stage": "backend_validation"}}
    result = sink.rpc("record_review_component_event", p_event=event)
    assert result == (False if mode == "lost" else {"accepted": True})
    assert validation.rpc.call_count == 2
