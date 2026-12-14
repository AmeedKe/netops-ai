"""Windows Job Object owned by the API, with automatic cleanup on handle close."""

import ctypes as ct
import os
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from uuid import uuid4

_JOB_OBJECT_ASSIGN_PROCESS = 0x0001
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


class _BasicLimits(ct.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ct.c_int64),
        ("PerJobUserTimeLimit", ct.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ct.c_size_t),
        ("MaximumWorkingSetSize", ct.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ct.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ct.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ct.c_uint64 * 6),
        ("ProcessMemoryLimit", ct.c_size_t),
        ("JobMemoryLimit", ct.c_size_t),
        ("PeakProcessMemoryUsed", ct.c_size_t),
        ("PeakJobMemoryUsed", ct.c_size_t),
    ]


_kernel = ct.WinDLL("kernel32", use_last_error=True)
_kernel.CreateJobObjectW.argtypes = [ct.c_void_p, wintypes.LPCWSTR]
_kernel.CreateJobObjectW.restype = wintypes.HANDLE
_kernel.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel.OpenJobObjectW.restype = wintypes.HANDLE
_kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ct.c_int, ct.c_void_p, wintypes.DWORD]
_kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_kernel.GetCurrentProcess.restype = wintypes.HANDLE
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]


@contextmanager
def diagnostic_job() -> Iterator[str]:
    name = f"NetOpsAI-{uuid4().hex}"
    handle = _kernel.CreateJobObjectW(None, name)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _kernel.SetInformationJobObject(
            handle, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ct.byref(limits), ct.sizeof(limits)
        ):
            raise ct.WinError(ct.get_last_error())
        yield name
    finally:
        _kernel.CloseHandle(handle)


def join_diagnostic_job() -> None:
    # Join from the actual interpreter, even when a venv launcher started it.
    # Fail closed before any diagnostic can spawn a child outside the job.
    name = os.environ.pop("NETOPS_WORKER_JOB")
    handle = _kernel.OpenJobObjectW(_JOB_OBJECT_ASSIGN_PROCESS, False, name)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        if not _kernel.AssignProcessToJobObject(handle, _kernel.GetCurrentProcess()):
            raise ct.WinError(ct.get_last_error())
    finally:
        # Only the API retains a handle during the diagnostic.
        _kernel.CloseHandle(handle)
