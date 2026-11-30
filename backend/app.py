"""FastAPI web application for the Cloud-Based Automated Data Processing & Storage System."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.config import BASE_DIR, Settings, get_settings
from backend.job_store import JobStore
from processor.data_processor import ProcessingOptions, process_file_bytes
from processor.resource_monitor import JobResourceTracker, get_system_metrics
from processor.s3_storage import S3StorageService


ALLOWED_EXTENSIONS = {".csv", ".txt", ".tsv", ".log"}


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = custom_settings or get_settings()
    storage = S3StorageService(settings=settings)
    job_store = JobStore(settings.jobs_db_path)

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Upload CSV/text files, clean/filter/sort in Python, store in Amazon S3, and monitor resources.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = settings
    app.state.storage = storage
    app.state.job_store = job_store

    if settings.frontend_dir.exists():
        app.mount("/static", StaticFiles(directory=str(settings.frontend_dir)), name="static")

    def _run_pipeline(job_id: str, filename: str, raw_bytes: bytes, options: ProcessingOptions) -> None:
        try:
            job_store.update_stage(
                job_id,
                status="uploading_raw",
                stage_label="Uploading raw file to S3",
                progress_pct=20,
                log_message=f"Uploading raw '{filename}' to S3 bucket '{storage.bucket_name}' ({storage.backend_mode}).",
            )
            raw_key = f"raw/{job_id}/{Path(filename).name}"
            raw_artifact = storage.upload_bytes(raw_key, raw_bytes, "text/plain; charset=utf-8")

            job_store.update_stage(
                job_id,
                status="processing",
                stage_label="Cleaning, filtering & sorting data",
                progress_pct=55,
                log_message="Running Python data cleaning, filtering, sorting, and analytical summary engine.",
            )
            with JobResourceTracker() as tracker:
                result = process_file_bytes(filename, raw_bytes, options)
            raw_count = int(result.summary_dict["record_counts"]["raw_records"])
            resource_usage = tracker.finalize_throughput(raw_count)

            job_store.update_stage(
                job_id,
                status="uploading_outputs",
                stage_label="Storing processed outputs & reports in S3",
                progress_pct=85,
                log_message="Uploading cleaned dataset and analytical summary reports to S3.",
            )
            cleaned_key = f"processed/{job_id}/{result.cleaned_filename}"
            summary_json_key = f"reports/{job_id}/summary.json"
            summary_txt_key = f"reports/{job_id}/summary.txt"

            cleaned_artifact = storage.upload_bytes(
                cleaned_key, result.cleaned_bytes, result.cleaned_content_type
            )
            summary_json_bytes = json.dumps(result.summary_dict, indent=2).encode("utf-8")
            summary_json_artifact = storage.upload_bytes(
                summary_json_key, summary_json_bytes, "application/json; charset=utf-8"
            )
            summary_txt_artifact = storage.upload_bytes(
                summary_txt_key, result.summary_text.encode("utf-8"), "text/plain; charset=utf-8"
            )

            artifacts = {
                "raw": raw_artifact,
                "cleaned": cleaned_artifact,
                "summary_json": summary_json_artifact,
                "summary_txt": summary_txt_artifact,
            }
            job_store.complete_job(job_id, artifacts, result.summary_dict, resource_usage)
        except Exception as exc:
            job_store.fail_job(job_id, str(exc))

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_path = settings.frontend_dir / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="Frontend index.html not found.")
        return FileResponse(str(index_path))

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "app_name": settings.app_name,
            "storage": storage.get_storage_info(),
            "system": get_system_metrics(BASE_DIR),
        }

    @app.get("/api/system/metrics")
    def system_metrics() -> dict[str, Any]:
        return {
            "system": get_system_metrics(BASE_DIR),
            "storage": storage.get_storage_info(),
        }

    @app.post("/api/jobs/upload")
    async def upload_and_process(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        mode: str = Form("auto"),
        drop_duplicates: bool = Form(True),
        trim_whitespace: bool = Form(True),
        standardize_columns: bool = Form(True),
        missing_strategy: str = Form("fill_smart"),
        fill_value: str = Form("Unknown"),
        auto_cast_types: bool = Form(True),
        filter_column: str = Form(""),
        filter_operator: str = Form("contains"),
        filter_value: str = Form(""),
        sort_column: str = Form(""),
        sort_order: str = Form("asc"),
    ) -> JSONResponse:
        filename = Path(file.filename or "upload.csv").name
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file extension '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
            )

        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        max_bytes = settings.max_upload_mb * 1024 * 1024
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds max upload size of {settings.max_upload_mb} MB.",
            )

        options = ProcessingOptions(
            mode=mode,
            drop_duplicates=drop_duplicates,
            trim_whitespace=trim_whitespace,
            standardize_columns=standardize_columns,
            missing_strategy=missing_strategy,
            fill_value=fill_value,
            auto_cast_types=auto_cast_types,
            filter_column=filter_column,
            filter_operator=filter_operator,
            filter_value=filter_value,
            sort_column=sort_column,
            sort_order=sort_order,
        )

        job_id = f"job-{uuid.uuid4().hex[:10]}"
        job = job_store.create_job(job_id, filename, len(raw_bytes), options.to_dict())
        if os.getenv("VERCEL"):
            _run_pipeline(job_id, filename, raw_bytes, options)
            job = job_store.get_job(job_id) or job
        else:
            background_tasks.add_task(_run_pipeline, job_id, filename, raw_bytes, options)
        return JSONResponse(status_code=202, content={"job": job})

    @app.post("/api/jobs/run-sample")
    def run_sample_dataset(
        background_tasks: BackgroundTasks,
        sample_name: str = Form("sales_dirty.csv"),
        mode: str = Form("auto"),
        drop_duplicates: bool = Form(True),
        trim_whitespace: bool = Form(True),
        standardize_columns: bool = Form(True),
        missing_strategy: str = Form("fill_smart"),
        fill_value: str = Form("Unknown"),
        auto_cast_types: bool = Form(True),
        filter_column: str = Form(""),
        filter_operator: str = Form("contains"),
        filter_value: str = Form(""),
        sort_column: str = Form(""),
        sort_order: str = Form("asc"),
    ) -> JSONResponse:
        safe_name = Path(sample_name).name
        sample_path = BASE_DIR / "sample_data" / safe_name
        if not sample_path.is_file():
            raise HTTPException(status_code=404, detail=f"Sample dataset '{safe_name}' not found.")

        raw_bytes = sample_path.read_bytes()
        options = ProcessingOptions(
            mode=mode,
            drop_duplicates=drop_duplicates,
            trim_whitespace=trim_whitespace,
            standardize_columns=standardize_columns,
            missing_strategy=missing_strategy,
            fill_value=fill_value,
            auto_cast_types=auto_cast_types,
            filter_column=filter_column,
            filter_operator=filter_operator,
            filter_value=filter_value,
            sort_column=sort_column,
            sort_order=sort_order,
        )
        job_id = f"job-{uuid.uuid4().hex[:10]}"
        job = job_store.create_job(job_id, safe_name, len(raw_bytes), options.to_dict())
        if os.getenv("VERCEL"):
            _run_pipeline(job_id, safe_name, raw_bytes, options)
            job = job_store.get_job(job_id) or job
        else:
            background_tasks.add_task(_run_pipeline, job_id, safe_name, raw_bytes, options)
        return JSONResponse(status_code=202, content={"job": job})

    @app.get("/api/jobs")
    def list_jobs(limit: int = Query(30, ge=1, le=100)) -> dict[str, Any]:
        return {"jobs": job_store.list_jobs(limit=limit)}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        job = job_store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"job": job}

    @app.get("/api/jobs/{job_id}/download/{artifact_type}")
    def download_job_artifact(job_id: str, artifact_type: str) -> Response:
        job = job_store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        artifacts = job.get("artifacts") or {}
        artifact = artifacts.get(artifact_type)
        if not artifact:
            raise HTTPException(status_code=404, detail=f"Artifact '{artifact_type}' not found for job.")

        key = artifact["key"]
        try:
            data, content_type = storage.download_bytes(key)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        download_name = Path(key).name
        return Response(
            content=data,
            media_type=content_type,
            headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
        )

    @app.get("/api/storage/objects")
    def list_storage_objects(prefix: str = Query("")) -> dict[str, Any]:
        return {
            "storage": storage.get_storage_info(),
            "objects": storage.list_objects(prefix=prefix),
        }

    @app.get("/api/storage/download")
    def download_storage_object(key: str = Query(...)) -> Response:
        try:
            data, content_type = storage.download_bytes(key)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        download_name = Path(key).name
        return Response(
            content=data,
            media_type=content_type,
            headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
        )

    @app.delete("/api/storage/objects")
    def delete_storage_object(key: str = Query(...)) -> dict[str, Any]:
        try:
            deleted = storage.delete_object(key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Object not found.")
        return {"deleted": True, "key": key}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("backend.app:app", host=cfg.host, port=cfg.port, reload=False)
