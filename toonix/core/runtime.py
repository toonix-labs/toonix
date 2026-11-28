"""ONNX Runtime session factory with automatic NVIDIA GPU (CUDA) detection and CPU fallback,
plus performance profiles (CPU threads, spinning, process priority) and memory trimming.

TOONIX_DEVICE=auto (default) uses CUDA when onnxruntime-gpu and an NVIDIA driver are available,
TOONIX_DEVICE=cpu forces the CPU, TOONIX_DEVICE=cuda prefers the GPU (still falls back if it fails).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

log = logging.getLogger("toonix.runtime")
_lock = threading.Lock()
_preloaded = False
_cuda_broken = False  # set after a CUDA session fails once, so we stop retrying

PROFILES = ("eco", "balanced", "fast")
_LOGICAL_CPUS = max(1, os.cpu_count() or 1)


def profile_settings(profile: str) -> dict:
    """CPU threads and behaviour for each performance profile.

    eco      : about a quarter of the CPU, low process priority -> PC stays fully usable.
    balanced : ONNX Runtime default (one thread per physical core), normal priority.
    fast     : two AI passes run at the same time (measured +21% throughput on a 6-core CPU),
               small balloons are packed into one AI pass, threads stay hot. Uses all logical
               CPUs except two, so Windows always keeps headroom.
    """
    if profile == "eco":
        return {"threads": max(1, _LOGICAL_CPUS // 4), "spinning": False, "priority": "below_normal", "pack": False,
                "workers": 1}
    if profile == "fast":
        workers = 2 if _LOGICAL_CPUS >= 4 else 1
        threads = max(1, (_LOGICAL_CPUS - 2) // workers) if _LOGICAL_CPUS > 2 else 1
        return {"threads": threads, "spinning": True, "priority": "normal", "pack": True, "workers": workers}
    return {"threads": 0, "spinning": False, "priority": "normal", "pack": False, "workers": 1}


def requested_device() -> str:
    value = os.environ.get("TOONIX_DEVICE", "auto").strip().lower()
    return value if value in {"auto", "cpu", "cuda"} else "auto"


def _preload_cuda_dlls(ort) -> None:
    """onnxruntime-gpu >= 1.21 can load CUDA/cuDNN from the pip `nvidia-*` wheels."""
    global _preloaded
    if _preloaded:
        return
    _preloaded = True
    preload = getattr(ort, "preload_dlls", None)
    if callable(preload):
        try:
            preload()
        except Exception as exc:  # missing wheels: CUDA may still come from a system install
            log.debug("onnxruntime.preload_dlls() failed: %s", exc)


def cuda_available() -> bool:
    if requested_device() == "cpu" or _cuda_broken:
        return False
    try:
        import onnxruntime as ort
    except ImportError:
        return False
    return "CUDAExecutionProvider" in ort.get_available_providers()


def _session_options(ort, profile: str):
    settings = profile_settings(profile)
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    options.intra_op_num_threads = settings["threads"]
    options.inter_op_num_threads = 1
    # Spinning threads keep a core busy after each run; only worth it in fast mode.
    options.add_session_config_entry("session.intra_op.allow_spinning", "1" if settings["spinning"] else "0")
    return options


def create_session(model_path: Path | str, label: str, profile: str = "balanced"):
    """Return (session, providers_in_use). Tries CUDA first when allowed, then CPU."""
    global _cuda_broken
    import onnxruntime as ort

    options = _session_options(ort, profile)
    with _lock:
        if cuda_available():
            _preload_cuda_dlls(ort)
            try:
                session = ort.InferenceSession(
                    str(model_path), sess_options=options,
                    providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
                )
                in_use = session.get_providers()
                if "CUDAExecutionProvider" in in_use:
                    log.info("%s running on NVIDIA GPU (CUDA), profile=%s", label, profile)
                    return session, in_use
                log.warning("%s: CUDA provider did not initialise; using CPU", label)
            except Exception as exc:
                _cuda_broken = True
                log.warning("%s: GPU session failed (%s); falling back to CPU", label, exc)
        session = ort.InferenceSession(str(model_path), sess_options=options,
                                       providers=["CPUExecutionProvider"])
        threads = profile_settings(profile)["threads"] or "auto"
        log.info("%s running on CPU, profile=%s, threads=%s", label, profile, threads)
        return session, session.get_providers()


# ---- process priority & memory -------------------------------------------------------------
_PRIORITY_CLASSES = {"below_normal": 0x4000, "normal": 0x20}


def set_process_priority(level: str) -> None:
    """Windows only: lower the priority in eco mode so games/browsers stay smooth."""
    if sys.platform != "win32" or level not in _PRIORITY_CLASSES:
        return
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), _PRIORITY_CLASSES[level])
    except Exception as exc:  # never fail a cleanup because of priority
        log.debug("SetPriorityClass failed: %s", exc)


def trim_memory() -> None:
    """Give freed memory back to the OS (after models are unloaded)."""
    import gc
    gc.collect()
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32")
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.K32EmptyWorkingSet.argtypes = [wintypes.HANDLE]
            kernel32.K32EmptyWorkingSet(kernel32.GetCurrentProcess())
        except Exception as exc:
            log.debug("EmptyWorkingSet failed: %s", exc)


def process_memory_mb() -> float | None:
    """Current working set (RAM in use) of this process in MB."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            counters = Counters()
            counters.cb = ctypes.sizeof(Counters)
            if not kernel32.K32GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                return None
            return round(counters.WorkingSetSize / 1e6, 1)
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except Exception:
        return None
    return None


def describe() -> dict:
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
        version = ort.__version__
    except ImportError:
        providers, version = [], None
    return {
        "requested": requested_device(),
        "active": "cuda" if cuda_available() else "cpu",
        "onnxruntime": version,
        "providers": providers,
        "logical_cpus": _LOGICAL_CPUS,
        "profiles": {name: profile_settings(name) for name in PROFILES},
    }
