"""Admission observations are mocked here. No Docker, SDK or mutation is invoked."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.local_citation_stack import LocalCitationStack
from scripts.local_worker_security import admit_worker_security


def stack():
    obj = object.__new__(LocalCitationStack)
    obj.database = "safenest_mvp_validation_" + "b" * 32
    obj.service = "SYNTHETIC_LOCAL_KEY"
    obj.url = "http://127.0.0.1:12345"
    obj.server = SimpleNamespace(server_address=("127.0.0.1", 12345), server_port=12345)
    obj.containers = {name: name + "-owned" for name in ("db", "auth", "rest", "storage")}
    obj.command = Mock(return_value=b"npipe:////./pipe/dockerDesktopLinuxEngine\n")
    obj.inspect_network = Mock(return_value={"Containers": dict.fromkeys(obj.containers.values())})

    def inspect(name):
        setting = {
            "auth": "GOTRUE_DB_DATABASE_URL",
            "rest": "PGRST_DB_URI",
            "storage": "DATABASE_URL",
        }
        env = (
            [setting[name] + "=postgresql://synthetic@db:5432/" + obj.database]
            if name != "db"
            else []
        )
        return {"State": {"Running": True}, "Config": {"Env": env}}

    obj.inspect_container = Mock(side_effect=inspect)
    obj.readiness = dict(
        database=obj.database,
        environment="disposable_local",
        nonce="synthetic-nonce",
        statement_timeout_ms=500,
    )
    obj.relay = Mock(side_effect=lambda *args: (200, [], json.dumps(obj.readiness).encode()))
    obj.sql = Mock(side_effect=AssertionError("gate must not mutate SQL"))
    return obj


def test_gate_combines_engine_ownership_actual_service_database_and_readiness():
    obj = stack()
    target = admit_worker_security(obj, "synthetic-nonce")
    assert target.database == obj.database and target.statement_timeout_ms == 500
    assert target.url == obj.url and obj.service not in repr(target)
    assert obj.inspect_container.call_count == 4
    obj.sql.assert_not_called()
    assert obj.relay.call_args.args[1] == "/rest/v1/rpc/worker_security_readiness"


@pytest.mark.parametrize(
    "field,value",
    [
        ("database", "postgres"),
        ("environment", "production"),
        ("nonce", "different"),
        ("statement_timeout_ms", 0),
    ],
)
def test_forged_or_unbounded_database_readiness_fails_closed(field, value):
    obj = stack()
    obj.readiness[field] = value
    with pytest.raises((ValueError, RuntimeError)):
        admit_worker_security(obj, "synthetic-nonce")
    obj.sql.assert_not_called()


@pytest.mark.parametrize("damage", ["cloud", "engine", "foreign", "database", "stopped"])
def test_no_environment_flag_can_override_target_or_ownership_mismatch(damage, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_WORKER_V3", "true")
    obj = stack()
    if damage == "cloud":
        obj.url = "https://example.supabase.co"
    elif damage == "engine":
        obj.command.return_value = b"tcp://remote.invalid:2375"
    elif damage == "foreign":
        obj.inspect_network.return_value["Containers"]["not-owned"] = {}
    elif damage == "database":
        obj.inspect_container.side_effect = None
        obj.inspect_container.return_value = {"State": {"Running": True}, "Config": {"Env": []}}
    else:
        obj.inspect_container.side_effect = None
        obj.inspect_container.return_value = {"State": {"Running": False}}
    with pytest.raises(ValueError):
        admit_worker_security(obj, "synthetic-nonce")
    obj.sql.assert_not_called()
    obj.relay.assert_not_called()


def test_arbitrary_client_or_opt_in_flag_does_not_issue_admission():
    with pytest.raises(ValueError):
        admit_worker_security(SimpleNamespace(), "synthetic")
    with pytest.raises(TypeError):
        admit_worker_security(stack(), "synthetic-nonce", allow_cloud=True)
