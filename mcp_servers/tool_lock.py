"""One tool at a time for this Windows session, across all server processes (AI clients and the panel in AutoCAD).

Most tools send several requests to AutoCAD. Without this lock, another process could switch the project or the drawing
between two of them. Windows releases the mutex if a process ends while it holds it.
"""

from __future__ import annotations

import ctypes
from contextlib import contextmanager
from ctypes import wintypes
from typing import Iterator

NAME = "Local\\agy-autocad-tools"
WAIT_OBJECT_0, WAIT_ABANDONED, WAIT_TIMEOUT = 0x0, 0x80, 0x102


class ToolBusy(RuntimeError):
    """Another process is running a tool."""


@contextmanager
def exclusive(wait_s: float = 10.0, name: str = NAME) -> Iterator[None]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        raise OSError(f"the tool lock could not be created (Windows error {ctypes.get_last_error()})")
    try:
        result = kernel32.WaitForSingleObject(handle, int(wait_s * 1000))
        if result == WAIT_TIMEOUT:
            raise ToolBusy("Another tool is running (from an AI client or the panel in AutoCAD). Nothing was done: wait until it has finished.")
        if result not in (WAIT_OBJECT_0, WAIT_ABANDONED):
            raise OSError(f"the tool lock failed (Windows error {ctypes.get_last_error()})")
        try:
            yield
        finally:
            kernel32.ReleaseMutex(handle)
    finally:
        kernel32.CloseHandle(handle)
