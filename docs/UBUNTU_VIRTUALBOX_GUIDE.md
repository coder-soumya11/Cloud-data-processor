# Ubuntu on VirtualBox & Amazon S3 Deployment Guide

This guide walks through deploying **Project Topic 27: Cloud-Based Automated Data Processing and Storage System** inside an **Ubuntu Server / Desktop VM on Oracle VirtualBox**, configuring **Amazon S3**, and monitoring **VM resource utilization**.

---

## 1. VirtualBox VM Setup (Ubuntu)

1. Download **Ubuntu 24.04 LTS** (or 22.04 LTS) ISO.
2. In **Oracle VirtualBox**, click **New**:
   - **Name**: `ubuntu-cloud-processor`
   - **Type**: Linux / **Version**: Ubuntu (64-bit)
   - **Memory (RAM)**: `4096 MB` (4 GB recommended; minimum 2048 MB)
   - **Processors**: `2 vCPUs`
   - **Virtual Hard Disk**: `25 GB` (VDI, Dynamically allocated)
3. **Configure Networking (Port Forwarding for Web Access)**:
   - Open VM **Settings -> Network -> Adapter 1**:
     - Attached to: **NAT**
     - Click **Advanced -> Port Forwarding** and add rule:
       - **Name**: `WebApp`
       - **Protocol**: `TCP`
       - **Host IP**: `127.0.0.1` | **Host Port**: `8000`
       - **Guest Port**: `8000`
   - *(Optional SSH rule)*: Host Port `2222` -> Guest Port `22`.

---

## 2. Copy Project & Run Automated Ubuntu Setup

Inside the Ubuntu VM terminal:

```bash
# Option A: Copy via VirtualBox Shared Folder or scp from Windows host
# Example if cloned or copied to ~/cloud-data-processor:
cd ~/cloud-data-processor

# Make scripts executable and run setup
chmod +x ubuntu/setup_ubuntu.sh ubuntu/run_server.sh
./ubuntu/setup_ubuntu.sh
```

`setup_ubuntu.sh` installs Python 3, `venv`, all dependencies (`fastapi`, `uvicorn`, `pandas`, `boto3`, `psutil`), creates `.env`, and runs the pytest suite.

---

## 3. Configure Amazon S3 Storage

1. In the **AWS Console**:
   - Create an **S3 Bucket** (e.g., `my-topic27-data-bucket`) in your preferred region (e.g., `us-east-1`).
   - Create an **IAM User** with programmatic access and attach a scoped S3 policy (`s3:PutObject`, `s3:GetObject`, `s3:ListBucket`, `s3:DeleteObject` on your bucket).
2. Edit `.env` inside `~/cloud-data-processor/.env`:

```env
STORAGE_MODE=s3
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=us-east-1
S3_BUCKET_NAME=my-topic27-data-bucket
```

> **Note:** If `STORAGE_MODE=auto` and AWS credentials are left blank, the application automatically runs with a local S3-compatible bucket simulator (`s3_local_bucket/`) using the same `raw/`, `processed/`, and `reports/` prefix layout.

---

## 4. Run the Web Application & CLI on Ubuntu

### Interactive Launch
```bash
./ubuntu/run_server.sh
```
Open **`http://localhost:8000`** on your host Windows browser (routed through VirtualBox NAT Port Forwarding).

### Run Standalone Python CLI Script on Ubuntu
```bash
source .venv/bin/activate
python -m processor.cli \
  --input sample_data/sales_dirty.csv \
  --missing fill_smart \
  --sort-col revenue \
  --sort-order desc \
  --upload-s3
```

### Production Background Service (`systemd`)
```bash
# Update paths/User in ubuntu/cloud-data-processor.service if your username is not 'ubuntu'
sudo cp ubuntu/cloud-data-processor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cloud-data-processor
sudo systemctl status cloud-data-processor
```

---

## 5. Observing Resource Utilization

- The web dashboard's **VM / Server Resource Utilization** strip displays live Ubuntu CPU %, RAM usage (MB & %), Disk usage (GB & %), worker process RSS, and S3 bucket footprint.
- Each completed job also records **Duration (ms)**, **CPU Time (ms)**, **Memory Delta (MB)**, and **Throughput (records/sec)**—which you can compare across VirtualBox VM configurations (e.g., 1 vCPU vs 2 vCPUs).
