"""End-to-end API tests for upload, processing status, summaries, downloads, and S3 storage."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings


def test_api_upload_status_summary_and_storage(tmp_path: Path) -> None:
    test_settings = Settings(
        storage_mode="local",
        s3_bucket_name="test-topic27-bucket",
        local_s3_dir=tmp_path / "s3_bucket",
        jobs_db_path=tmp_path / "jobs.json",
    )
    app = create_app(custom_settings=test_settings)
    client = TestClient(app)

    # 1. Health & system telemetry
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert health_data["status"] == "ok"
    assert health_data["storage"]["backend_mode"] == "local"

    # 2. Upload messy CSV
    csv_payload = (
        "ID, Name , City , Amount \n"
        "1, Alice , Austin , 100\n"
        "1, Alice , Austin , 100\n"
        "2, Bob , , 250\n"
        "3, Cara , Denver , 50\n"
    ).encode("utf-8")

    upload_resp = client.post(
        "/api/jobs/upload",
        files={"file": ("orders.csv", csv_payload, "text/csv")},
        data={
            "mode": "auto",
            "drop_duplicates": "true",
            "trim_whitespace": "true",
            "standardize_columns": "true",
            "missing_strategy": "fill_smart",
            "auto_cast_types": "true",
            "sort_column": "amount",
            "sort_order": "desc",
        },
    )
    assert upload_resp.status_code == 202
    job_id = upload_resp.json()["job"]["job_id"]

    # 3. Poll job status (TestClient runs BackgroundTasks synchronously before returning)
    job_resp = client.get(f"/api/jobs/{job_id}")
    assert job_resp.status_code == 200
    job = job_resp.json()["job"]
    assert job["status"] == "completed"
    assert job["record_counts"]["raw_records"] == 4
    assert job["record_counts"]["duplicates_removed"] == 1
    assert job["record_counts"]["final_records"] == 3

    # 4. Download cleaned CSV and summary JSON from S3 endpoint
    dl_cleaned = client.get(f"/api/jobs/{job_id}/download/cleaned")
    assert dl_cleaned.status_code == 200
    assert "Bob" in dl_cleaned.text
    assert "Unknown" in dl_cleaned.text

    dl_summary = client.get(f"/api/jobs/{job_id}/download/summary_json")
    assert dl_summary.status_code == 200
    assert dl_summary.json()["record_counts"]["final_records"] == 3

    # 5. S3 bucket listing & object deletion
    list_resp = client.get("/api/storage/objects")
    assert list_resp.status_code == 200
    keys = [o["key"] for o in list_resp.json()["objects"]]
    assert any(k.startswith(f"raw/{job_id}/") for k in keys)
    assert any(k.startswith(f"processed/{job_id}/") for k in keys)
    assert any(k.startswith(f"reports/{job_id}/") for k in keys)

    raw_key = next(k for k in keys if k.startswith(f"raw/{job_id}/"))
    del_resp = client.delete(f"/api/storage/objects?key={raw_key}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True


def test_api_run_sample_txt(tmp_path: Path) -> None:
    test_settings = Settings(
        storage_mode="local",
        s3_bucket_name="test-topic27-bucket",
        local_s3_dir=tmp_path / "s3_bucket",
        jobs_db_path=tmp_path / "jobs.json",
    )
    app = create_app(custom_settings=test_settings)
    client = TestClient(app)

    resp = client.post("/api/jobs/run-sample", data={"sample_name": "server_logs.txt"})
    assert resp.status_code == 202
    job_id = resp.json()["job"]["job_id"]

    job = client.get(f"/api/jobs/{job_id}").json()["job"]
    assert job["status"] == "completed"
    assert job["summary"]["job_metadata"]["detected_format"] == "plain_text"
    assert job["summary"]["text_summary"]["total_words"] > 0
