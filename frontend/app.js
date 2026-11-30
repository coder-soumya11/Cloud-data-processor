const state = {
  activeJobId: null,
  pollTimer: null,
  previewMode: "processed",
  activeSummary: null,
};

const els = {
  storagePill: document.getElementById("storage-pill"),
  hostPill: document.getElementById("host-pill"),
  metricCpu: document.getElementById("metric-cpu"),
  barCpu: document.getElementById("bar-cpu"),
  metricCores: document.getElementById("metric-cores"),
  metricRam: document.getElementById("metric-ram"),
  barRam: document.getElementById("bar-ram"),
  metricRamDetail: document.getElementById("metric-ram-detail"),
  metricDisk: document.getElementById("metric-disk"),
  barDisk: document.getElementById("bar-disk"),
  metricDiskDetail: document.getElementById("metric-disk-detail"),
  metricS3Count: document.getElementById("metric-s3-count"),
  metricS3Bytes: document.getElementById("metric-s3-bytes"),
  metricProcRss: document.getElementById("metric-proc-rss"),
  refreshMetricsBtn: document.getElementById("refresh-metrics-btn"),

  dropzone: document.getElementById("dropzone"),
  fileInput: document.getElementById("file-input"),
  selectedFileLabel: document.getElementById("selected-file-label"),
  uploadForm: document.getElementById("upload-form"),
  missingSelect: document.getElementById("opt-missing"),
  customFillRow: document.getElementById("custom-fill-row"),
  runSampleCsvBtn: document.getElementById("run-sample-csv"),
  runSampleTxtBtn: document.getElementById("run-sample-txt"),

  activeJobBadge: document.getElementById("active-job-badge"),
  statusFilename: document.getElementById("status-filename"),
  statusStage: document.getElementById("status-stage"),
  statusPct: document.getElementById("status-pct"),
  statusProgressBar: document.getElementById("status-progress-bar"),
  stageLogs: document.getElementById("stage-logs"),
  jobsHistory: document.getElementById("jobs-history"),
  refreshJobsBtn: document.getElementById("refresh-jobs-btn"),

  resultsSection: document.getElementById("results-section"),
  resultSubtitle: document.getElementById("result-subtitle"),
  downloadButtons: document.getElementById("download-buttons"),
  recordKpis: document.getElementById("record-kpis"),
  cleaningActionsList: document.getElementById("cleaning-actions-list"),
  jobResourceDetails: document.getElementById("job-resource-details"),
  textAnalyticsBox: document.getElementById("text-analytics-box"),
  textAnalyticsContent: document.getElementById("text-analytics-content"),
  profilesTableBody: document.querySelector("#profiles-table tbody"),
  previewTable: document.getElementById("preview-table"),
  previewProcessedBtn: document.getElementById("preview-processed-btn"),
  previewRawBtn: document.getElementById("preview-raw-btn"),
  previewCaption: document.getElementById("preview-caption"),
  jobArtifactsGrid: document.getElementById("job-artifacts-grid"),

  s3BucketCaption: document.getElementById("s3-bucket-caption"),
  s3PrefixFilter: document.getElementById("s3-prefix-filter"),
  refreshS3Btn: document.getElementById("refresh-s3-btn"),
  s3ObjectsBody: document.querySelector("#s3-objects-table tbody"),
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatBytes(bytes) {
  const num = Number(bytes || 0);
  if (num < 1024) return `${num} B`;
  if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`;
  return `${(num / (1024 * 1024)).toFixed(2)} MB`;
}

function formatTime(isoStr) {
  if (!isoStr) return "";
  try {
    return new Date(isoStr).toLocaleTimeString();
  } catch {
    return isoStr;
  }
}

async function fetchJson(url, options = {}) {
  const resp = await fetch(url, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

async function loadTelemetry() {
  try {
    const data = await fetchJson("/api/system/metrics");
    const sys = data.system;
    const st = data.storage;

    const isRealS3 = st.backend_mode === "s3";
    els.storagePill.textContent = isRealS3
      ? `Amazon S3: ${st.bucket_name} (${st.region})`
      : `S3 Simulator: ${st.bucket_name}`;
    els.storagePill.className = `pill ${isRealS3 ? "pill-success" : "pill-info"}`;
    els.hostPill.textContent = `${sys.os} | Python ${sys.python_version}`;

    els.metricCpu.textContent = `${sys.cpu_percent}%`;
    els.barCpu.style.width = `${Math.min(100, sys.cpu_percent)}%`;
    els.metricCores.textContent = `${sys.cpu_cores} vCPU core(s) on ${sys.hostname}`;

    els.metricRam.textContent = `${sys.memory_percent}%`;
    els.barRam.style.width = `${Math.min(100, sys.memory_percent)}%`;
    els.metricRamDetail.textContent = `${sys.memory_used_mb} / ${sys.memory_total_mb} MB`;

    els.metricDisk.textContent = `${sys.disk_percent}%`;
    els.barDisk.style.width = `${Math.min(100, sys.disk_percent)}%`;
    els.metricDiskDetail.textContent = `${sys.disk_used_gb} / ${sys.disk_total_gb} GB`;

    els.metricS3Count.textContent = `${st.object_count} objects`;
    els.metricS3Bytes.textContent = `${formatBytes(st.total_bytes)} stored`;
    els.metricProcRss.textContent = `Worker RSS: ${sys.process_rss_mb} MB`;

    els.s3BucketCaption.textContent = st.fallback_reason
      ? `Bucket: ${st.bucket_name} — ${st.fallback_reason}`
      : `Connected to Amazon S3 bucket '${st.bucket_name}' in region ${st.region}.`;
  } catch (err) {
    console.error("Telemetry error:", err);
  }
}

async function loadJobsHistory() {
  try {
    const data = await fetchJson("/api/jobs");
    const jobs = data.jobs || [];
    if (!jobs.length) {
      els.jobsHistory.innerHTML = `<div class="empty-hint">No jobs processed yet.</div>`;
      return;
    }

    els.jobsHistory.innerHTML = jobs
      .map((j) => {
        const badgeClass =
          j.status === "completed"
            ? "badge-completed"
            : j.status === "failed"
            ? "badge-failed"
            : "badge-running";
        const activeClass = j.job_id === state.activeJobId ? "active" : "";
        const recText = j.record_counts
          ? `${j.record_counts.raw_records} -> ${j.record_counts.final_records} rows`
          : j.current_stage;
        return `
          <div class="job-item ${activeClass}" data-job-id="${escapeHtml(j.job_id)}">
            <div>
              <strong>${escapeHtml(j.filename)}</strong>
              <div class="job-meta">${escapeHtml(j.job_id)} &bull; ${escapeHtml(recText)}</div>
            </div>
            <span class="badge ${badgeClass}">${escapeHtml(j.status)}</span>
          </div>
        `;
      })
      .join("");

    els.jobsHistory.querySelectorAll(".job-item").forEach((node) => {
      node.addEventListener("click", () => {
        const jobId = node.getAttribute("data-job-id");
        selectJob(jobId);
      });
    });
  } catch (err) {
    console.error("Jobs history error:", err);
  }
}

async function loadS3Objects() {
  try {
    const prefix = els.s3PrefixFilter.value;
    const data = await fetchJson(`/api/storage/objects?prefix=${encodeURIComponent(prefix)}`);
    const objs = data.objects || [];
    if (!objs.length) {
      els.s3ObjectsBody.innerHTML = `<tr><td colspan="6" class="empty-hint">No objects found in bucket for prefix '${escapeHtml(prefix || "*")}'.</td></tr>`;
      return;
    }

    els.s3ObjectsBody.innerHTML = objs
      .map(
        (obj) => `
      <tr>
        <td class="mono">${escapeHtml(obj.key)}</td>
        <td class="mono">${escapeHtml(obj.s3_uri)}</td>
        <td>${formatBytes(obj.size_bytes)}</td>
        <td><span class="chip">${escapeHtml(obj.storage_backend)}</span></td>
        <td>${escapeHtml(new Date(obj.last_modified).toLocaleString())}</td>
        <td>
          <a class="btn btn-secondary btn-sm" href="/api/storage/download?key=${encodeURIComponent(obj.key)}">Download</a>
          <button class="btn btn-danger btn-sm s3-del-btn" data-key="${escapeHtml(obj.key)}" type="button">Delete</button>
        </td>
      </tr>`
      )
      .join("");

    els.s3ObjectsBody.querySelectorAll(".s3-del-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const key = btn.getAttribute("data-key");
        await fetchJson(`/api/storage/objects?key=${encodeURIComponent(key)}`, { method: "DELETE" });
        loadS3Objects();
        loadTelemetry();
      });
    });
  } catch (err) {
    console.error("S3 list error:", err);
  }
}

function renderJobStatus(job) {
  els.statusFilename.textContent = `${job.filename} (${formatBytes(job.file_size_bytes)})`;
  els.statusStage.textContent = job.error ? `Error: ${job.error}` : job.current_stage;
  els.statusPct.textContent = `${job.progress_pct}%`;
  els.statusProgressBar.style.width = `${job.progress_pct}%`;

  els.activeJobBadge.textContent = job.status;
  els.activeJobBadge.className = `badge ${
    job.status === "completed"
      ? "badge-completed"
      : job.status === "failed"
      ? "badge-failed"
      : "badge-running"
  }`;

  const logs = job.stage_logs || [];
  els.stageLogs.innerHTML = logs
    .map(
      (l) => `
      <div class="log-entry">
        <span class="log-time">[${formatTime(l.timestamp)}]</span>
        <strong>${escapeHtml(l.stage)}:</strong> ${escapeHtml(l.message)}
      </div>`
    )
    .join("");
  els.stageLogs.scrollTop = els.stageLogs.scrollHeight;
}

function renderJobResults(job) {
  if (job.status !== "completed" || !job.summary) {
    return;
  }
  const summary = job.summary;
  const counts = summary.record_counts || {};
  const meta = summary.job_metadata || {};
  const usage = job.resource_usage || {};

  state.activeSummary = summary;
  els.resultsSection.classList.remove("hidden");
  els.resultSubtitle.textContent = `Job ${job.job_id} • Format: ${meta.detected_format} • Delimiter: ${meta.delimiter} • Encoding: ${meta.encoding}`;

  els.downloadButtons.innerHTML = `
    <a class="btn btn-secondary btn-sm" href="/api/jobs/${job.job_id}/download/cleaned">Download Cleaned File</a>
    <a class="btn btn-secondary btn-sm" href="/api/jobs/${job.job_id}/download/summary_json">Summary JSON</a>
    <a class="btn btn-secondary btn-sm" href="/api/jobs/${job.job_id}/download/summary_txt">Summary Report (.txt)</a>
    <a class="btn btn-ghost btn-sm" href="/api/jobs/${job.job_id}/download/raw">Raw Input</a>
  `;

  const kpis = [
    { label: "Raw Records", value: counts.raw_records ?? 0 },
    { label: "Duplicates Removed", value: counts.duplicates_removed ?? 0 },
    { label: "Missing Handled", value: counts.missing_values_handled ?? 0 },
    { label: "Cleaned Records", value: counts.cleaned_records ?? 0 },
    { label: "Filtered Out", value: counts.filtered_out_records ?? 0 },
    { label: "Final Output Rows", value: counts.final_records ?? 0 },
    { label: "Columns (Raw -> Final)", value: `${counts.raw_columns ?? 0} -> ${counts.final_columns ?? 0}` },
    { label: "Processing Time", value: `${usage.duration_ms ?? 0} ms` },
  ];

  els.recordKpis.innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-card">
        <div class="kpi-label">${escapeHtml(k.label)}</div>
        <div class="kpi-value">${escapeHtml(k.value)}</div>
      </div>`
    )
    .join("");

  const actions = summary.cleaning_actions || [];
  els.cleaningActionsList.innerHTML = actions.map((a) => `<li>${escapeHtml(a)}</li>`).join("");

  els.jobResourceDetails.innerHTML = `
    <div class="kv-item"><span>Duration</span><strong>${usage.duration_ms ?? 0} ms</strong></div>
    <div class="kv-item"><span>CPU Time</span><strong>${usage.cpu_time_ms ?? 0} ms</strong></div>
    <div class="kv-item"><span>Throughput</span><strong>${usage.records_per_sec ?? 0} rec/sec</strong></div>
    <div class="kv-item"><span>Memory Delta</span><strong>${usage.memory_delta_mb ?? 0} MB</strong></div>
  `;

  if (summary.text_summary) {
    const ts = summary.text_summary;
    els.textAnalyticsBox.classList.remove("hidden");
    const topWordsHtml = (ts.top_words || [])
      .map((w) => `<span class="chip">${escapeHtml(w.word)} (${w.count})</span>`)
      .join("");
    const logLevelsHtml = Object.entries(ts.log_levels || {})
      .map(([lvl, cnt]) => `<span class="chip">${escapeHtml(lvl)}: ${cnt}</span>`)
      .join("");
    els.textAnalyticsContent.innerHTML = `
      <div class="kv-list" style="margin-bottom:10px;">
        <div class="kv-item"><span>Total Words</span><strong>${ts.total_words}</strong></div>
        <div class="kv-item"><span>Unique Words</span><strong>${ts.unique_words}</strong></div>
        <div class="kv-item"><span>Total Characters</span><strong>${ts.total_characters}</strong></div>
        <div class="kv-item"><span>Avg Words / Line</span><strong>${ts.avg_words_per_line}</strong></div>
      </div>
      ${logLevelsHtml ? `<div style="margin-bottom:8px;"><strong>Detected Log Levels:</strong><br/>${logLevelsHtml}</div>` : ""}
      <div><strong>Top Frequent Terms:</strong><br/>${topWordsHtml || "<span class='empty-hint'>None</span>"}</div>
    `;
  } else {
    els.textAnalyticsBox.classList.add("hidden");
  }

  // Column profiles
  const profiles = summary.column_profiles || [];
  els.profilesTableBody.innerHTML = profiles
    .map((p) => {
      const minMax = p.stats ? `${p.stats.min} .. ${p.stats.max}` : "-";
      const meanMed = p.stats ? `${p.stats.mean} / ${p.stats.median}` : "-";
      const topVals = (p.top_values || [])
        .slice(0, 3)
        .map((t) => `<span class="chip">${escapeHtml(t.value)} (${t.count})</span>`)
        .join("");
      return `
        <tr>
          <td><strong>${escapeHtml(p.name)}</strong></td>
          <td>${escapeHtml(p.dtype)}</td>
          <td>${p.non_null_count}</td>
          <td>${p.null_count} (${p.null_pct}%)</td>
          <td>${p.unique_count}</td>
          <td>${escapeHtml(minMax)}</td>
          <td>${escapeHtml(meanMed)}</td>
          <td>${topVals || "-"}</td>
        </tr>`;
    })
    .join("");

  renderPreviewTable();

  // S3 artifacts for this job
  const artifacts = job.artifacts || {};
  els.jobArtifactsGrid.innerHTML = Object.entries(artifacts)
    .map(
      ([label, art]) => `
      <div class="artifact-card">
        <strong>${escapeHtml(label.toUpperCase())}</strong>
        <div class="mono">${escapeHtml(art.s3_uri)}</div>
        <div class="metric-sub">Size: ${formatBytes(art.size_bytes)} &bull; ETag: ${escapeHtml(art.etag || "-")}</div>
        <div class="metric-sub">Backend: ${escapeHtml(art.storage_backend)}</div>
        <a class="btn btn-secondary btn-sm" href="/api/jobs/${job.job_id}/download/${label}">Download Artifact</a>
      </div>`
    )
    .join("");
}

function renderPreviewTable() {
  if (!state.activeSummary || !state.activeSummary.preview) return;
  const preview = state.activeSummary.preview;
  const rows =
    state.previewMode === "raw" ? preview.raw_sample || [] : preview.processed_sample || [];
  const cols =
    state.previewMode === "raw" && rows.length
      ? Object.keys(rows[0])
      : preview.columns || (rows.length ? Object.keys(rows[0]) : []);

  els.previewCaption.textContent =
    state.previewMode === "raw"
      ? `Showing first ${rows.length} raw input record(s)`
      : `Showing first ${rows.length} cleaned & processed record(s)`;

  if (!rows.length) {
    els.previewTable.innerHTML = `<tbody><tr><td class="empty-hint">No rows to display (all rows filtered out).</td></tr></tbody>`;
    return;
  }

  const headerHtml = `<thead><tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>`;
  const bodyHtml = `<tbody>${rows
    .map(
      (r) =>
        `<tr>${cols
          .map((c) => `<td title="${escapeHtml(r[c] ?? "")}">${escapeHtml(r[c] ?? "NULL")}</td>`)
          .join("")}</tr>`
    )
    .join("")}</tbody>`;
  els.previewTable.innerHTML = headerHtml + bodyHtml;
}

async function selectJob(jobId, prefetchedJob = null) {
  if (!jobId) return;
  state.activeJobId = jobId;
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }

  try {
    const job =
      prefetchedJob && (prefetchedJob.status === "completed" || prefetchedJob.status === "failed")
        ? prefetchedJob
        : (await fetchJson(`/api/jobs/${encodeURIComponent(jobId)}`)).job;
    renderJobStatus(job);
    loadJobsHistory();

    if (job.status === "completed") {
      renderJobResults(job);
      loadS3Objects();
      loadTelemetry();
    } else if (job.status === "failed") {
      loadTelemetry();
    } else {
      state.pollTimer = setTimeout(() => selectJob(jobId), 450);
    }
  } catch (err) {
    console.error("Poll job error:", err);
  }
}

function buildOptionsFormData() {
  const fd = new FormData();
  fd.append("mode", document.getElementById("opt-mode").value);
  fd.append("missing_strategy", document.getElementById("opt-missing").value);
  fd.append("fill_value", document.getElementById("opt-fill-value").value);

  const form = els.uploadForm;
  fd.append("drop_duplicates", form.querySelector('[name="drop_duplicates"]').checked);
  fd.append("trim_whitespace", form.querySelector('[name="trim_whitespace"]').checked);
  fd.append("standardize_columns", form.querySelector('[name="standardize_columns"]').checked);
  fd.append("auto_cast_types", form.querySelector('[name="auto_cast_types"]').checked);

  fd.append("filter_column", document.getElementById("opt-filter-col").value);
  fd.append("filter_operator", document.getElementById("opt-filter-op").value);
  fd.append("filter_value", document.getElementById("opt-filter-val").value);
  fd.append("sort_column", document.getElementById("opt-sort-col").value);
  fd.append("sort_order", document.getElementById("opt-sort-order").value);
  return fd;
}

// Event Wiring
els.missingSelect.addEventListener("change", () => {
  els.customFillRow.classList.toggle("hidden", els.missingSelect.value !== "fill_value");
});

els.dropzone.addEventListener("click", () => els.fileInput.click());
els.dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.dropzone.classList.add("dragover");
});
els.dropzone.addEventListener("dragleave", () => els.dropzone.classList.remove("dragover"));
els.dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  els.dropzone.classList.remove("dragover");
  if (e.dataTransfer.files.length) {
    els.fileInput.files = e.dataTransfer.files;
    els.selectedFileLabel.textContent = `Selected: ${e.dataTransfer.files[0].name} (${formatBytes(
      e.dataTransfer.files[0].size
    )})`;
  }
});

els.fileInput.addEventListener("change", () => {
  if (els.fileInput.files.length) {
    const f = els.fileInput.files[0];
    els.selectedFileLabel.textContent = `Selected: ${f.name} (${formatBytes(f.size)})`;
  }
});

els.uploadForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!els.fileInput.files.length) {
    alert("Please select a CSV or TXT file first, or click one of the Quick Demo Dataset buttons.");
    return;
  }
  const fd = buildOptionsFormData();
  fd.append("file", els.fileInput.files[0]);

  try {
    const res = await fetchJson("/api/jobs/upload", { method: "POST", body: fd });
    selectJob(res.job.job_id, res.job);
  } catch (err) {
    alert(`Upload failed: ${err.message}`);
  }
});

async function triggerSample(sampleName) {
  const fd = buildOptionsFormData();
  fd.append("sample_name", sampleName);
  try {
    const res = await fetchJson("/api/jobs/run-sample", { method: "POST", body: fd });
    selectJob(res.job.job_id, res.job);
  } catch (err) {
    alert(`Sample run failed: ${err.message}`);
  }
}

els.runSampleCsvBtn.addEventListener("click", () => triggerSample("sales_dirty.csv"));
els.runSampleTxtBtn.addEventListener("click", () => triggerSample("server_logs.txt"));

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(btn.getAttribute("data-tab")).classList.add("active");
  });
});

els.previewProcessedBtn.addEventListener("click", () => {
  state.previewMode = "processed";
  els.previewProcessedBtn.classList.add("active-toggle");
  els.previewRawBtn.classList.remove("active-toggle");
  renderPreviewTable();
});

els.previewRawBtn.addEventListener("click", () => {
  state.previewMode = "raw";
  els.previewRawBtn.classList.add("active-toggle");
  els.previewProcessedBtn.classList.remove("active-toggle");
  renderPreviewTable();
});

els.refreshMetricsBtn.addEventListener("click", loadTelemetry);
els.refreshJobsBtn.addEventListener("click", loadJobsHistory);
els.refreshS3Btn.addEventListener("click", loadS3Objects);
els.s3PrefixFilter.addEventListener("change", loadS3Objects);

// Initialize dashboard
loadTelemetry();
loadJobsHistory();
loadS3Objects();
setInterval(loadTelemetry, 8000);
