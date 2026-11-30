"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


BASE_DIR = Path(__file__).resolve().parent.parent


def _default_runtime_dir() -> Path:
    """Use writable temp directory on serverless platforms (e.g. Vercel) where BASE_DIR is read-only."""
    if os.getenv("VERCEL") or not os.access(BASE_DIR, os.W_OK):
        return Path(tempfile.gettempdir()) / "cloud-data-processor"
    return BASE_DIR


RUNTIME_DIR = _default_runtime_dir()


@dataclass(frozen=True)
class Settings:
    """Central configuration for web server, processor, and S3 storage."""

    app_name: str = "Cloud-Based Automated Data Processing & Storage System"
    host: str = os.getenv("APP_HOST", "0.0.0.0")
    port: int = int(os.getenv("APP_PORT", "8000"))
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "50"))

    # Storage mode: "auto", "s3", or "local"
    storage_mode: str = os.getenv("STORAGE_MODE", "auto").strip().lower()
    aws_access_key_id: str = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
    aws_secret_access_key: str = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
    aws_session_token: str = os.getenv("AWS_SESSION_TOKEN", "").strip()
    aws_region: str = os.getenv("AWS_REGION", "us-east-1").strip()
    s3_bucket_name: str = os.getenv("S3_BUCKET_NAME", "cloud-data-processor-bucket").strip()
    s3_endpoint_url: str = os.getenv("S3_ENDPOINT_URL", "").strip()

    local_s3_dir: Path = Path(os.getenv("LOCAL_S3_DIR", str(RUNTIME_DIR / "s3_local_bucket")))
    jobs_db_path: Path = Path(os.getenv("JOBS_DB_PATH", str(RUNTIME_DIR / "data" / "jobs.json")))
    frontend_dir: Path = BASE_DIR / "frontend"


def get_settings() -> Settings:
    """Return a fresh Settings snapshot from current environment variables."""
    runtime_dir = _default_runtime_dir()
    return Settings(
        host=os.getenv("APP_HOST", "0.0.0.0"),
        port=int(os.getenv("APP_PORT", "8000")),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "50")),
        storage_mode=os.getenv("STORAGE_MODE", "auto").strip().lower(),
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "").strip(),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "").strip(),
        aws_session_token=os.getenv("AWS_SESSION_TOKEN", "").strip(),
        aws_region=os.getenv("AWS_REGION", "us-east-1").strip(),
        s3_bucket_name=os.getenv("S3_BUCKET_NAME", "cloud-data-processor-bucket").strip(),
        s3_endpoint_url=os.getenv("S3_ENDPOINT_URL", "").strip(),
        local_s3_dir=Path(os.getenv("LOCAL_S3_DIR", str(runtime_dir / "s3_local_bucket"))),
        jobs_db_path=Path(os.getenv("JOBS_DB_PATH", str(runtime_dir / "data" / "jobs.json"))),
    )
