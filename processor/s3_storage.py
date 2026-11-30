"""Amazon S3 storage client with automatic local S3-compatible bucket fallback."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import Settings, get_settings

try:
    import boto3  # type: ignore
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError  # type: ignore

    HAS_BOTO3 = True
except ImportError:
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception
    NoCredentialsError = Exception
    HAS_BOTO3 = False


class S3StorageService:
    """Unified object storage for raw uploads, cleaned outputs, and analytical reports."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.bucket_name = self.settings.s3_bucket_name or "cloud-data-processor-bucket"
        self.local_root = self.settings.local_s3_dir
        self.backend_mode = "local"
        self.fallback_reason: str | None = None
        self._s3_client: Any = None

        self._initialize_backend()

    def _initialize_backend(self) -> None:
        mode = self.settings.storage_mode
        if mode == "local":
            self.backend_mode = "local"
            return

        if not HAS_BOTO3 or boto3 is None:
            if mode == "s3":
                raise RuntimeError("STORAGE_MODE=s3 requires boto3 to be installed.")
            self.backend_mode = "local"
            self.fallback_reason = "boto3 not installed; using local S3 bucket simulator."
            return

        has_explicit_creds = bool(
            self.settings.aws_access_key_id and self.settings.aws_secret_access_key
        )
        has_custom_endpoint = bool(self.settings.s3_endpoint_url)

        if mode == "auto" and not has_explicit_creds and not has_custom_endpoint:
            self.backend_mode = "local"
            self.fallback_reason = (
                "AWS S3 credentials not configured in .env; running with local S3 bucket simulator."
            )
            return

        client_kwargs: dict[str, Any] = {"region_name": self.settings.aws_region}
        if has_explicit_creds:
            client_kwargs["aws_access_key_id"] = self.settings.aws_access_key_id
            client_kwargs["aws_secret_access_key"] = self.settings.aws_secret_access_key
            if self.settings.aws_session_token:
                client_kwargs["aws_session_token"] = self.settings.aws_session_token
        if has_custom_endpoint:
            client_kwargs["endpoint_url"] = self.settings.s3_endpoint_url

        try:
            client = boto3.client("s3", **client_kwargs)
            client.head_bucket(Bucket=self.bucket_name)
            self._s3_client = client
            self.backend_mode = "s3"
            self.fallback_reason = None
        except (ClientError, BotoCoreError, NoCredentialsError, Exception) as exc:
            if mode == "s3":
                raise RuntimeError(
                    f"Failed to connect to S3 bucket '{self.bucket_name}': {exc}"
                ) from exc
            self.backend_mode = "local"
            self.fallback_reason = (
                f"AWS S3 unavailable ({exc}); using local S3 bucket simulator."
            )

    @staticmethod
    def _normalize_key(key: str) -> str:
        clean = key.replace("\\", "/").lstrip("/")
        parts = [p for p in clean.split("/") if p and p not in (".", "..")]
        if not parts:
            raise ValueError("Invalid S3 object key.")
        return "/".join(parts)

    def _local_paths(self, key: str) -> tuple[Path, Path]:
        normalized = self._normalize_key(key)
        obj_path = (self.local_root / normalized).resolve()
        root_resolved = self.local_root.resolve()
        if not str(obj_path).startswith(str(root_resolved)):
            raise ValueError("Path escapes local S3 root directory.")
        meta_path = obj_path.with_name(obj_path.name + ".meta.json")
        return obj_path, meta_path

    def s3_uri(self, key: str) -> str:
        normalized = self._normalize_key(key)
        return f"s3://{self.bucket_name}/{normalized}"

    def upload_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        normalized = self._normalize_key(key)
        etag = hashlib.md5(data).hexdigest()
        now_iso = datetime.now(timezone.utc).isoformat()

        if self.backend_mode == "s3" and self._s3_client is not None:
            resp = self._s3_client.put_object(
                Bucket=self.bucket_name,
                Key=normalized,
                Body=data,
                ContentType=content_type,
            )
            etag = str(resp.get("ETag", etag)).strip('"')
        else:
            obj_path, meta_path = self._local_paths(normalized)
            obj_path.parent.mkdir(parents=True, exist_ok=True)
            obj_path.write_bytes(data)
            meta = {
                "key": normalized,
                "size_bytes": len(data),
                "content_type": content_type,
                "etag": etag,
                "last_modified": now_iso,
            }
            meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        return {
            "key": normalized,
            "bucket": self.bucket_name,
            "s3_uri": self.s3_uri(normalized),
            "size_bytes": len(data),
            "content_type": content_type,
            "etag": etag,
            "last_modified": now_iso,
            "storage_backend": self.backend_mode,
        }

    def upload_file(
        self,
        local_path: str | Path,
        key: str,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        data = Path(local_path).read_bytes()
        return self.upload_bytes(key=key, data=data, content_type=content_type)

    def download_bytes(self, key: str) -> tuple[bytes, str]:
        normalized = self._normalize_key(key)
        if self.backend_mode == "s3" and self._s3_client is not None:
            resp = self._s3_client.get_object(Bucket=self.bucket_name, Key=normalized)
            data = resp["Body"].read()
            content_type = resp.get("ContentType", "application/octet-stream")
            return data, content_type

        obj_path, meta_path = self._local_paths(normalized)
        if not obj_path.exists():
            raise FileNotFoundError(f"Object not found in local S3 bucket: {normalized}")
        content_type = "application/octet-stream"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                content_type = meta.get("content_type", content_type)
            except (OSError, json.JSONDecodeError):
                pass
        return obj_path.read_bytes(), content_type

    def get_presigned_url(self, key: str, expires_in: int = 3600) -> str | None:
        normalized = self._normalize_key(key)
        if self.backend_mode == "s3" and self._s3_client is not None:
            try:
                return self._s3_client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self.bucket_name, "Key": normalized},
                    ExpiresIn=expires_in,
                )
            except Exception:
                return None
        return None

    def list_objects(self, prefix: str = "") -> list[dict[str, Any]]:
        clean_prefix = prefix.replace("\\", "/").lstrip("/")
        results: list[dict[str, Any]] = []

        if self.backend_mode == "s3" and self._s3_client is not None:
            paginator = self._s3_client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket_name, Prefix=clean_prefix):
                for item in page.get("Contents", []):
                    key = item["Key"]
                    results.append(
                        {
                            "key": key,
                            "bucket": self.bucket_name,
                            "s3_uri": f"s3://{self.bucket_name}/{key}",
                            "size_bytes": int(item.get("Size", 0)),
                            "etag": str(item.get("ETag", "")).strip('"'),
                            "last_modified": item["LastModified"].isoformat(),
                            "storage_backend": "s3",
                        }
                    )
            return sorted(results, key=lambda x: x["last_modified"], reverse=True)

        if not self.local_root.exists():
            return []

        for file_path in self.local_root.rglob("*"):
            if not file_path.is_file() or file_path.name.endswith(".meta.json"):
                continue
            rel_key = file_path.relative_to(self.local_root).as_posix()
            if clean_prefix and not rel_key.startswith(clean_prefix):
                continue
            meta_path = file_path.with_name(file_path.name + ".meta.json")
            stat = file_path.stat()
            etag = ""
            content_type = "application/octet-stream"
            last_modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    etag = meta.get("etag", etag)
                    content_type = meta.get("content_type", content_type)
                    last_modified = meta.get("last_modified", last_modified)
                except (OSError, json.JSONDecodeError):
                    pass
            results.append(
                {
                    "key": rel_key,
                    "bucket": self.bucket_name,
                    "s3_uri": f"s3://{self.bucket_name}/{rel_key}",
                    "size_bytes": stat.st_size,
                    "content_type": content_type,
                    "etag": etag,
                    "last_modified": last_modified,
                    "storage_backend": "local",
                }
            )
        return sorted(results, key=lambda x: x["last_modified"], reverse=True)

    def delete_object(self, key: str) -> bool:
        normalized = self._normalize_key(key)
        if self.backend_mode == "s3" and self._s3_client is not None:
            self._s3_client.delete_object(Bucket=self.bucket_name, Key=normalized)
            return True

        obj_path, meta_path = self._local_paths(normalized)
        deleted = False
        if obj_path.exists():
            obj_path.unlink()
            deleted = True
        if meta_path.exists():
            meta_path.unlink()
        return deleted

    def get_storage_info(self) -> dict[str, Any]:
        objects = self.list_objects()
        total_bytes = sum(obj["size_bytes"] for obj in objects)
        return {
            "backend_mode": self.backend_mode,
            "configured_mode": self.settings.storage_mode,
            "bucket_name": self.bucket_name,
            "region": self.settings.aws_region,
            "endpoint_url": self.settings.s3_endpoint_url or None,
            "local_bucket_path": str(self.local_root) if self.backend_mode == "local" else None,
            "fallback_reason": self.fallback_reason,
            "object_count": len(objects),
            "total_bytes": total_bytes,
        }
