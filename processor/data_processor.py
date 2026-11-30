"""Core Python data processing engine for CSV, delimited text, and plain text files."""

from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


COMMON_NA_VALUES = ["", "NA", "N/A", "na", "n/a", "null", "NULL", "None", "none", "nan", "NaN", "-"]
STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by",
    "is", "was", "are", "were", "be", "been", "this", "that", "it", "as", "from", "not",
}


@dataclass
class ProcessingOptions:
    """User-configurable pipeline options for cleaning, filtering, and sorting."""

    mode: str = "auto"  # "auto", "tabular", "text"
    drop_duplicates: bool = True
    trim_whitespace: bool = True
    standardize_columns: bool = True
    missing_strategy: str = "fill_smart"  # "fill_smart", "drop_rows", "fill_value", "keep"
    fill_value: str = "Unknown"
    auto_cast_types: bool = True
    filter_column: str = ""
    filter_operator: str = "contains"  # equals, not_equals, contains, gt, gte, lt, lte, not_empty
    filter_value: str = ""
    sort_column: str = ""
    sort_order: str = "asc"  # "asc", "desc"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProcessingResult:
    """Output bundle returned by the Python data processing pipeline."""

    cleaned_bytes: bytes
    cleaned_filename: str
    cleaned_content_type: str
    summary_dict: dict[str, Any]
    summary_text: str


def decode_text_bytes(raw_bytes: bytes) -> tuple[str, str]:
    """Decode uploaded bytes using common text encodings."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace"), "utf-8-replace"


def detect_delimiter_and_mode(filename: str, text: str, requested_mode: str) -> tuple[str, str]:
    """Determine whether input should run through the tabular or text pipeline."""
    ext = Path(filename).suffix.lower()
    if requested_mode in ("tabular", "text"):
        delim = "\t" if ext == ".tsv" else ","
        if requested_mode == "tabular":
            delim = _guess_delimiter(text, default=delim)
        return requested_mode, delim

    if ext == ".csv":
        return "tabular", _guess_delimiter(text, default=",")
    if ext == ".tsv":
        return "tabular", "\t"

    # Heuristic for .txt / .log / other text files: check if lines have consistent delimiters
    sample_lines = [ln for ln in text.splitlines()[:25] if ln.strip()]
    if len(sample_lines) >= 2:
        for candidate in (",", "\t", ";", "|"):
            counts = [ln.count(candidate) for ln in sample_lines[:10]]
            if counts[0] >= 1 and len(set(counts)) == 1:
                return "tabular", candidate
            if min(counts) >= 2 and (max(counts) - min(counts)) <= 1:
                return "tabular", candidate

    return "text", "\n"


def _guess_delimiter(text: str, default: str = ",") -> str:
    sample = "\n".join(text.splitlines()[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=[",", "\t", ";", "|"])
        return dialect.delimiter
    except csv.Error:
        return default


def _standardize_column_names(columns: list[Any]) -> tuple[list[str], dict[str, str]]:
    """Normalize column names to unique snake_case identifiers and return mapping."""
    seen: dict[str, int] = {}
    standardized: list[str] = []
    mapping: dict[str, str] = {}

    for idx, col in enumerate(columns):
        original = str(col).strip()
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", original).strip("_").lower()
        if not slug:
            slug = f"column_{idx + 1}"
        if slug in seen:
            seen[slug] += 1
            unique_slug = f"{slug}_{seen[slug]}"
        else:
            seen[slug] = 1
            unique_slug = slug
        standardized.append(unique_slug)
        mapping[original] = unique_slug
    return standardized, mapping


def _safe_json_value(val: Any) -> Any:
    """Convert pandas/numpy scalars and NaNs into strict JSON-compatible Python values."""
    if val is None:
        return None
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    if pd.isna(val):
        return None
    if hasattr(val, "item"):
        try:
            item = val.item()
            if isinstance(item, float) and (math.isnan(item) or math.isinf(item)):
                return None
            return item
        except Exception:
            pass
    if isinstance(val, (pd.Timestamp, datetime)):
        return val.isoformat()
    return val


def _df_to_records_preview(df: pd.DataFrame, limit: int = 20) -> list[dict[str, Any]]:
    subset = df.head(limit)
    rows: list[dict[str, Any]] = []
    for record in subset.to_dict(orient="records"):
        rows.append({str(k): _safe_json_value(v) for k, v in record.items()})
    return rows


def _auto_cast_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Coerce numeric-looking string columns (including currency/commas) to numeric types."""
    casted_cols: list[str] = []
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            continue
        series = df[col].dropna()
        if series.empty:
            continue
        as_str = series.astype(str).str.strip()
        cleaned_num = as_str.str.replace(r"^[$€£₹]\s*", "", regex=True).str.replace(",", "", regex=False)
        parsed = pd.to_numeric(cleaned_num, errors="coerce")
        success_ratio = float(parsed.notna().sum()) / float(len(series))
        if success_ratio >= 0.85:
            full_cleaned = (
                df[col]
                .astype(str)
                .str.strip()
                .where(df[col].notna(), None)
            )
            full_cleaned = full_cleaned.map(
                lambda x: re.sub(r"^[$€£₹]\s*", "", x).replace(",", "") if isinstance(x, str) else x
            )
            df[col] = pd.to_numeric(full_cleaned, errors="coerce")
            casted_cols.append(col)
    return df, casted_cols


def _resolve_column(df: pd.DataFrame, requested: str, col_mapping: dict[str, str]) -> str | None:
    if not requested:
        return None
    req = requested.strip()
    if req in df.columns:
        return req
    if req in col_mapping and col_mapping[req] in df.columns:
        return col_mapping[req]
    lower_map = {c.lower(): c for c in df.columns}
    return lower_map.get(req.lower())


def _apply_filter(df: pd.DataFrame, col: str, operator: str, value: str) -> pd.DataFrame:
    series = df[col]
    op = (operator or "contains").lower()

    if op == "not_empty":
        mask = series.notna() & (series.astype(str).str.strip() != "")
        return df[mask]

    if op in ("gt", "gte", "lt", "lte"):
        num_series = pd.to_numeric(series, errors="coerce")
        try:
            target = float(value)
            if op == "gt":
                return df[num_series > target]
            if op == "gte":
                return df[num_series >= target]
            if op == "lt":
                return df[num_series < target]
            return df[num_series <= target]
        except ValueError:
            str_series = series.fillna("").astype(str)
            if op == "gt":
                return df[str_series > value]
            if op == "gte":
                return df[str_series >= value]
            if op == "lt":
                return df[str_series < value]
            return df[str_series <= value]

    str_series = series.fillna("").astype(str)
    val_lower = value.strip().lower()
    if op == "equals":
        return df[str_series.str.strip().str.lower() == val_lower]
    if op == "not_equals":
        return df[str_series.str.strip().str.lower() != val_lower]
    # default: contains
    return df[str_series.str.lower().str.contains(re.escape(val_lower), na=False)]


def _build_column_profiles(
    df: pd.DataFrame,
    reverse_mapping: dict[str, str],
) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    total_rows = len(df)

    for col in df.columns:
        series = df[col]
        null_count = int(series.isna().sum())
        non_null_count = int(total_rows - null_count)
        null_pct = round((null_count / total_rows) * 100.0, 2) if total_rows else 0.0
        unique_count = int(series.nunique(dropna=True))

        stats: dict[str, float | None] | None = None
        if pd.api.types.is_numeric_dtype(series) and non_null_count > 0:
            numeric_clean = series.dropna()
            std_val = numeric_clean.std()
            stats = {
                "min": _safe_json_value(round(float(numeric_clean.min()), 4)),
                "max": _safe_json_value(round(float(numeric_clean.max()), 4)),
                "mean": _safe_json_value(round(float(numeric_clean.mean()), 4)),
                "median": _safe_json_value(round(float(numeric_clean.median()), 4)),
                "std": _safe_json_value(round(float(std_val), 4)) if pd.notna(std_val) else 0.0,
                "sum": _safe_json_value(round(float(numeric_clean.sum()), 4)),
            }

        top_counts = series.dropna().astype(str).value_counts().head(5)
        top_values = [{"value": str(k), "count": int(v)} for k, v in top_counts.items()]

        profiles.append(
            {
                "name": str(col),
                "original_name": reverse_mapping.get(str(col), str(col)),
                "dtype": str(series.dtype),
                "non_null_count": non_null_count,
                "null_count": null_count,
                "null_pct": null_pct,
                "unique_count": unique_count,
                "stats": stats,
                "top_values": top_values,
            }
        )
    return profiles


def _format_summary_text(summary: dict[str, Any]) -> str:
    meta = summary["job_metadata"]
    counts = summary["record_counts"]
    lines = [
        "=" * 72,
        "CLOUD-BASED AUTOMATED DATA PROCESSING & STORAGE SYSTEM - SUMMARY REPORT",
        "=" * 72,
        f"Source File      : {meta['filename']}",
        f"Detected Format  : {meta['detected_format']} (delimiter={repr(meta['delimiter'])}, encoding={meta['encoding']})",
        f"Processed At UTC : {meta['processed_at']}",
        "",
        "RECORD COUNTS",
        "-" * 72,
        f"Raw Records             : {counts['raw_records']}",
        f"Empty Rows Removed      : {counts['empty_rows_removed']}",
        f"Duplicates Removed      : {counts['duplicates_removed']}",
        f"Missing Values Detected : {counts['missing_values_detected']}",
        f"Missing Values Handled  : {counts['missing_values_handled']}",
        f"Rows Dropped (Missing)  : {counts['rows_dropped_missing']}",
        f"Cleaned Records         : {counts['cleaned_records']}",
        f"Filtered Out Records    : {counts['filtered_out_records']}",
        f"Final Output Records    : {counts['final_records']}",
        f"Columns (Raw -> Final)  : {counts['raw_columns']} -> {counts['final_columns']}",
        "",
        "CLEANING & PROCESSING ACTIONS",
        "-" * 72,
    ]
    for action in summary.get("cleaning_actions", []):
        lines.append(f"  * {action}")

    if summary.get("column_profiles"):
        lines.extend(["", "COLUMN ANALYTICAL PROFILES", "-" * 72])
        for prof in summary["column_profiles"]:
            lines.append(
                f"  - {prof['name']} ({prof['dtype']}): non-null={prof['non_null_count']}, "
                f"null={prof['null_count']} ({prof['null_pct']}%), unique={prof['unique_count']}"
            )
            if prof.get("stats"):
                st = prof["stats"]
                lines.append(
                    f"      stats -> min={st['min']}, max={st['max']}, mean={st['mean']}, "
                    f"median={st['median']}, std={st['std']}, sum={st['sum']}"
                )

    if summary.get("text_summary"):
        ts = summary["text_summary"]
        lines.extend(["", "TEXT ANALYTICS SUMMARY", "-" * 72])
        lines.append(f"  Total Words      : {ts['total_words']}")
        lines.append(f"  Unique Words     : {ts['unique_words']}")
        lines.append(f"  Total Characters : {ts['total_characters']}")
        lines.append(f"  Avg Words/Line   : {ts['avg_words_per_line']}")
        if ts.get("log_levels"):
            lines.append(f"  Log Levels       : {ts['log_levels']}")

    lines.append("=" * 72)
    return "\n".join(lines) + "\n"


def _process_tabular(
    filename: str,
    text: str,
    encoding: str,
    delimiter: str,
    options: ProcessingOptions,
) -> ProcessingResult:
    cleaning_actions: list[str] = []

    raw_df = pd.read_csv(
        io.StringIO(text),
        sep=delimiter,
        dtype=str,
        keep_default_na=True,
        na_values=COMMON_NA_VALUES,
        on_bad_lines="skip",
    )

    raw_records = int(len(raw_df))
    raw_columns = int(len(raw_df.columns))
    raw_sample = _df_to_records_preview(raw_df, limit=10)

    df = raw_df.copy()

    # Standardize column names
    col_mapping: dict[str, str] = {str(c): str(c) for c in df.columns}
    if options.standardize_columns:
        new_cols, col_mapping = _standardize_column_names(list(df.columns))
        if list(df.columns) != new_cols:
            cleaning_actions.append(f"Standardized {len(new_cols)} column header(s) to snake_case.")
        df.columns = new_cols

    reverse_mapping = {v: k for k, v in col_mapping.items()}

    # Trim whitespace and normalize blank strings to NA
    if options.trim_whitespace:
        trimmed_cols = 0
        for col in df.columns:
            if df[col].dtype == object or pd.api.types.is_string_dtype(df[col]):
                cleaned_col = df[col].map(lambda x: x.strip() if isinstance(x, str) else x)
                cleaned_col = cleaned_col.replace(r"^\s*$", pd.NA, regex=True)
                for na_tok in COMMON_NA_VALUES:
                    if na_tok:
                        cleaned_col = cleaned_col.replace(na_tok, pd.NA)
                df[col] = cleaned_col
                trimmed_cols += 1
        if trimmed_cols > 0:
            cleaning_actions.append(f"Trimmed whitespace & normalized blank tokens across {trimmed_cols} column(s).")

    # Drop completely empty rows & columns (after whitespace/NA normalization)
    before_empty_rows = len(df)
    df = df.dropna(how="all")
    empty_rows_removed = int(before_empty_rows - len(df))
    if empty_rows_removed > 0:
        cleaning_actions.append(f"Removed {empty_rows_removed} completely empty row(s).")

    before_empty_cols = len(df.columns)
    df = df.dropna(axis=1, how="all")
    empty_cols_removed = int(before_empty_cols - len(df.columns))
    if empty_cols_removed > 0:
        cleaning_actions.append(f"Dropped {empty_cols_removed} completely empty column(s).")

    # Auto-cast numeric columns
    if options.auto_cast_types:
        df, casted = _auto_cast_columns(df)
        if casted:
            cleaning_actions.append(f"Auto-detected numeric types for column(s): {', '.join(casted)}.")

    # Deduplicate rows
    duplicates_removed = 0
    if options.drop_duplicates:
        before_dup = len(df)
        df = df.drop_duplicates()
        duplicates_removed = int(before_dup - len(df))
        if duplicates_removed > 0:
            cleaning_actions.append(f"Removed {duplicates_removed} duplicate record(s).")

    # Missing values detection & handling
    missing_values_detected = int(df.isna().sum().sum())
    missing_values_handled = 0
    rows_dropped_missing = 0

    if missing_values_detected > 0:
        strategy = (options.missing_strategy or "fill_smart").lower()
        if strategy == "drop_rows":
            before_drop = len(df)
            df = df.dropna()
            rows_dropped_missing = int(before_drop - len(df))
            missing_values_handled = missing_values_detected
            cleaning_actions.append(
                f"Dropped {rows_dropped_missing} row(s) containing {missing_values_detected} missing value(s)."
            )
        elif strategy == "fill_smart":
            for col in df.columns:
                col_nulls = int(df[col].isna().sum())
                if col_nulls == 0:
                    continue
                if pd.api.types.is_numeric_dtype(df[col]):
                    med = df[col].median()
                    fill_val = 0 if pd.isna(med) else round(float(med), 4)
                    df[col] = df[col].fillna(fill_val)
                else:
                    df[col] = df[col].fillna(options.fill_value or "Unknown")
                missing_values_handled += col_nulls
            cleaning_actions.append(
                f"Imputed {missing_values_handled} missing value(s) (median for numeric, 'Unknown' for text)."
            )
        elif strategy == "fill_value":
            fill_tok = options.fill_value or "N/A"
            for col in df.columns:
                col_nulls = int(df[col].isna().sum())
                if col_nulls == 0:
                    continue
                if pd.api.types.is_numeric_dtype(df[col]):
                    try:
                        df[col] = df[col].fillna(float(fill_tok))
                    except ValueError:
                        df[col] = df[col].astype(object).fillna(fill_tok)
                else:
                    df[col] = df[col].fillna(fill_tok)
                missing_values_handled += col_nulls
            cleaning_actions.append(
                f"Filled {missing_values_handled} missing value(s) with '{fill_tok}'."
            )
        else:
            cleaning_actions.append(
                f"Retained {missing_values_detected} missing value(s) (strategy='keep')."
            )

    cleaned_records = int(len(df))

    # Filtering
    filtered_out_records = 0
    resolved_filter_col = _resolve_column(df, options.filter_column, col_mapping)
    if resolved_filter_col and (options.filter_value or options.filter_operator == "not_empty"):
        before_filter = len(df)
        df = _apply_filter(df, resolved_filter_col, options.filter_operator, options.filter_value)
        filtered_out_records = int(before_filter - len(df))
        cleaning_actions.append(
            f"Filtered '{resolved_filter_col}' ({options.filter_operator} '{options.filter_value}'): "
            f"kept {len(df)}, excluded {filtered_out_records} record(s)."
        )

    # Sorting
    resolved_sort_col = _resolve_column(df, options.sort_column, col_mapping)
    if resolved_sort_col:
        ascending = (options.sort_order or "asc").lower() != "desc"
        df = df.sort_values(by=resolved_sort_col, ascending=ascending, na_position="last", kind="mergesort")
        direction = "ascending" if ascending else "descending"
        cleaning_actions.append(f"Sorted records by '{resolved_sort_col}' ({direction}).")

    df = df.reset_index(drop=True)
    final_records = int(len(df))
    final_columns = int(len(df.columns))

    if not cleaning_actions:
        cleaning_actions.append("Validated dataset structure; no modifications required.")

    column_profiles = _build_column_profiles(df, reverse_mapping)
    processed_sample = _df_to_records_preview(df, limit=25)

    cleaned_csv = df.to_csv(index=False)
    cleaned_bytes = cleaned_csv.encode("utf-8")
    stem = Path(filename).stem
    cleaned_filename = f"cleaned_{stem}.csv"

    summary_dict: dict[str, Any] = {
        "job_metadata": {
            "filename": filename,
            "cleaned_filename": cleaned_filename,
            "detected_format": "tabular_csv",
            "delimiter": delimiter,
            "encoding": encoding,
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "options": options.to_dict(),
        },
        "record_counts": {
            "raw_records": raw_records,
            "empty_rows_removed": empty_rows_removed,
            "duplicates_removed": duplicates_removed,
            "missing_values_detected": missing_values_detected,
            "missing_values_handled": missing_values_handled,
            "rows_dropped_missing": rows_dropped_missing,
            "cleaned_records": cleaned_records,
            "filtered_out_records": filtered_out_records,
            "final_records": final_records,
            "raw_columns": raw_columns,
            "final_columns": final_columns,
        },
        "cleaning_actions": cleaning_actions,
        "column_profiles": column_profiles,
        "text_summary": None,
        "preview": {
            "columns": [str(c) for c in df.columns],
            "raw_sample": raw_sample,
            "processed_sample": processed_sample,
        },
    }
    summary_text = _format_summary_text(summary_dict)

    return ProcessingResult(
        cleaned_bytes=cleaned_bytes,
        cleaned_filename=cleaned_filename,
        cleaned_content_type="text/csv; charset=utf-8",
        summary_dict=summary_dict,
        summary_text=summary_text,
    )


def _process_plain_text(
    filename: str,
    text: str,
    encoding: str,
    options: ProcessingOptions,
) -> ProcessingResult:
    cleaning_actions: list[str] = []
    raw_lines = text.splitlines()
    raw_records = len(raw_lines)
    raw_sample = [
        {"line_no": idx + 1, "content": ln, "word_count": len(ln.split()), "char_count": len(ln)}
        for idx, ln in enumerate(raw_lines[:10])
    ]

    lines = list(raw_lines)

    if options.trim_whitespace:
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in lines]
        cleaning_actions.append("Trimmed leading/trailing whitespace and normalized internal spacing.")

    # Remove empty lines
    non_empty = [ln for ln in lines if ln != ""]
    empty_rows_removed = len(lines) - len(non_empty)
    lines = non_empty
    if empty_rows_removed > 0:
        cleaning_actions.append(f"Removed {empty_rows_removed} blank line(s).")

    # Deduplicate lines preserving order
    duplicates_removed = 0
    if options.drop_duplicates:
        seen: set[str] = set()
        deduped: list[str] = []
        for ln in lines:
            if ln not in seen:
                seen.add(ln)
                deduped.append(ln)
        duplicates_removed = len(lines) - len(deduped)
        lines = deduped
        if duplicates_removed > 0:
            cleaning_actions.append(f"Removed {duplicates_removed} duplicate line(s).")

    cleaned_records = len(lines)

    # Filter lines
    filtered_out_records = 0
    if options.filter_value:
        needle = options.filter_value.strip().lower()
        op = (options.filter_operator or "contains").lower()
        before_filter = len(lines)
        if op == "not_equals":
            lines = [ln for ln in lines if ln.lower() != needle]
        elif op == "equals":
            lines = [ln for ln in lines if ln.lower() == needle]
        elif op == "gt":
            try:
                min_len = int(options.filter_value)
                lines = [ln for ln in lines if len(ln) > min_len]
            except ValueError:
                pass
        elif op == "lt":
            try:
                max_len = int(options.filter_value)
                lines = [ln for ln in lines if len(ln) < max_len]
            except ValueError:
                pass
        else:
            lines = [ln for ln in lines if needle in ln.lower()]
        filtered_out_records = before_filter - len(lines)
        cleaning_actions.append(
            f"Filtered text lines ({op} '{options.filter_value}'): kept {len(lines)}, excluded {filtered_out_records}."
        )

    # Sort lines
    if options.sort_column or options.sort_order in ("asc", "desc"):
        reverse = (options.sort_order or "asc").lower() == "desc"
        if (options.sort_column or "").lower() in ("length", "char_count"):
            lines = sorted(lines, key=len, reverse=reverse)
            cleaning_actions.append(f"Sorted text lines by character length ({'desc' if reverse else 'asc'}).")
        elif options.sort_column:
            lines = sorted(lines, key=lambda s: s.lower(), reverse=reverse)
            cleaning_actions.append(f"Sorted text lines alphabetically ({'desc' if reverse else 'asc'}).")

    final_records = len(lines)
    if not cleaning_actions:
        cleaning_actions.append("Validated plain-text lines; no modifications required.")

    # Text analytics
    all_words = re.findall(r"[a-zA-Z0-9_'-]+", "\n".join(lines).lower())
    meaningful_words = [w for w in all_words if w not in STOPWORDS and len(w) > 1]
    top_words = [{"word": w, "count": c} for w, c in Counter(meaningful_words).most_common(12)]
    total_chars = sum(len(ln) for ln in lines)
    avg_words = round(len(all_words) / final_records, 2) if final_records else 0.0

    log_levels: dict[str, int] = {}
    for level in ("ERROR", "WARN", "WARNING", "INFO", "DEBUG", "CRITICAL"):
        cnt = sum(1 for ln in lines if re.search(rf"\b{level}\b", ln, re.IGNORECASE))
        if cnt > 0:
            log_levels[level] = cnt

    processed_sample = [
        {"line_no": idx + 1, "content": ln, "word_count": len(ln.split()), "char_count": len(ln)}
        for idx, ln in enumerate(lines[:25])
    ]

    cleaned_bytes = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    stem = Path(filename).stem
    cleaned_filename = f"cleaned_{stem}.txt"

    summary_dict: dict[str, Any] = {
        "job_metadata": {
            "filename": filename,
            "cleaned_filename": cleaned_filename,
            "detected_format": "plain_text",
            "delimiter": "\\n",
            "encoding": encoding,
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "options": options.to_dict(),
        },
        "record_counts": {
            "raw_records": raw_records,
            "empty_rows_removed": empty_rows_removed,
            "duplicates_removed": duplicates_removed,
            "missing_values_detected": empty_rows_removed,
            "missing_values_handled": empty_rows_removed,
            "rows_dropped_missing": empty_rows_removed,
            "cleaned_records": cleaned_records,
            "filtered_out_records": filtered_out_records,
            "final_records": final_records,
            "raw_columns": 1,
            "final_columns": 4,
        },
        "cleaning_actions": cleaning_actions,
        "column_profiles": [
            {
                "name": "word_count",
                "original_name": "word_count",
                "dtype": "int64",
                "non_null_count": final_records,
                "null_count": 0,
                "null_pct": 0.0,
                "unique_count": len({len(ln.split()) for ln in lines}),
                "stats": {
                    "min": min((len(ln.split()) for ln in lines), default=0),
                    "max": max((len(ln.split()) for ln in lines), default=0),
                    "mean": avg_words,
                    "median": avg_words,
                    "std": 0.0,
                    "sum": len(all_words),
                },
                "top_values": [
                    {"value": item["word"], "count": item["count"]} for item in top_words[:5]
                ],
            }
        ],
        "text_summary": {
            "total_words": len(all_words),
            "unique_words": len(set(all_words)),
            "total_characters": total_chars,
            "avg_words_per_line": avg_words,
            "top_words": top_words,
            "log_levels": log_levels,
        },
        "preview": {
            "columns": ["line_no", "content", "word_count", "char_count"],
            "raw_sample": raw_sample,
            "processed_sample": processed_sample,
        },
    }
    summary_text = _format_summary_text(summary_dict)

    return ProcessingResult(
        cleaned_bytes=cleaned_bytes,
        cleaned_filename=cleaned_filename,
        cleaned_content_type="text/plain; charset=utf-8",
        summary_dict=summary_dict,
        summary_text=summary_text,
    )


def process_file_bytes(
    filename: str,
    raw_bytes: bytes,
    options: ProcessingOptions | None = None,
) -> ProcessingResult:
    """Run automated cleaning, filtering, sorting, and summary generation on CSV or text bytes."""
    opts = options or ProcessingOptions()
    text, encoding = decode_text_bytes(raw_bytes)
    if not text.strip():
        raise ValueError("Uploaded file is empty.")

    mode, delimiter = detect_delimiter_and_mode(filename, text, opts.mode)
    if mode == "tabular":
        return _process_tabular(filename, text, encoding, delimiter, opts)
    return _process_plain_text(filename, text, encoding, opts)
