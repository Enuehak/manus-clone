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
    llm_timeout: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT", "180")))

    # agent
    max_steps: int = field(default_factory=lambda: int(_env("MAX_STEPS", "8")))
    max_turns_per_step: int = field(default_factory=lambda: int(_env("MAX_TURNS_PER_STEP", "6")))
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
    # Korean speech: Alexa's own TTS has no ko-KR voice, so the answer is an SSML <audio> tag pointing at
    # /api/v1/alexa/audio/<id>.mp3, synthesised here. `auto` = edge-tts, then gTTS when importable;
    # `silent` (or a failed synthesis) still serves a valid MP3 so the endpoint never breaks.
    alexa_tts_engine: str = field(default_factory=lambda: _env("ALEXA_TTS_ENGINE", "auto").strip().lower())
    alexa_tts_voice_ko: str = field(default_factory=lambda: _env("ALEXA_TTS_VOICE_KO", "ko-KR-SunHiNeural"))
    alexa_tts_voice_en: str = field(default_factory=lambda: _env("ALEXA_TTS_VOICE_EN", "en-US-JennyNeural"))
    alexa_tts_timeout: float = field(default_factory=lambda: float(_env("ALEXA_TTS_TIMEOUT", "8")))
    # HTTPS base Alexa can fetch the MP3 from. Empty = PUBLIC_BASE_URL, then the deployed openbot.ink.
    alexa_audio_base: str = field(default_factory=lambda: _env("ALEXA_AUDIO_BASE_URL", ""))
    alexa_speech_audio: bool = field(default_factory=lambda: _env("ALEXA_SPEECH_AUDIO", "1") == "1")

    # search
    search_endpoint: str = field(default_factory=lambda: _env("SEARCH_ENDPOINT", "https://html.duckduckgo.com/html/"))

    # free-infra discovery / signup runner
    # The email a signup form is filled with. Empty = the tool asks the user once instead of guessing.
    signup_email: str = field(default_factory=lambda: _env("SIGNUP_EMAIL", ""))
    free_infra_timeout: float = field(default_factory=lambda: float(_env("FREE_INFRA_TIMEOUT", "12")))
    free_infra_cache_seconds: float = field(default_factory=lambda: float(_env("FREE_INFRA_CACHE_SECONDS", str(6 * 3600))))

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
