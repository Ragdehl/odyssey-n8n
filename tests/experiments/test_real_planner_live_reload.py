"""Offline technical checks for the split physical-certification harness."""

from __future__ import annotations

from experiments.semantic_reference_lab.real_planner_live import _ResourceSampler, _snapshot_hashes


def test_snapshot_hashes_are_stable_and_cover_each_relative_path():
    values = {"people/alex.md": "synthetic note\n", "calendar/day.md": "another note\n"}

    hashes = _snapshot_hashes(values)

    assert hashes == _snapshot_hashes(dict(values))
    assert set(hashes) == set(values)
    assert len(set(hashes.values())) == len(values)


def test_resource_evidence_reports_phase_minima_and_swap_activity(tmp_path):
    sampler = _ResourceSampler(tmp_path)
    sampler.samples = [
        {
            "meminfo_kb": {"MemAvailable": 900_000, "SwapFree": 500},
            "process_memory": {"VmRSS": "1000 kB", "VmSwap": "200 kB"},
            "disk_available_bytes": 3_000,
            "boot_id": "synthetic-boot",
            "vmstat_pages": {"pswpin": 10, "pswpout": 20, "oom_kill": 1},
        },
        {
            "meminfo_kb": {"MemAvailable": 700_000, "SwapFree": 300},
            "process_memory": {"VmRSS": "1200 kB", "VmSwap": "400 kB"},
            "disk_available_bytes": 2_000,
            "boot_id": "synthetic-boot",
            "vmstat_pages": {"pswpin": 11, "pswpout": 23, "oom_kill": 1},
        },
    ]

    evidence = sampler.evidence()

    assert evidence["minimum_mem_available_kb"] == 700_000
    assert evidence["minimum_swap_free_kb"] == 300
    assert evidence["minimum_disk_available_bytes"] == 2_000
    assert evidence["maximum_process_swap_kb"] == 400
    assert evidence["swap_in_pages_delta"] == 1
    assert evidence["swap_out_pages_delta"] == 3
    assert evidence["oom_kill_delta"] == 0
    assert evidence["boot_id"] == "synthetic-boot"
