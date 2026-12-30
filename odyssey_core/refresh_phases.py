"""Metrics only: optional timing of the phases of one derived-index refresh.

A caller sets ``REFRESH_PHASES`` to a list to collect ``(phase, start, duration)``; otherwise
``refresh_phase`` does nothing. A caller may also set ``REFRESH_RESOURCES`` to collect
``(phase, thread_cpu_seconds, major_faults, minor_faults)`` for the same phases, which tells
waiting (scheduling, swap-in, I/O) apart from computing. Phase names carry counts, never
paths or note content.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter, thread_time

try:  # POSIX only; elsewhere the CPU time remains and no faults are reported.
    import resource as _resource
except ImportError:  # pragma: no cover - not reachable on the Raspberry Pi runtime
    _resource = None  # type: ignore[assignment]

REFRESH_PHASES: ContextVar[list[tuple[str, float, float]] | None] = ContextVar(
    "refresh_phases", default=None
)
REFRESH_RESOURCES: ContextVar[list[tuple[str, float, int, int]] | None] = ContextVar(
    "refresh_resources", default=None
)


def thread_resources() -> tuple[float, int, int]:
    """Return this thread's CPU seconds and its major and minor page faults so far."""
    cpu = thread_time()
    thread_scope = getattr(_resource, "RUSAGE_THREAD", None)
    if _resource is None or thread_scope is None:
        return cpu, 0, 0
    try:
        usage = _resource.getrusage(thread_scope)
    except OSError:
        return cpu, 0, 0
    return cpu, usage.ru_majflt, usage.ru_minflt


@contextmanager
def refresh_phase(name: str) -> Iterator[None]:
    """Time one phase, and its thread CPU and page faults, when a caller collects them."""
    phases = REFRESH_PHASES.get()
    resources = REFRESH_RESOURCES.get()
    before = thread_resources() if resources is not None else None
    started = perf_counter()
    try:
        yield
    finally:
        if phases is not None:
            phases.append((name, started, perf_counter() - started))
        if resources is not None and before is not None:
            cpu, major, minor = thread_resources()
            resources.append((name, cpu - before[0], major - before[1], minor - before[2]))
