"""Central configuration and filesystem layout.

Paths are resolved relative to the repository root so that scripts, tests and the
API all agree on where data lives, whatever directory they are started from.

Secrets are never stored here. Earthdata credentials are read from the
environment or from a ``.netrc`` file, which is the mechanism ``earthaccess``
itself uses. See ``docs/decisions/0004-earthdata-credentials.md``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from earth_agent.paths import REPO_ROOT

__all__ = ["REPO_ROOT", "Settings", "get_settings"]


class Settings(BaseSettings):
    """Runtime settings, overridable by environment variables prefixed ``EARTH_AGENT_``."""

    model_config = SettingsConfigDict(
        env_prefix="EARTH_AGENT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Filesystem layout -------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data")
    registry_dir: Path = Field(default=REPO_ROOT / "src" / "earth_agent" / "registry" / "products")
    benchmark_dir: Path = Field(default=REPO_ROOT / "benchmark")
    docs_dir: Path = Field(default=REPO_ROOT / "docs")

    #: Base URL of a published store mirror (P4-13, ADR 0036) - e.g. a GitHub
    #: release's download URL. Unset everywhere the store is on local disk;
    #: set on a host that cannot carry it, which then fetches each file it
    #: needs on first use, SHA-256 verified. See earth_agent.data.mirror.
    store_url: str | None = Field(default=None)

    # --- Local language model ---------------------------------------------
    # Default points at a local Ollama server. Confirmed present on the dev
    # machine; the model tag is decided by the P0-07 bake-off.
    ollama_base_url: str = Field(default="http://localhost:11434")
    #: ADR 0041: the bearer token a remote model server (the Oracle Cloud
    #: server in ``deploy/model-server/``) requires. Sent only over HTTPS, or
    #: to localhost - see :func:`earth_agent.agent.model_http.auth_headers`.
    ollama_api_key: SecretStr | None = Field(default=None)
    planner_model: str = Field(default="qwen2.5:3b-instruct")
    #: ADR 0037: the Ollama model that rewords a question the rule parser
    #: could not read, for the user to confirm. Unset (or empty) turns the
    #: rewrite step off - the default, and the only possibility on a host
    #: with no local model.
    rewrite_model: str | None = Field(default=None)
    rewrite_timeout_seconds: float = Field(default=60.0)
    #: ADR 0038: the Ollama model that chooses extra analyses and writes the
    #: report around a computed answer, with every number filled in by the
    #: app. Unset (or empty) turns the report step off - the default, and the
    #: only possibility on a host with no local model.
    report_model: str | None = Field(default=None)
    report_timeout_seconds: float = Field(default=120.0)

    # --- Hosted models, free tiers (ADR 0042) -------------------------------
    #: Which model backends to try, in order, for both AI steps. A name is
    #: skipped when it is not configured: gemini/groq without a key, ollama
    #: without rewrite_model/report_model. The plain answer is always last.
    llm_order: str = Field(default="gemini,groq,ollama")
    #: Turn an AI step off even when a backend is configured.
    ai_rewrite: bool = Field(default=True)
    ai_report: bool = Field(default=True)
    #: Seconds to wait for a hosted model before moving to the next one.
    llm_timeout_seconds: float = Field(default=60.0)
    gemini_api_key: SecretStr | None = Field(default=None)
    gemini_base_url: str = Field(default="https://generativelanguage.googleapis.com/v1beta/openai/")
    gemini_model: str = Field(default="gemini-flash-lite-latest")
    groq_api_key: SecretStr | None = Field(default=None)
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1")
    groq_model: str = Field(default="openai/gpt-oss-20b")

    # --- Behaviour ---------------------------------------------------------
    # Hard ceiling for a single answer, in seconds. Product requirement U1.
    answer_timeout_seconds: int = Field(default=60)
    # Free-tier allowance. Product requirement U5. 0 = unlimited, the default
    # since the owner's decision of 2026-12-19 (ADR 0044).
    free_tier_answers_per_month: int = Field(default=0)

    @property
    def raw_dir(self) -> Path:
        """Downloaded NASA granules. Never committed; reproducible from the registry."""
        return self.data_dir / "raw"

    @property
    def derived_dir(self) -> Path:
        """Per-district aggregates and climatologies. The product reads only these."""
        return self.data_dir / "derived"

    @property
    def boundaries_dir(self) -> Path:
        """Administrative boundary files and their district code lookup tables."""
        return self.data_dir / "boundaries"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings()
