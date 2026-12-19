"""Settings and filesystem layout."""

from __future__ import annotations

from earth_agent.config import REPO_ROOT, Settings, get_settings


def test_repo_root_contains_pyproject():
    assert (REPO_ROOT / "pyproject.toml").is_file()


def test_settings_singleton_is_cached():
    assert get_settings() is get_settings()


def test_derived_paths_sit_under_the_data_dir(tmp_path):
    settings = Settings(data_dir=tmp_path)
    assert settings.raw_dir.parent == tmp_path
    assert settings.derived_dir.parent == tmp_path
    assert settings.boundaries_dir.parent == tmp_path


def test_env_prefix_overrides_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("EARTH_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("EARTH_AGENT_FREE_TIER_ANSWERS_PER_MONTH", "5")
    settings = Settings()
    assert settings.data_dir == tmp_path
    assert settings.free_tier_answers_per_month == 5


def test_product_requirements_have_sane_defaults():
    """U1 (60-second answers) is a product requirement. U5's monthly allowance
    is unlimited (0) by the owner's decision of 2026-12-19 (ADR 0044)."""
    settings = Settings()
    assert settings.answer_timeout_seconds == 60
    assert settings.free_tier_answers_per_month == 0
