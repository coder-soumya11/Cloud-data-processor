"""Thread-safe job state store with JSON persistence for processing pipelines."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class JobStore:
    """Stores job status, step logs, record counts, S3 keys, and analytical summaries."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.db_path.exists():
            return
        try:
            data = json.loads(self.db_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._jobs = data
        except (OSError, json.JSONDecodeError):
            self._jobs = {}

    def _save(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.db_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(self._jobs, indent=2), encoding="utf-8")
        tmp_path.replace(self.db_path)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_job(
        self,
        job_id: str,
        filename: str,
        file_size_bytes: int,
        options: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            now = self._now_iso()
            job = {
                "job_id": job_id,
                "filename": filename,
                "file_size_bytes": file_size_bytes,
                "status": "queued",
                "current_stage": "Queued for processing",
                "progress_pct": 5,
                "created_at": now,
                "updated_at": now,
                "completed_at": None,
                "options": options,
                "stage_logs": [
                    {
                        "timestamp": now,
                        "stage": "queued",
                        "message": f"Accepted file '{filename}' ({file_size_bytes} bytes).",
                    }
                ],
                "artifacts": {},
                "record_counts": None,
                "resource_usage": None,
                "summary": None,
                "error": None,
            }
            self._jobs[job_id] = job
            self._save()
            return dict(job)

    def update_stage(
        self,
        job_id: str,
        status: str,
        stage_label: str,
        progress_pct: int,
        log_message: str | None = None,
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            now = self._now_iso()
            job["status"] = status
            job["current_stage"] = stage_label
            job["progress_pct"] = progress_pct
            job["updated_at"] = now
            if log_message:
                job["stage_logs"].append(
                    {"timestamp": now, "stage": status, "message": log_message}
                )
            self._save()

    def complete_job(
        self,
        job_id: str,
        artifacts: dict[str, Any],
        summary: dict[str, Any],
        resource_usage: dict[str, Any],
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            now = self._now_iso()
            job["status"] = "completed"
            job["current_stage"] = "Completed & stored in S3"
            job["progress_pct"] = 100
            job["updated_at"] = now
            job["completed_at"] = now
            job["artifacts"] = artifacts
            job["record_counts"] = summary.get("record_counts")
            job["resource_usage"] = resource_usage
            job["summary"] = summary
            job["stage_logs"].append(
                {
                    "timestamp": now,
                    "stage": "completed",
                    "message": (
                        f"Completed pipeline in {resource_usage.get('duration_ms', 0)} ms. "
                        f"Final output records: {summary.get('record_counts', {}).get('final_records', 0)}."
                    ),
                }
            )
            self._save()

    def fail_job(self, job_id: str, error_message: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            now = self._now_iso()
            job["status"] = "failed"
            job["current_stage"] = "Processing failed"
            job["progress_pct"] = 100
            job["updated_at"] = now
            job["error"] = error_message
            job["stage_logs"].append(
                {"timestamp": now, "stage": "failed", "message": error_message}
            )
            self._save()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            ordered = sorted(
                self._jobs.values(),
                key=lambda item: item.get("created_at", ""),
                reverse=True,
            )
            compact: list[dict[str, Any]] = []
            for item in ordered[:limit]:
                compact.append(
                    {
                        "job_id": item["job_id"],
                        "filename": item["filename"],
                        "file_size_bytes": item["file_size_bytes"],
                        "status": item["status"],
                        "current_stage": item["current_stage"],
                        "progress_pct": item["progress_pct"],
                        "created_at": item["created_at"],
                        "completed_at": item["completed_at"],
                        "record_counts": item.get("record_counts"),
                        "resource_usage": item.get("resource_usage"),
                        "error": item.get("error"),
                    }
                )
            return compact
