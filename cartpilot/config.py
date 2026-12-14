"""Runtime configuration, read from environment variables (and an optional .env file).

Secrets are never hard-coded. On Azure App Service, secrets come from App Settings
that reference Azure Key Vault (``@Microsoft.KeyVault(SecretUri=...)``) or are not
needed at all when the managed identity is used for Azure OpenAI.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


DOTENV_INFO: dict = {"path": "", "found": False, "duplicates": [], "env_overrides": []}


def _parse_dotenv(text: str) -> tuple[dict[str, str], list[str]]:
    """Parse KEY=VALUE lines. The LAST occurrence of a key wins (like python-dotenv), unquoted
    values may carry a trailing ``# comment``, and a UTF-8 BOM (Windows Notepad) is ignored."""
    values: dict[str, str] = {}
    duplicates: list[str] = []
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if line.startswith("export "):
            line = line[7:].strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if value[:1] in ("'", '"') and value.find(value[0], 1) > 0:
            value = value[1:value.find(value[0], 1)]
        else:
            for marker in (" #", "\t#"):
                if marker in value:
                    value = value.split(marker, 1)[0].rstrip()
        if key in values and key not in duplicates:
            duplicates.append(key)
        values[key] = value
    return values, duplicates


def _load_dotenv(path: Path) -> None:
    """Load a .env file into os.environ. Variables already set in the process environment win."""
    DOTENV_INFO.update(path=str(path), found=path.exists(), duplicates=[], env_overrides=[])
    if not path.exists():
        return
    values, duplicates = _parse_dotenv(path.read_text(encoding="utf-8-sig"))
    DOTENV_INFO["duplicates"] = duplicates
    for key, value in values.items():
        if key in os.environ and os.environ[key] != value:
            DOTENV_INFO["env_overrides"].append(key)
        os.environ.setdefault(key, value)


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None or val == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    # --- LLM ---------------------------------------------------------------
    llm_provider: str = "offline"          # azure | openai | openrouter | offline
    azure_endpoint: str = ""
    azure_api_key: str = ""
    azure_deployment: str = "gpt-5.4-mini"
    azure_api_version: str = "v1"          # "v1" (GA path) or a dated api-version
    azure_use_entra: bool = False          # use managed identity / az login instead of key
    openai_base_url: str = ""
    openai_api_key: str = ""
    model: str = "gpt-5.4-mini"
    reasoning_effort: str = ""             # "", none, low, medium, high
    llm_timeout_s: float = 45.0
    max_completion_tokens: int = 1800
    price_in_per_m: float = 0.75           # USD per 1M input tokens (gpt-5.4-mini Global Standard)
    price_out_per_m: float = 4.50          # USD per 1M output tokens
    session_token_budget: int = 120_000    # hard cap per chat session
    max_agent_steps: int = 6
    # --- Safety services ---------------------------------------------------
    content_safety_endpoint: str = ""      # Azure AI Services endpoint for Prompt Shields (optional)
    content_safety_key: str = ""
    # --- Platform ----------------------------------------------------------
    db_path: str = str(ROOT / "data" / "cartpilot.db")
    seed: int = 42
    catalog: str = "benchmark"             # "live" (real products, the demo) | "benchmark" (eval ground truth)
    amazon_catalog_path: str = str(ROOT / "data" / "real_catalog.json")
    currency: str = "INR"
    signing_seed: str = ""                 # derives Ed25519 keys; set from Key Vault in Azure
    session_secret: str = ""               # HMAC key for session tokens
    host: str = "127.0.0.1"
    port: int = 8000
    worker_interval_s: int = 60
    allowed_origins: list[str] = field(default_factory=list)
    policy_path: str = str(ROOT / "config" / "policy.yaml")
    log_json: bool = True
    demo_mode: bool = True                 # shows simulated OTP "SMS" in the UI
    llm_note: str = ""                     # why the LLM is off (shown in the startup log)

    def local_signing_seed(self) -> str:
        """Use the configured vault secret or a private per-store demo seed."""
        if self.signing_seed or self.db_path == ":memory:":
            return self.signing_seed
        path = Path(str(self.db_path) + ".seed")
        try:
            fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        except FileExistsError:
            value = path.read_text(encoding="ascii").strip()
            if len(value) != 64:
                raise ValueError("Invalid local signing seed. Restore the original .seed file.")
            return value
        value = secrets.token_hex(32)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(value)
        return value

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider in {"azure", "openai", "openrouter"}

    @property
    def model_label(self) -> str:
        if self.llm_provider == "azure":
            return f"Azure OpenAI · {self.azure_deployment}"
        if self.llm_enabled:
            return f"{self.llm_provider} · {self.model}"
        return "Offline deterministic mode"


def load_settings(env_file: str | None = None) -> Settings:
    _load_dotenv(Path(env_file) if env_file else ROOT / ".env")
    s = Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "offline").strip().lower(),
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "").strip(),
        azure_api_key=os.getenv("AZURE_OPENAI_API_KEY", "").strip(),
        azure_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-5.4-mini").strip(),
        azure_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "v1").strip(),
        azure_use_entra=_bool("AZURE_OPENAI_USE_ENTRA", False),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        model=os.getenv("LLM_MODEL", "gpt-5.4-mini").strip(),
        reasoning_effort=os.getenv("LLM_REASONING_EFFORT", "").strip(),
        llm_timeout_s=_float("LLM_TIMEOUT_S", 45.0),
        max_completion_tokens=_int("LLM_MAX_COMPLETION_TOKENS", 1800),
        price_in_per_m=_float("LLM_PRICE_IN_PER_M", 0.75),
        price_out_per_m=_float("LLM_PRICE_OUT_PER_M", 4.50),
        session_token_budget=_int("SESSION_TOKEN_BUDGET", 120_000),
        max_agent_steps=_int("MAX_AGENT_STEPS", 6),
        content_safety_endpoint=os.getenv("CONTENT_SAFETY_ENDPOINT", "").strip(),
        content_safety_key=os.getenv("CONTENT_SAFETY_KEY", "").strip(),
        db_path=os.getenv("DB_PATH", str(ROOT / "data" / "cartpilot.db")),
        seed=_int("DATA_SEED", 42),
        # amazon = only real Amazon.in listings (needs `python -m cartpilot.data.import_catalog` once);
        # chosen automatically when that import exists, otherwise the generated showcase store.
        catalog=(os.getenv("CATALOG", "").strip().lower()
                 or ("amazon" if Path(os.getenv("REAL_CATALOG_PATH") or os.getenv("AMAZON_CATALOG_PATH")
                                      or str(ROOT / "data" / "real_catalog.json")).exists() else "showcase")),
        amazon_catalog_path=os.getenv("REAL_CATALOG_PATH") or os.getenv("AMAZON_CATALOG_PATH") or str(ROOT / "data" / "real_catalog.json"),
        currency=os.getenv("CURRENCY", "INR"),
        signing_seed=os.getenv("MANDATE_SIGNING_SEED", ""),
        session_secret=os.getenv("SESSION_SECRET", ""),
        host=os.getenv("HOST", "0.0.0.0" if os.getenv("WEBSITE_SITE_NAME") else "127.0.0.1"),
        port=_int("PORT", _int("WEBSITES_PORT", 8000)),
        worker_interval_s=_int("WORKER_INTERVAL_S", 60),
        allowed_origins=[o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()],
        policy_path=os.getenv("POLICY_PATH", str(ROOT / "config" / "policy.yaml")),
        log_json=_bool("LOG_JSON", True),
        demo_mode=_bool("DEMO_MODE", True),
    )
    if s.session_secret == "change-me-too":
        s.session_secret = ""
    if s.signing_seed == "change-me-to-a-long-random-string":
        s.signing_seed = ""
    if s.llm_provider == "openrouter" and not s.openai_base_url:
        s.openai_base_url = "https://openrouter.ai/api/v1"
    if s.llm_provider == "openai" and not s.openai_base_url:
        s.openai_base_url = "https://api.openai.com/v1"
    # Fall back to offline mode when an LLM provider is chosen but not configured, and say why.
    if s.llm_provider not in {"azure", "openai", "openrouter", "offline"}:
        s.llm_note = f"LLM_PROVIDER={s.llm_provider!r} is not one of azure | openai | openrouter | offline"
        s.llm_provider = "offline"
    if s.llm_provider == "azure":
        if not s.azure_endpoint or "<" in s.azure_endpoint:
            s.llm_note = "LLM_PROVIDER=azure but AZURE_OPENAI_ENDPOINT is empty or still the <placeholder>"
        elif not s.azure_use_entra and not s.azure_api_key:
            s.llm_note = "LLM_PROVIDER=azure but AZURE_OPENAI_API_KEY is empty (or set AZURE_OPENAI_USE_ENTRA=true)"
        if s.llm_note:
            s.llm_provider = "offline"
    if s.llm_provider in {"openai", "openrouter"} and not s.openai_api_key:
        s.llm_note = f"LLM_PROVIDER={s.llm_provider} but OPENAI_API_KEY is empty"
        s.llm_provider = "offline"
    if s.llm_provider == "offline" and not s.llm_note:
        s.llm_note = "LLM_PROVIDER=offline (set LLM_PROVIDER=azure in .env to use Azure OpenAI)"
    return s
