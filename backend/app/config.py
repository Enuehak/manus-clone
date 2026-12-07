"""Settings. All values come from env vars (12-factor) so the same image runs locally and on OpenShift."""
from __future__ import annotations
import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    data_dir: str = field(default_factory=lambda: _env("DATA_DIR", "/data"))
    # sqlite:///path  (default, on PVC)  |  postgresql://... (optional, needs psycopg)
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", ""))
    secret_key: str = field(default_factory=lambda: _env("SECRET_KEY", ""))  # Fernet key; generated into DATA_DIR if empty
    app_token: str = field(default_factory=lambda: _env("APP_TOKEN", ""))    # optional single-user bearer token
    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", ""))

    # model layer
    default_model: str = field(default_factory=lambda: _env("DEFAULT_MODEL", "ollama_chat/lfm3:1.7b"))
    ollama_base_url: str = field(default_factory=lambda: _env("OLLAMA_BASE_URL", "http://ollama:11434"))
    ollama_think: bool = field(default_factory=lambda: _env("OLLAMA_THINK", "0") == "1")
    ollama_keep_alive: str = field(default_factory=lambda: _env("OLLAMA_KEEP_ALIVE", "30m"))
    ollama_num_predict: int = field(default_factory=lambda: int(_env("OLLAMA_NUM_PREDICT", "1024")))
    llm_debug_log: str = field(default_factory=lambda: _env("LLM_DEBUG_LOG", ""))
    llm_timeout: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT", "180")))
    llm_fallback_models: str = field(default_factory=lambda: _env("LLM_FALLBACK_MODELS"))
    # The built-in model is the local Ollama one. When it is not running (scaled to 0 to fit the quota,
    # or still booting) a registered key answers instead, so a default chat does not die on three bad replies.
    builtin_auto_route: bool = field(default_factory=lambda: _env("BUILTIN_AUTO_ROUTE", "1") == "1")

    # Single-process maintenance. Zero disables the corresponding periodic SQLite operation.
    ops_enabled: bool = field(default_factory=lambda: _env("OPS_ENABLED", "1") == "1")
    ops_interval: int = field(default_factory=lambda: max(5, int(_env("OPS_INTERVAL_SECONDS", "60"))))
    ops_stale_seconds: int = field(default_factory=lambda: max(60, int(_env("OPS_STALE_SECONDS", "7200"))))
    ops_sandbox_seconds: int = field(default_factory=lambda: max(60, int(_env("OPS_SANDBOX_SECONDS", "86400"))))
    ops_min_free_bytes: int = field(default_factory=lambda: max(0, int(_env("OPS_MIN_FREE_BYTES", "67108864"))))
    ops_provider_timeout: float = field(default_factory=lambda: max(1, float(_env("OPS_PROVIDER_TIMEOUT", "4"))))
    ops_provider_ttl: int = field(default_factory=lambda: max(5, int(_env("OPS_PROVIDER_TTL_SECONDS", "60"))))
    ops_backup_dir: str = field(default_factory=lambda: _env("OPS_BACKUP_DIR"))
    ops_backup_seconds: int = field(default_factory=lambda: max(0, int(_env("OPS_BACKUP_SECONDS", "86400"))))
    ops_backup_keep: int = field(default_factory=lambda: max(1, int(_env("OPS_BACKUP_KEEP", "3"))))
    ops_integrity_seconds: int = field(default_factory=lambda: max(0, int(_env("OPS_INTEGRITY_SECONDS", "86400"))))
    ops_vacuum_seconds: int = field(default_factory=lambda: max(0, int(_env("OPS_VACUUM_SECONDS", "604800"))))
    ops_log_bytes: int = field(default_factory=lambda: max(1024, int(_env("OPS_LOG_BYTES", "5242880"))))
    ops_log_keep: int = field(default_factory=lambda: max(1, int(_env("OPS_LOG_KEEP", "2"))))

    # agent
    max_steps: int = field(default_factory=lambda: int(_env("MAX_STEPS", "8")))
    max_turns_per_step: int = field(default_factory=lambda: int(_env("MAX_TURNS_PER_STEP", "6")))
    agent_time_budget: float = field(default_factory=lambda: float(_env("AGENT_TIME_BUDGET", "420")))
    agent_token_budget: int = field(default_factory=lambda: int(_env("AGENT_TOKEN_BUDGET", "240000")))
    max_subagents: int = field(default_factory=lambda: int(_env("MAX_SUBAGENTS", "3")))
    verify_steps: bool = field(default_factory=lambda: _env("VERIFY_STEPS", "1") == "1")
    intent_expansion: bool = field(default_factory=lambda: _env("INTENT_EXPANSION", "1") == "1")
    # default thinking depth when a chat frame sends no thinking_mode: fast | balanced | deep
    thinking_mode: str = field(default_factory=lambda: _env("THINKING_MODE", "balanced"))

    # sandbox: local | kubernetes | docker
    sandbox_mode: str = field(default_factory=lambda: _env("SANDBOX_MODE", "local"))
    sandbox_image: str = field(default_factory=lambda: _env("SANDBOX_IMAGE", "ghcr.io/OWNER/manus-clone-sandbox:latest"))
    sandbox_namespace: str = field(default_factory=lambda: _env("SANDBOX_NAMESPACE", ""))
    sandbox_cpu_limit: str = field(default_factory=lambda: _env("SANDBOX_CPU_LIMIT", "500m"))
    sandbox_mem_limit: str = field(default_factory=lambda: _env("SANDBOX_MEM_LIMIT", "1Gi"))
    sandbox_cpu_request: str = field(default_factory=lambda: _env("SANDBOX_CPU_REQUEST", "100m"))
    sandbox_mem_request: str = field(default_factory=lambda: _env("SANDBOX_MEM_REQUEST", "512Mi"))
    sandbox_ttl_seconds: int = field(default_factory=lambda: int(_env("SANDBOX_TTL_SECONDS", "3600")))
    sandbox_max_pods: int = field(default_factory=lambda: int(_env("SANDBOX_MAX_PODS", "2")))
    sandbox_ready_timeout: int = field(default_factory=lambda: int(_env("SANDBOX_READY_TIMEOUT", "180")))
    preview_route_domain: str = field(default_factory=lambda: _env("PREVIEW_ROUTE_DOMAIN", ""))  # empty = let OpenShift assign
    public_base_url: str = field(default_factory=lambda: _env("PUBLIC_BASE_URL", ""))

    # Alexa custom skill (NUGU candle -> Alexa -> POST /api/v1/alexa/webhook)
    alexa_skill_id: str = field(default_factory=lambda: _env("ALEXA_SKILL_ID", ""))       # empty = accept any skill
    alexa_answer_timeout: float = field(default_factory=lambda: float(_env("ALEXA_ANSWER_TIMEOUT", "6")))
    alexa_background_run: str = field(default_factory=lambda: _env("ALEXA_BACKGROUND_RUN", "auto").strip().lower())
    # spoken answers as MP3 in an SSML <audio> tag. fixed = built-in Korean prompts only (nothing private is
    # sent to the TTS service), auto = also Korean model answers, always = every answer, off
    alexa_audio: str = field(default_factory=lambda: _env("ALEXA_AUDIO", "fixed").strip().lower())
    alexa_tts_timeout: float = field(default_factory=lambda: float(_env("ALEXA_TTS_TIMEOUT", "2.5")))
    tts_engine: str = field(default_factory=lambda: _env("TTS_ENGINE", "auto").strip().lower())  # auto|edge|off
    tts_voice_ko: str = field(default_factory=lambda: _env("TTS_VOICE_KO", "ko-KR-SunHiNeural"))
    tts_voice_en: str = field(default_factory=lambda: _env("TTS_VOICE_EN", "en-US-JennyNeural"))

    # search
    search_endpoint: str = field(default_factory=lambda: _env("SEARCH_ENDPOINT", "https://html.duckduckgo.com/html/"))

    # image generation: empty = draw the chart/diagram/poster SVG locally (no key, no network).
    # Set to a free text-to-image endpoint (pollinations, a self-hosted SD, ...) to try it first;
    # any failure falls back to the local SVG, so the tool always returns an image.
    image_api_url: str = field(default_factory=lambda: _env("IMAGE_API_URL", ""))
    image_api_timeout: float = field(default_factory=lambda: float(_env("IMAGE_API_TIMEOUT", "45")))

    # distributed workers (GitHub Actions + VPS pool). WORKER_MODE=off keeps the local/kubernetes
    # sandbox path exactly as before; auto lets sub-agent work spill onto the configured pool.
    worker_mode: str = field(default_factory=lambda: _env("WORKER_MODE", "off"))            # off | dry_run | auto
    worker_pool: str = field(default_factory=lambda: _env("WORKER_POOL", ""))                # JSON list of nodes
    vps_workers: str = field(default_factory=lambda: _env("VPS_WORKERS", ""))               # JSON or comma list
    worker_strategy: str = field(default_factory=lambda: _env("WORKER_STRATEGY", "least_busy"))  # least_busy | round_robin
    worker_dispatch_subagents: bool = field(default_factory=lambda: _env("WORKER_DISPATCH_SUBAGENTS", "1") == "1")
    # Remote work is not bound by MAX_SUBAGENTS (that guards local pods). 0 = as wide as the pool
    # itself (sum of node concurrency), which is the "unlimited workers" default.
    distributed_max_workers: int = field(default_factory=lambda: int(_env("DISTRIBUTED_MAX_WORKERS", "0")))
    worker_dispatch_timeout: float = field(default_factory=lambda: float(_env("WORKER_DISPATCH_TIMEOUT", "120")))
    worker_async_timeout: float = field(default_factory=lambda: float(_env("WORKER_ASYNC_TIMEOUT", "1800")))
    worker_health_ttl: float = field(default_factory=lambda: float(_env("WORKER_HEALTH_TTL", "30")))
    worker_health_timeout: float = field(default_factory=lambda: float(_env("WORKER_HEALTH_TIMEOUT", "4")))
    worker_max_failures: int = field(default_factory=lambda: int(_env("WORKER_MAX_FAILURES", "3")))
    worker_circuit_seconds: float = field(default_factory=lambda: float(_env("WORKER_CIRCUIT_SECONDS", "120")))
    worker_max_attempts: int = field(default_factory=lambda: int(_env("WORKER_MAX_ATTEMPTS", "3")))
    worker_max_turns: int = field(default_factory=lambda: int(_env("WORKER_MAX_TURNS", "8")))
    worker_script: str = field(default_factory=lambda: _env("WORKER_SCRIPT", "/opt/mc/worker.py"))
    worker_ssh_timeout: float = field(default_factory=lambda: float(_env("WORKER_SSH_TIMEOUT", "60")))
    worker_poll_interval: float = field(default_factory=lambda: float(_env("WORKER_POLL_INTERVAL", "5")))
    worker_github_timeout: float = field(default_factory=lambda: float(_env("WORKER_GITHUB_TIMEOUT", "900")))

    # GitHub Actions dispatch
    github_token: str = field(default_factory=lambda: _env("GITHUB_WORKER_TOKEN", ""))
    github_repo: str = field(default_factory=lambda: _env("GITHUB_WORKER_REPO", ""))          # owner/repo
    github_workflow: str = field(default_factory=lambda: _env("GITHUB_WORKER_WORKFLOW", "worker-dispatch.yml"))
    github_ref: str = field(default_factory=lambda: _env("GITHUB_WORKER_REF", "main"))
    github_runner_os: str = field(default_factory=lambda: _env("GITHUB_WORKER_RUNNER_OS", "windows-latest"))

    # worker -> backend callbacks
    worker_callback_base: str = field(default_factory=lambda: _env("WORKER_CALLBACK_BASE", ""))
    worker_callback_secret: str = field(default_factory=lambda: _env("WORKER_CALLBACK_SECRET", ""))

    @property
    def db_path(self) -> str:
        if self.database_url.startswith("sqlite:///"):
            return self.database_url[len("sqlite:///"):]
        return os.path.join(self.data_dir, "manus.db")

    @property
    def files_dir(self) -> str:
        return os.path.join(self.data_dir, "files")

    @property
    def worker_pool_json(self) -> str:
        """WORKER_POOL wins; VPS_WORKERS is accepted as a shorter alias (JSON array or comma list)."""
        return self.worker_pool or self.vps_workers


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
