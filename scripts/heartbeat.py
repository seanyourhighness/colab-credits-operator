#!/usr/bin/env python3
"""Lightweight Google Colab VM heartbeat — inspects GPU, disk, Drive, and active jobs.

Designed to run via:
    colab exec -s <session_name> -f scripts/heartbeat.py

Optional environment variable (pass via `colab exec --env HEARTBEAT_LOG=/content/run.log`):
    HEARTBEAT_LOG   Path to a log file whose last 5 lines should be printed.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path


def _run(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT, timeout=15)
        return out.strip()
    except FileNotFoundError:
        return "unavailable"
    except subprocess.SubprocessError as exc:
        return f"error: {exc}"


def main() -> None:
    print("UTC:", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), flush=True)

    gpu = _run(
        [
            "nvidia-smi",
            "--query-gpu=name,utilization.gpu,memory.used,memory.total,power.draw",
            "--format=csv,noheader",
        ]
    )
    print("GPU:", gpu, flush=True)

    work_dir = Path("/content") if Path("/content").exists() else Path(".")
    print("DISK:", _run(["df", "-h", str(work_dir)]).splitlines()[-1], flush=True)

    drive_root = Path("/content/drive/MyDrive")
    drive_mounted = drive_root.exists()
    print(f"DRIVE_MOUNTED: {drive_mounted}", flush=True)
    if drive_mounted:
        print("DRIVE_DISK:", _run(["df", "-h", str(drive_root)]).splitlines()[-1], flush=True)

    procs = _run(["ps", "-eo", "pid,etime,pcpu,pmem,cmd", "--no-headers"])
    active = [
        line.strip()[:140]
        for line in procs.splitlines()
        if any(k in line for k in ("python", "train", "eval", "llama", "torchrun"))
        and not any(s in line for s in ("jupyter", "ipykernel", "colab", "heartbeat.py", "grep"))
    ]
    print(f"ACTIVE_JOBS ({len(active)}):", flush=True)
    for line in active[:8]:
        print(" ", line, flush=True)

    log_path = os.environ.get("HEARTBEAT_LOG", "").strip()
    if log_path:
        p = Path(log_path)
        if p.exists():
            lines = p.read_text(errors="replace").splitlines()
            print(f"LOG_TAIL ({log_path}):", flush=True)
            for line in lines[-5:]:
                print(" ", line[:200], flush=True)
        else:
            print(f"LOG_TAIL ({log_path}): not found", flush=True)


if __name__ == "__main__":
    main()
