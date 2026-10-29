import math
import shutil
from pathlib import Path

import pytest
import yaml

from benchmark.harness import run_benchmark
from benchmark.metrics import RunMetrics
from scenarios.config import load_scenario


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario_path(tmp_path: Path) -> Path:
    fixtures = ROOT / "scenarios" / "_m0_smoketest"
    for filename in ("net.net.xml", "routes.rou.xml"):
        shutil.copyfile(fixtures / filename, tmp_path / filename)
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump({
        "name": "test_scenario",
        "network": "net.net.xml",
        "step_length_s": 1.0,
        "demand_profiles": {
            "test_profile": {
                "route_file": "routes.rou.xml", "duration_s": 100, "warmup_s": 0
            }
        },
    }))
    return path


def test_native_benchmark(scenario_path: Path) -> None:
    metrics = run_benchmark(
        load_scenario(scenario_path), "test_profile", seed=0, controller=None
    )
    assert isinstance(metrics, RunMetrics)
    assert metrics.seed == 0
    assert metrics.throughput_vehicles == 1
    assert metrics.avg_travel_time_s > 0
    for value in vars(metrics).values():
        assert math.isfinite(value)
        assert value >= 0


def test_warmup_excludes_entire_run(scenario_path: Path) -> None:
    scenario = load_scenario(scenario_path)
    scenario.demand_profiles["test_profile"].warmup_s = 100
    metrics = run_benchmark(scenario, "test_profile", seed=0, controller=None)
    assert metrics == RunMetrics(0.0, 0.0, 0.0, 0, 0.0, 0)
