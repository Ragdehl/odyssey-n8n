"""Classify frozen experiment suites separately while keeping them in normal pytest runs."""

from __future__ import annotations

from pathlib import Path

import pytest

_EXPERIMENT_ROOTS = {Path("tests/benchmarks"), Path("tests/experiments")}
_CURRENT_PRODUCT_CONTRACTS = {
    Path("tests/benchmarks/test_planner_model_contract.py"),
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark experiment-owned suites by scope, not by whether individual tests fail."""
    root = Path(config.rootpath)
    for item in items:
        path = Path(str(item.path))
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        if (
            any(relative.is_relative_to(experiment_root) for experiment_root in _EXPERIMENT_ROOTS)
            and relative not in _CURRENT_PRODUCT_CONTRACTS
        ):
            item.add_marker(pytest.mark.historical_experiment)
