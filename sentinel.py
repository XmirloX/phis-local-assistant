"""Low-cost background anomaly watcher; it only queues concise spoken diagnoses."""
from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable

import psutil

import config


class Sentinel:
    def __init__(self, notify: Callable[[str], None]) -> None:
        self.notify = notify
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def _vram() -> tuple[int, int, str] | None:
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used,memory.total,name", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=3, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            first = result.stdout.strip().splitlines()[0].split(",", 2)
            return int(first[0].strip()), int(first[1].strip()), first[2].strip()
        except Exception:
            return None

    @staticmethod
    def _high_memory_process() -> tuple[str, int, float] | None:
        threshold = config.SENTINEL_PROCESS_RAM_GB * 1024**3
        candidate = None
        for proc in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                rss = proc.info["memory_info"].rss
                if rss >= threshold and (candidate is None or rss > candidate[2]):
                    candidate = (proc.info["name"] or "processo", proc.info["pid"], rss)
            except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
                continue
        if candidate:
            return candidate[0], candidate[1], candidate[2] / 1024**3
        return None

    def start(self) -> None:
        if not config.SENTINEL_ENABLED or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="phis-sentinel", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        counts: dict[str, int] = {}
        last_notice: dict[str, float] = {}
        while not self._stop.wait(config.SENTINEL_INTERVAL_SECONDS):
            findings: list[tuple[str, str]] = []
            try:
                ram = psutil.virtual_memory()
                if ram.percent >= config.SENTINEL_RAM_THRESHOLD_PERCENT:
                    findings.append(("ram", f"RAM {ram.percent:.0f}%: pressione memoria; "
                                     f"processi principali: {self._top_processes()}"))
                gpu = self._vram()
                if gpu:
                    used, total, name = gpu
                    percent = 100 * used / max(total, 1)
                    if percent >= config.SENTINEL_VRAM_THRESHOLD_PERCENT:
                        findings.append(("vram", f"VRAM {percent:.0f}% su {name} ({used}/{total} MB); "
                                         "possibile contesa GPU o modello residente"))
                process = self._high_memory_process()
                if process:
                    findings.append(("process", f"{process[0]} (PID {process[1]}) usa {process[2]:.1f} GiB RAM"))
            except Exception:
                continue

            active = {key for key, _detail in findings}
            for key in list(counts):
                if key not in active:
                    counts[key] = 0
            for key, detail in findings:
                counts[key] = counts.get(key, 0) + 1
                cooldown_done = time.monotonic() - last_notice.get(key, 0) >= config.SENTINEL_COOLDOWN_SECONDS
                if counts[key] >= config.SENTINEL_CONSECUTIVE_SAMPLES and cooldown_done:
                    self.notify(f"Root cause probabile: {detail}.")
                    last_notice[key] = time.monotonic()

    @staticmethod
    def _top_processes() -> str:
        entries = []
        for proc in psutil.process_iter(["name", "pid", "memory_info"]):
            try:
                entries.append((proc.info["memory_info"].rss, proc.info["name"], proc.info["pid"]))
            except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
                pass
        entries.sort(reverse=True)
        return ", ".join(f"{name} PID {pid} {rss / 1024**3:.1f} GiB" for rss, name, pid in entries[:3]) or "nessun dato"

