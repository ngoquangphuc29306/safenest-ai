"""B2 runner admission tests without Docker, software installs or network."""

from unittest.mock import Mock

import pytest

from scripts import local_registry_b2 as runner


def test_import_and_default_cli_do_not_create_or_connect_to_database(monkeypatch, capsys):
    factory = Mock()
    monkeypatch.setattr(runner, "DisposableCitationDatabase", factory)
    runner.main([])
    assert "--run" in capsys.readouterr().out
    factory.assert_not_called()


@pytest.mark.parametrize("option", ["--url", "--container", "--database", "--cloud", "--project"])
def test_no_external_target_override_is_available(option, monkeypatch):
    factory = Mock()
    monkeypatch.setattr(runner, "DisposableCitationDatabase", factory)
    with pytest.raises(SystemExit) as error:
        runner.main(["--run", option, "not-allowed"])
    assert error.value.code == 2
    factory.assert_not_called()


def test_failed_local_setup_still_attempts_owned_cleanup(monkeypatch):
    db = Mock()
    db.start.side_effect = RuntimeError("synthetic-local-failure")
    monkeypatch.setattr(runner, "DisposableCitationDatabase", lambda: db)
    with pytest.raises(RuntimeError, match="synthetic-local-failure"):
        runner.main(["--run"])
    db.close.assert_called_once()
    db.sql.assert_not_called()
