import os
import shutil
import threading
import time
from pathlib import Path


_CPU_LOCK = threading.Lock()
_CPU_SAMPLE: tuple[int, int] | None = None


def _memory() -> tuple[float, float]:
    values = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        values[key] = int(value.strip().split()[0])
    total = values["MemTotal"] / 1024 / 1024
    available = values["MemAvailable"] / 1024 / 1024
    return total, total - available


def _cpu_times() -> tuple[int, int]:
    fields = Path("/proc/stat").read_text().splitlines()[0].split()
    if not fields or fields[0] != "cpu":
        raise RuntimeError("/proc/stat CPU row not found")

    values = [int(value) for value in fields[1:]]
    total = sum(values)
    idle = values[3] if len(values) > 3 else 0
    iowait = values[4] if len(values) > 4 else 0
    return total, idle + iowait


def _cpu_used_percent() -> float | None:
    global _CPU_SAMPLE

    with _CPU_LOCK:
        current = _cpu_times()
        previous = _CPU_SAMPLE

        if previous is None:
            _CPU_SAMPLE = current
            time.sleep(0.05)
            current = _cpu_times()
            previous = _CPU_SAMPLE

        _CPU_SAMPLE = current

    total_delta = current[0] - previous[0]
    idle_delta = current[1] - previous[1]
    if total_delta <= 0:
        return None

    used = (1.0 - (idle_delta / total_delta)) * 100.0
    return round(max(0.0, min(100.0, used)), 1)


def get_system_status() -> dict:
    temp_path = Path("/sys/class/thermal/thermal_zone0/temp")
    temp = int(temp_path.read_text().strip()) / 1000 if temp_path.exists() else None
    mem_total, mem_used = _memory()
    disk = shutil.disk_usage("/")
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    return {
        "cpu_used_percent": _cpu_used_percent(),
        "temperature_c": round(temp, 1) if temp is not None else None,
        "memory_used_gb": round(mem_used, 2),
        "memory_total_gb": round(mem_total, 2),
        "disk_used_percent": round((disk.used / disk.total) * 100, 1),
        "uptime_hours": round(uptime / 3600, 1),
        "load_average": [round(x, 2) for x in os.getloadavg()],
    }
