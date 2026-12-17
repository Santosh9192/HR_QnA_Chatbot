"""Application settings loaded from environment variables."""

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

AUTH_SECRET_MIN_LENGTH = 32
_WEAK_SECRET_MARKERS = (
    "change-me",
    "change_me",
    "changeme",
    "placeholder",
    "replace-me",
    "replace_me",
    "your-secret",
    "your_secret",
    "example",
    "insecure",
    "default-secret",
    "please-change",
)


def validate_auth_secret_key(value: object) -> str:
    """Return a usable secret, or raise ValueError when it is missing or weak."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            "AUTH_SECRET_KEY is not configured. "
            "Set a random secret with at least 32 characters."
        )
    if len(value) < AUTH_SECRET_MIN_LENGTH:
        raise ValueError(
            "AUTH_SECRET_KEY is too short. Use at least 32 characters."
        )
    lowered = value.lower()
    if any(marker in lowered for marker in _WEAK_SECRET_MARKERS):
        raise ValueError(
            "AUTH_SECRET_KEY is insecure. Use a random secret, not a placeholder."
        )
    if len(set(value)) < 8:
        raise ValueError(
            "AUTH_SECRET_KEY is insecure. Use a random secret with varied characters."
        )
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local Ollama model. No paid API and no keys are used.
    llm_model: str = "qwen2.5:1.5b"
    ollama_chat_url: str = "http://localhost:11434/api/chat"
    llm_connect_timeout: float = 5.0
    llm_request_timeout: float = 60.0
    llm_temperature: float = 0.0
    # Keep the local model warm between questions to avoid reload time.
    llm_keep_alive: str = "30m"

    documents_dir: Path = BASE_DIR / "documents"
    chroma_dir: Path = BASE_DIR / "chroma_db"
    chroma_collection: str = "hr_documents"
    registry_db_path: Path = BASE_DIR / "documents_registry.db"

    chunk_size: int = 800
    chunk_overlap: int = 100
    top_k: int = 4
    # Minimum cosine similarity (0..1) for a passage to count as relevant.
    # Tune this against real HR PDFs; cosine scores are not perfect.
    min_similarity: float = 0.40
    # Largest accepted PDF upload. The service checks the real byte size.
    max_upload_size_mb: int = 20
    # Largest accepted page count. Checked after text extraction.
    max_pdf_pages: int = 300

    # Optional OCR for scanned pages. Normal text pages always use PyMuPDF.
    # When OCR is off, or Tesseract is missing, uploads keep working and the
    # document reports that OCR was unavailable.
    ocr_enabled: bool = True
    tesseract_cmd: str = ""
    ocr_language: str = "eng"
    ocr_dpi: int = 200
    # Stop waiting for one page after this many seconds.
    ocr_page_timeout_seconds: float = 30.0
    # Upper bound for OCR work in one document. Other pages get a warning.
    ocr_max_pages: int = 50

    cors_origins: str = "http://localhost:5173"

    # Authentication. AUTH_SECRET_KEY has no default. Token functions fail
    # safely when it is missing or weak. Set it only in backend/.env.
    auth_secret_key: str | None = None
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    # Cookie placeholders for the later login/logout phases.
    auth_cookie_name: str = "hr_refresh_token"
    auth_cookie_secure: bool = True
    auth_cookie_samesite: str = "strict"
    auth_cookie_path: str = "/api/auth"
    auth_cookie_domain: str = ""
    # Explicit local-development switch. When true, the refresh cookie is not
    # marked Secure so it works over plain HTTP on localhost. Keep it false in
    # production.
    auth_dev_mode: bool = False

    @field_validator("auth_secret_key", mode="before")
    @classmethod
    def _check_auth_secret_key(cls, value: object) -> str | None:
        """Allow a missing key, but reject a weak value at load time."""
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return validate_auth_secret_key(value)  # type: ignore[arg-type]

    @field_validator("access_token_expire_minutes")
    @classmethod
    def _check_access_token_expiry(cls, value: int) -> int:
        if not 1 <= value <= 1440:
            raise ValueError("access_token_expire_minutes must be between 1 and 1440.")
        return value

    @field_validator("refresh_token_expire_days")
    @classmethod
    def _check_refresh_token_expiry(cls, value: int) -> int:
        if not 1 <= value <= 365:
            raise ValueError("refresh_token_expire_days must be between 1 and 365.")
        return value

    @field_validator("auth_cookie_samesite")
    @classmethod
    def _check_cookie_samesite(cls, value: str) -> str:
        setting = value.strip().lower()
        if setting not in {"lax", "strict", "none"}:
            raise ValueError("auth_cookie_samesite must be lax, strict or none.")
        return setting

    @field_validator("auth_cookie_name", "auth_cookie_path")
    @classmethod
    def _check_cookie_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("cookie name and path must not be empty.")
        return value.strip()

    @field_validator("auth_cookie_path")
    @classmethod
    def _check_cookie_path(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("auth_cookie_path must start with '/'.")
        return value

    @field_validator("cors_origins")
    @classmethod
    def _check_cors_origins(cls, value: str) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError(
                "cors_origins must not contain '*' when credentials are enabled."
            )
        return value

    @field_validator("ocr_dpi")
    @classmethod
    def _check_ocr_dpi(cls, value: int) -> int:
        """Keep the OCR render size in a safe range."""
        if not 72 <= value <= 600:
            raise ValueError("ocr_dpi must be between 72 and 600.")
        return value

    @field_validator("ocr_max_pages", "max_pdf_pages")
    @classmethod
    def _check_page_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("page limits must be positive integers.")
        return value

    @field_validator("ocr_page_timeout_seconds")
    @classmethod
    def _check_ocr_timeout(cls, value: float) -> float:
        if not 1 <= value <= 300:
            raise ValueError("ocr_page_timeout_seconds must be between 1 and 300.")
        return value

    @field_validator("ocr_language")
    @classmethod
    def _check_ocr_language(cls, value: str) -> str:
        """Tesseract language codes look like ``eng`` or ``eng+deu``."""
        language = value.strip()
        if not language or not all(
            part.replace("_", "").isalnum()
            for part in language.split("+")
        ):
            raise ValueError("ocr_language must be a Tesseract language code.")
        return language

    @field_validator("documents_dir", "chroma_dir", "registry_db_path")
    @classmethod
    def _resolve_data_path(cls, value: Path) -> Path:
        """Make relative data paths independent of the working directory.

        ``./documents`` in ``.env`` always means ``backend/documents``, even
        when Uvicorn is started from the project root.
        """
        path = Path(value)
        return path if path.is_absolute() else BASE_DIR / path

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def effective_cookie_secure(self) -> bool:
        """Return the Secure cookie flag after the development switch."""
        return self.auth_cookie_secure and not self.auth_dev_mode


settings = Settings()
