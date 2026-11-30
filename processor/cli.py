"""Standalone CLI tool for Ubuntu VirtualBox execution and S3 pipeline testing."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from processor.data_processor import ProcessingOptions, process_file_bytes
from processor.resource_monitor import JobResourceTracker, get_system_metrics
from processor.s3_storage import S3StorageService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cloud-Based Automated Data Processing & Storage CLI (Ubuntu/S3)."
    )
    parser.add_argument("--input", required=True, help="Path to local CSV or TXT file.")
    parser.add_argument("--output-dir", default="cli_output", help="Local output folder for results.")
    parser.add_argument("--mode", choices=["auto", "tabular", "text"], default="auto")
    parser.add_argument(
        "--missing",
        choices=["fill_smart", "drop_rows", "fill_value", "keep"],
        default="fill_smart",
    )
    parser.add_argument("--fill-value", default="Unknown")
    parser.add_argument("--no-dedup", action="store_true", help="Keep duplicate rows/lines.")
    parser.add_argument("--no-trim", action="store_true", help="Do not trim whitespace.")
    parser.add_argument("--filter-col", default="", help="Column to filter on.")
    parser.add_argument(
        "--filter-op",
        choices=["equals", "not_equals", "contains", "gt", "gte", "lt", "lte", "not_empty"],
        default="contains",
    )
    parser.add_argument("--filter-val", default="", help="Filter target value.")
    parser.add_argument("--sort-col", default="", help="Column (or 'length') to sort by.")
    parser.add_argument("--sort-order", choices=["asc", "desc"], default="asc")
    parser.add_argument("--upload-s3", action="store_true", help="Also upload inputs/outputs to S3.")
    parser.add_argument("--job-id", default="cli-job", help="Prefix job ID for S3 keys.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"[ERROR] Input file not found: {input_path}", file=sys.stderr)
        return 1

    raw_bytes = input_path.read_bytes()
    options = ProcessingOptions(
        mode=args.mode,
        drop_duplicates=not args.no_dedup,
        trim_whitespace=not args.no_trim,
        missing_strategy=args.missing,
        fill_value=args.fill_value,
        filter_column=args.filter_col,
        filter_operator=args.filter_op,
        filter_value=args.filter_val,
        sort_column=args.sort_col,
        sort_order=args.sort_order,
    )

    print(f"[STATUS] Processing '{input_path.name}' ({len(raw_bytes)} bytes)...")
    with JobResourceTracker() as tracker:
        result = process_file_bytes(input_path.name, raw_bytes, options)
    usage = tracker.finalize_throughput(result.summary_dict["record_counts"]["raw_records"])

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned_path = out_dir / result.cleaned_filename
    summary_json_path = out_dir / "summary.json"
    summary_txt_path = out_dir / "summary.txt"

    cleaned_path.write_bytes(result.cleaned_bytes)
    summary_json_path.write_text(json.dumps(result.summary_dict, indent=2), encoding="utf-8")
    summary_txt_path.write_text(result.summary_text, encoding="utf-8")

    print(result.summary_text)
    print("RESOURCE UTILIZATION")
    print("-" * 72)
    print(f"Duration (ms)      : {usage['duration_ms']}")
    print(f"CPU Time (ms)      : {usage['cpu_time_ms']}")
    print(f"Memory Delta (MB)  : {usage['memory_delta_mb']}")
    print(f"Throughput (rec/s) : {usage['records_per_sec']}")
    sys_metrics = get_system_metrics(out_dir)
    print(f"Host OS            : {sys_metrics['os']} | CPU {sys_metrics['cpu_percent']}% | RAM {sys_metrics['memory_percent']}%")

    if args.upload_s3:
        storage = S3StorageService()
        raw_obj = storage.upload_bytes(f"raw/{args.job_id}/{input_path.name}", raw_bytes, "text/plain")
        proc_obj = storage.upload_bytes(
            f"processed/{args.job_id}/{result.cleaned_filename}",
            result.cleaned_bytes,
            result.cleaned_content_type,
        )
        rep_obj = storage.upload_bytes(
            f"reports/{args.job_id}/summary.json",
            json.dumps(result.summary_dict, indent=2).encode("utf-8"),
            "application/json",
        )
        print("\nS3 STORAGE ARTIFACTS")
        print("-" * 72)
        print(f"Backend Mode : {storage.backend_mode}")
        print(f"Raw Input    : {raw_obj['s3_uri']}")
        print(f"Cleaned Out  : {proc_obj['s3_uri']}")
        print(f"Summary JSON : {rep_obj['s3_uri']}")

    print(f"\n[DONE] Local outputs saved to: {out_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
