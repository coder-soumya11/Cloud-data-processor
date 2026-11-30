"""Unit tests for CSV and text automated processing engine."""

from __future__ import annotations

from pathlib import Path

from processor.data_processor import ProcessingOptions, process_file_bytes


SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_tabular_csv_cleaning_filtering_sorting() -> None:
    raw_bytes = (SAMPLE_DIR / "sales_dirty.csv").read_bytes()
    options = ProcessingOptions(
        mode="auto",
        drop_duplicates=True,
        trim_whitespace=True,
        standardize_columns=True,
        missing_strategy="fill_smart",
        auto_cast_types=True,
        filter_column="region",
        filter_operator="equals",
        filter_value="West",
        sort_column="revenue",
        sort_order="desc",
    )
    result = process_file_bytes("sales_dirty.csv", raw_bytes, options)
    counts = result.summary_dict["record_counts"]

    assert result.summary_dict["job_metadata"]["detected_format"] == "tabular_csv"
    assert counts["raw_records"] == 15
    assert counts["empty_rows_removed"] == 1
    assert counts["duplicates_removed"] == 2
    assert counts["missing_values_detected"] >= 3
    assert counts["missing_values_handled"] == counts["missing_values_detected"]
    assert counts["cleaned_records"] == 12
    assert counts["final_records"] == 4
    assert counts["filtered_out_records"] == 8

    # Verify descending revenue sort on processed sample
    revenues = [row["revenue"] for row in result.summary_dict["preview"]["processed_sample"]]
    assert revenues == sorted(revenues, reverse=True)
    assert result.cleaned_filename == "cleaned_sales_dirty.csv"
    assert "RECORD COUNTS" in result.summary_text


def test_tabular_drop_missing_rows_strategy() -> None:
    csv_data = (
        "Name,Score\n"
        "Alice,95\n"
        "Bob,\n"
        "Charlie,88\n"
        "Alice,95\n"
    ).encode("utf-8")
    options = ProcessingOptions(missing_strategy="drop_rows", drop_duplicates=True)
    result = process_file_bytes("scores.csv", csv_data, options)
    counts = result.summary_dict["record_counts"]

    assert counts["raw_records"] == 4
    assert counts["duplicates_removed"] == 1
    assert counts["rows_dropped_missing"] == 1
    assert counts["final_records"] == 2


def test_plain_text_log_processing_and_analytics() -> None:
    raw_bytes = (SAMPLE_DIR / "server_logs.txt").read_bytes()
    options = ProcessingOptions(
        mode="auto",
        drop_duplicates=True,
        trim_whitespace=True,
        filter_operator="contains",
        filter_value="ERROR",
        sort_column="content",
        sort_order="asc",
    )
    result = process_file_bytes("server_logs.txt", raw_bytes, options)
    counts = result.summary_dict["record_counts"]
    text_summary = result.summary_dict["text_summary"]

    assert result.summary_dict["job_metadata"]["detected_format"] == "plain_text"
    assert counts["empty_rows_removed"] == 2
    assert counts["duplicates_removed"] == 2
    assert counts["final_records"] == 2
    assert text_summary is not None
    assert text_summary["log_levels"].get("ERROR") == 2
    assert result.cleaned_filename == "cleaned_server_logs.txt"
