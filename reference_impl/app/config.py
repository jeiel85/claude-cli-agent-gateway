from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)


class ClaudeSettings(BaseModel):
    executable: str = "claude"
    minimum_version: str = "0.0.0"
    model: str = "sonnet"
    safe_mode: bool = True
    no_session_persistence: bool = True
    tools: tuple[str, ...] = ("Read", "Grep", "Glob")
    allowed_tools: tuple[str, ...] = ("Read", "Grep", "Glob")
    disallowed_tools: tuple[str, ...] = (
        "Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch",
    )
    mcp_enabled: bool = False


class AgentSettings(BaseModel):
    provider: str = "claude_cli"
    claude: ClaudeSettings = Field(default_factory=ClaudeSettings)


class QueueSettings(BaseModel):
    max_queued: int = 20
    max_concurrency: int = 1


class ProfileSettings(BaseModel):
    max_turns: int
    timeout_seconds: float
    max_output_bytes: int


class WorkspaceSettings(BaseModel):
    id: str
    name: str
    roots: tuple[str, ...]
    denied_globs: tuple[str, ...] = ()


class RetentionSettings(BaseModel):
    attachments_hours: int = 24
    content_days: int = 30
    diagnostics_days: int = 7
    metadata_days: int = 90
    cleanup_interval_hours: float = 6.0
    backup_keep_count: int = 7


class ObservabilitySettings(BaseModel):
    """`metrics_token`, if set, is a secret (see AuthSettings docstring) and must
    only be supplied via `AGENT_GATEWAY_OBSERVABILITY__METRICS_TOKEN`. Prometheus
    scrapers cannot do cookie-based login, so /metrics uses a bearer token instead
    of the owner session (docs/11_OBSERVABILITY_AND_OPERATIONS.md #2)."""

    metrics_token: str | None = None


class AuthSettings(BaseModel):
    """docs/07_SECURITY_MODEL.md #5 + docs/13 GOAL 9: owner login for PERSONAL_CLI
    mode (OIDC is TEAM_MANAGED-only per docs/01_SCOPE_AND_OPERATING_MODES.md #3.2).

    `owner_password_hash` is a secret and, like `CLAUDE_CODE_OAUTH_TOKEN`, must only
    be supplied via the `AGENT_GATEWAY_AUTH__OWNER_PASSWORD_HASH` environment
    variable / secret store - never committed to config.yaml (docs/07 #6). Generate
    a hash with `python -m app.security.hash_password`.
    """

    enabled: bool = True
    session_ttl_hours: float = 12.0
    cookie_name: str = "agent_gateway_session"
    cookie_secure: bool = True
    owner_password_hash: str | None = None


class AppMeta(BaseModel):
    name: str = "Claude CLI Agent Gateway"
    mode: str = "PERSONAL_CLI"
    bind_host: str = "127.0.0.1"
    bind_port: int = 8080
    data_dir: str = "./data"
    log_level: str = "INFO"
    # When set, logs also rotate to <log_dir>/gateway.log (docs/10 #3 / docs/13
    # GOAL 10) instead of relying solely on a service wrapper's own rotation.
    log_dir: str | None = None


_DEFAULT_PROFILES: dict[str, ProfileSettings] = {
    "quick": ProfileSettings(max_turns=8, timeout_seconds=120, max_output_bytes=8_388_608),
    "standard": ProfileSettings(max_turns=20, timeout_seconds=300, max_output_bytes=16_777_216),
    "deep": ProfileSettings(max_turns=40, timeout_seconds=600, max_output_bytes=33_554_432),
}

_DEFAULT_WORKSPACE_ROOT = str(Path(__file__).resolve().parent.parent)


class Settings(BaseSettings):
    """Layered configuration: code defaults -> config.yaml -> env vars -> secret store.

    Secret values (e.g. CLAUDE_CODE_OAUTH_TOKEN) are never modeled here; they are
    injected directly into the Claude CLI subprocess environment by
    ClaudeCliProvider.build_environment(), sourced from the process environment
    (which an ops secret store populates at process start).
    """

    model_config = SettingsConfigDict(
        env_prefix="AGENT_GATEWAY_",
        env_nested_delimiter="__",
        yaml_file=os.environ.get("AGENT_GATEWAY_CONFIG", "config.yaml"),
        extra="ignore",
    )

    app: AppMeta = Field(default_factory=AppMeta)
    agent: AgentSettings = Field(default_factory=AgentSettings)
    queue: QueueSettings = Field(default_factory=QueueSettings)
    profiles: dict[str, ProfileSettings] = Field(default_factory=lambda: dict(_DEFAULT_PROFILES))
    workspaces: tuple[WorkspaceSettings, ...] = Field(
        default_factory=lambda: (
            WorkspaceSettings(
                id="reference-impl",
                name="Reference Implementation (self)",
                roots=(_DEFAULT_WORKSPACE_ROOT,),
            ),
        )
    )
    retention: RetentionSettings = Field(default_factory=RetentionSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            YamlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )


def load_settings() -> Settings:
    return Settings()
