import pytest

from scripts.test_local_lifecycle_concurrency import validate_target


@pytest.mark.parametrize("name",["postgres","production","https://project.supabase.co","safenest_mvp_validation_bad';DROP DATABASE postgres;--"])
def test_local_check_rejects_any_target_outside_validation_namespace(name):
    with pytest.raises(ValueError):
        validate_target(name)
