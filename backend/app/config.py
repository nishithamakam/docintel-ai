from pydantic_settings import BaseSettings
from pathlib import Path

# Anchor all storage paths to the backend/ directory so they resolve the same
# way no matter which working directory uvicorn is launched from.
BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    # API credentials
    openai_api_key: str
    openai_base_url: str = "https://api.openai.com/v1"

    # Model names
    embedding_model: str = "text-embedding-3-small"
    chat_model: str = "gpt-5.2"

    # Storage paths (relative values are resolved against BACKEND_ROOT below)
    data_dir: str = "./data"

    # RAG settings
    chunk_size: int = 800
    chunk_overlap: int = 100
    top_k: int = 5
    min_score: float = 0.25

    # Broad "summarize this" questions need wide coverage, not precise matches
    summary_top_k: int = 20
    summary_min_score: float = 0.10

    # Upload limits
    max_upload_mb: int = 50

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    # ── Derived paths ────────────────────────────────────────────
    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else (BACKEND_ROOT / p).resolve()

    @property
    def upload_dir(self) -> Path:
        return self.data_path / "uploads"

    @property
    def index_dir(self) -> Path:
        return self.data_path / "faiss_index"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


# Create a single settings instance to use across the app
settings = Settings()

# Set up data directories
DATA_DIR = settings.data_path
DATA_DIR.mkdir(parents=True, exist_ok=True)
settings.upload_dir.mkdir(parents=True, exist_ok=True)
settings.index_dir.mkdir(parents=True, exist_ok=True)
