import pytest

from app.integrations.ai.adapter import MockAIAdapter
from app.integrations.ai.factory import create_adapter


def test_demo_is_explicit_and_development_only():
    assert isinstance(create_adapter(demo=True, app_env="development"), MockAIAdapter)
    with pytest.raises(ValueError):
        create_adapter(demo=True, app_env="production")


@pytest.mark.parametrize(
    "factory", ["", "os:system", "user_input:run", "app.integrations.ai.adapter;bad:run"]
)
def test_external_factory_is_never_selected_from_untrusted_module_path(factory):
    with pytest.raises(ValueError):
        create_adapter(demo=False, app_env="development", factory=factory)


@pytest.mark.parametrize("environment", ["development", "test", "production"])
def test_real_mode_rejects_mock_factory_in_every_environment(environment):
    with pytest.raises(ValueError):
        create_adapter(
            demo=False, app_env=environment, factory="app.integrations.ai.adapter:MockAIAdapter"
        )


def test_provider_factory_failure_has_no_mock_fallback(monkeypatch):
    def fail(name):
        raise RuntimeError("Provider unavailable")

    monkeypatch.setattr("app.integrations.ai.factory.importlib.import_module", fail)
    with pytest.raises(RuntimeError, match="Provider unavailable"):
        create_adapter(demo=False, app_env="development", factory="app.integrations.ai.real:build")


@pytest.mark.parametrize("environment", ["development", "test", "production"])
def test_real_mode_accepts_trusted_non_mock_adapter(monkeypatch, environment):
    from types import SimpleNamespace

    adapter = SimpleNamespace(analyze=lambda context: None)
    monkeypatch.setattr(
        "app.integrations.ai.factory.importlib.import_module",
        lambda name: SimpleNamespace(build=lambda: adapter),
    )
    assert (
        create_adapter(demo=False, app_env=environment, factory="app.integrations.ai.real:build")
        is adapter
    )
