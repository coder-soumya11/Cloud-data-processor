"""System and per-job resource utilization monitor."""

from __future__ import annotations

import os
import platform
import shutil
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore

    HAS_PSUTIL = True
except ImportError:
    psutil = None
    HAS_PSUTIL = False


def _read_linux_meminfo() -> tuple[float, float, float]:
    """Fallback memory reader from /proc/meminfo on Ubuntu/Linux when psutil is absent."""
    mem_total_kb = 0.0
    mem_avail_kb = 0.0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_total_kb = float(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    mem_avail_kb = float(line.split()[1])
    except OSError:
        return 0.0, 0.0, 0.0
    total_mb = round(mem_total_kb / 1024.0, 2)
    avail_mb = round(mem_avail_kb / 1024.0, 2)
    used_mb = round(max(0.0, total_mb - avail_mb), 2)
    return total_mb, used_mb, avail_mb


def get_system_metrics(disk_path: str | Path = ".") -> dict[str, Any]:
    """Collect current CPU, RAM, Disk, and host environment utilization metrics."""
    disk = shutil.disk_usage(str(disk_path))
    disk_total_gb = round(disk.total / (1024**3), 2)
    disk_used_gb = round(disk.used / (1024**3), 2)
    disk_free_gb = round(disk.free / (1024**3), 2)
    disk_percent = round((disk.used / disk.total) * 100.0, 1) if disk.total else 0.0

    cpu_count = os.cpu_count() or 1
    cpu_percent = 0.0
    mem_total_mb = 0.0
    mem_used_mb = 0.0
    mem_available_mb = 0.0
    mem_percent = 0.0
    process_rss_mb = 0.0
    process_threads = 1

    if HAS_PSUTIL and psutil is not None:
        cpu_percent = round(psutil.cpu_percent(interval=0.05), 1)
        vm = psutil.virtual_memory()
        mem_total_mb = round(vm.total / (1024**2), 2)
        mem_used_mb = round(vm.used / (1024**2), 2)
        mem_available_mb = round(vm.available / (1024**2), 2)
        mem_percent = round(vm.percent, 1)
        proc = psutil.Process(os.getpid())
        process_rss_mb = round(proc.memory_info().rss / (1024**2), 2)
        process_threads = proc.num_threads()
    elif platform.system().lower() == "linux":
        mem_total_mb, mem_used_mb, mem_available_mb = _read_linux_meminfo()
        if mem_total_mb > 0:
            mem_percent = round((mem_used_mb / mem_total_mb) * 100.0, 1)
        try:
            load_1m = os.getloadavg()[0]
            cpu_percent = round(min(100.0, (load_1m / cpu_count) * 100.0), 1)
        except OSError:
            cpu_percent = 0.0

    os_label = f"{platform.system()} {platform.release()}"
    if platform.system().lower() == "linux" and Path("/etc/os-release").exists():
        try:
            text = Path("/etc/os-release").read_text(encoding="utf-8", errors="ignore")
            for line in text.splitlines():
                if line.startswith("PRETTY_NAME="):
                    os_label = line.split("=", 1)[1].strip().strip('"')
                    break
        except OSError:
            pass

    return {
        "hostname": socket.gethostname(),
        "os": os_label,
        "architecture": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_cores": cpu_count,
        "cpu_percent": cpu_percent,
        "memory_total_mb": mem_total_mb,
        "memory_used_mb": mem_used_mb,
        "memory_available_mb": mem_available_mb,
        "memory_percent": mem_percent,
        "disk_total_gb": disk_total_gb,
        "disk_used_gb": disk_used_gb,
        "disk_free_gb": disk_free_gb,
        "disk_percent": disk_percent,
        "process_rss_mb": process_rss_mb,
        "process_threads": process_threads,
        "psutil_enabled": HAS_PSUTIL,
    }


@dataclass
class JobResourceUsage:
    """Measured compute resources consumed while executing a single processing job."""

    duration_ms: float = 0.0
    cpu_time_ms: float = 0.0
    memory_before_mb: float = 0.0
    memory_after_mb: float = 0.0
    memory_delta_mb: float = 0.0
    records_per_sec: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "duration_ms": round(self.duration_ms, 2),
            "cpu_time_ms": round(self.cpu_time_ms, 2),
            "memory_before_mb": round(self.memory_before_mb, 2),
            "memory_after_mb": round(self.memory_after_mb, 2),
            "memory_delta_mb": round(self.memory_delta_mb, 2),
            "records_per_sec": round(self.records_per_sec, 2),
        }


class JobResourceTracker:
    """Context manager to measure wall time, CPU time, and memory delta for a job."""

    def __init__(self) -> None:
        self._start_wall = 0.0
        self._start_cpu = 0.0
        self._start_mem_mb = 0.0
        self.usage = JobResourceUsage()

    @staticmethod
    def _current_rss_mb() -> float:
        if HAS_PSUTIL and psutil is not None:
            return psutil.Process(os.getpid()).memory_info().rss / (1024**2)
        return 0.0

    def __enter__(self) -> "JobResourceTracker":
        self._start_wall = time.perf_counter()
        self._start_cpu = time.process_time()
        self._start_mem_mb = self._current_rss_mb()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        end_wall = time.perf_counter()
        end_cpu = time.process_time()
        end_mem_mb = self._current_rss_mb()

        self.usage.duration_ms = (end_wall - self._start_wall) * 1000.0
        self.usage.cpu_time_ms = (end_cpu - self._start_cpu) * 1000.0
        self.usage.memory_before_mb = self._start_mem_mb
        self.usage.memory_after_mb = end_mem_mb
        self.usage.memory_delta_mb = end_mem_mb - self._start_mem_mb

    def finalize_throughput(self, record_count: int) -> dict[str, float]:
        if self.usage.duration_ms > 0 and record_count > 0:
            self.usage.records_per_sec = record_count / (self.usage.duration_ms / 1000.0)
        return self.usage.to_dict()
