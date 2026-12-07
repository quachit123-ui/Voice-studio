"""How busy this machine is: CPU, RAM and NVIDIA GPU, for the meter panel in the page."""
from __future__ import annotations

import os
import platform
import re
import subprocess
import threading
import time
from functools import lru_cache
from typing import Optional

import psutil

GIB = 2**30
psutil.cpu_percent(interval=None)  # the first reading is always 0: start the clock now


@lru_cache(maxsize=1)
def cpu_name() -> str:
    """The marketing name ("12th Gen Intel(R) Core(TM) i3-12100F"), not platform.processor()'s family code."""
    try:
        if os.name == "nt":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        if platform.system() == "Darwin":
            return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
                                  timeout=2).stdout.strip() or platform.processor()
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            m = re.search(r"^model name\s*:\s*(.+)$", f.read(), re.M)
            if m:
                return m.group(1).strip()
    except Exception:
        pass
    return platform.processor() or platform.machine()


def gpu_stats() -> Optional[dict]:
    """First NVIDIA GPU from nvidia-smi (ships with the driver), or None without one."""
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no console flashing up on Windows
        name, util, used, total = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        return {"name": name, "percent": float(util), "used_gb": round(float(used) / 1024, 1),
                "total_gb": round(float(total) / 1024, 1)}
    except Exception:
        return None


_lock = threading.Lock()
_cache: tuple[float, Optional[dict]] = (0.0, None)


def snapshot(max_age: float = 1.0) -> dict:
    """CPU, RAM and GPU now. Several open pages polling at once share one reading per second."""
    global _cache
    with _lock:
        if _cache[1] is not None and time.time() - _cache[0] < max_age:
            return _cache[1]
        freq = psutil.cpu_freq()
        vm = psutil.virtual_memory()
        out = {
            "cpu": {"name": cpu_name(), "percent": round(psutil.cpu_percent(interval=None), 0),
                    "cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(logical=True),
                    "ghz": round((freq.max or freq.current) / 1000, 1) if freq else None},
            "ram": {"used_gb": round((vm.total - vm.available) / GIB, 1), "total_gb": round(vm.total / GIB, 1),
                    "percent": vm.percent},
            "gpu": gpu_stats(),
        }
        _cache = (time.time(), out)
        return out
