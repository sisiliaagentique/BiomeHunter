"""Low-frequency process counters and optional device-wide NVIDIA utilization."""
import os
import shutil
import subprocess
import threading
import time


class Telemetry:
    def __init__(self):
        self.lock = threading.Lock()
        self.previous = (time.monotonic(), time.process_time())
        self.gpu_path = shutil.which("nvidia-smi")
        self.last_gpu = 0
        self.cpu = None
        self.gpu = None

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            elapsed = now-self.previous[0]
            if elapsed >= 1:
                cpu = time.process_time()
                self.cpu = round(100*(cpu-self.previous[1])/elapsed/(os.cpu_count() or 1), 1)
                self.previous = (now, cpu)
            if self.gpu_path and now-self.last_gpu > 10:
                self.last_gpu = now
                try:
                    output = subprocess.check_output([self.gpu_path, "--query-gpu=utilization.gpu",
                                                      "--format=csv,noheader,nounits", "--id=0"],
                                                     timeout=1, text=True, stderr=subprocess.DEVNULL,
                                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self.gpu = int(output.strip())
                except (OSError, ValueError, subprocess.SubprocessError):
                    self.gpu = None
            return dict(cpu_percent=self.cpu, device_gpu_percent=self.gpu)
