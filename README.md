# Project Topic 27: Cloud-Based Automated Data Processing and Storage System

A full-stack Python & web application that lets users upload CSV or text files, automatically performs **data cleaning, filtering, sorting, and analytical summary generation**, stores raw inputs and processed outputs in **Amazon S3**, and tracks **live processing status, record counts, and system resource utilization**—designed for deployment on **Ubuntu (VirtualBox)**.

---

## Architecture

```text
Browser Dashboard (frontend/)
        │  Upload CSV / TXT + Cleaning, Filter & Sort Options
        ▼
FastAPI Web Server (backend/app.py)
        ├──► JobStore (backend/job_store.py) ──► Live Status, Stage Logs, Record Counts
        ├──► Python Engine (processor/data_processor.py)
        │       ├── Tabular Pipeline (Pandas): dedup, whitespace trim, header snake_case,
        │       │   numeric auto-cast, missing-value imputation/drop, filtering, sorting, profiling
        │       └── Plain-Text / Log Pipeline: line trim, blank/dup removal, filtering,
        │           sorting, word & log-level frequency analytics
        ├──► Resource Monitor (processor/resource_monitor.py) ──► CPU, RAM, Disk, Throughput
        └──► S3 Storage Service (processor/s3_storage.py)
                ├── Amazon S3 via boto3 (raw/, processed/, reports/)
                └── Automatic Local S3 Simulator fallback when AWS keys are absent
```

---

## Project Structure

- `backend/` — FastAPI server, configuration, and persistent job tracker
- `processor/` — Core Python data processor, Amazon S3 client, resource monitor, and Ubuntu CLI
- `frontend/` — Interactive web dashboard (upload, pipeline config, status, KPIs, column stats, data preview, S3 Bucket Explorer)
- `sample_data/` — Sample messy CSV (`sales_dirty.csv`) and server log (`server_logs.txt`)
- `ubuntu/` — Ubuntu VirtualBox provisioning (`setup_ubuntu.sh`), server runner (`run_server.sh`), and `systemd` unit
- `docs/UBUNTU_VIRTUALBOX_GUIDE.md` — Step-by-step VirtualBox VM + Ubuntu + AWS S3 deployment guide
- `tests/` — Automated unit and end-to-end API tests

---

## Quick Start (Windows or Ubuntu)

1. **Create & activate a virtual environment**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Ubuntu / Linux:
   # source .venv/bin/activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment (optional for local testing)**
   - Copy `.env.example` to `.env`.
   - Leave AWS keys blank to test immediately with the **Local S3 Bucket Simulator** (`STORAGE_MODE=auto`), or add your AWS credentials and `S3_BUCKET_NAME` to store directly in **Amazon S3**.

4. **Start the web server**
   ```bash
   uvicorn backend.app:app --host 0.0.0.0 --port 8000
   ```
   Open **http://localhost:8000** in your browser.

5. **Run automated tests**
   ```bash
   pytest -v
   ```
