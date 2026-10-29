import math
import shutil
import time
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


def test_stuck_vehicle_does_not_hang(tmp_path: Path) -> None:
    fixtures = ROOT / "scenarios" / "_m0_smoketest"
    shutil.copyfile(fixtures / "net.net.xml", tmp_path / "net.net.xml")
    (tmp_path / "routes.rou.xml").write_text(
        '<routes>'
        '<vType id="car" accel="2.6" decel="4.5" sigma="0.5" length="5" maxSpeed="15"/>'
        '<trip id="veh0" type="car" depart="0" from="A0A1" to="A1B1"/>'
        '<trip id="veh1" type="car" depart="10000" from="A0A1" to="A1B1"/>'
        '</routes>'
    )
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump({
        "name": "test_scenario",
        "network": "net.net.xml",
        "step_length_s": 1.0,
        "demand_profiles": {
            "test_profile": {"route_file": "routes.rou.xml", "duration_s": 60, "warmup_s": 0}
        },
    }))
    # veh0's trip takes ~32s to complete (per scripts/check_setup.py's smoke test on this
    # same fixture), so duration_s=60 gives it comfortable room to arrive. veh1 departs at
    # t=10000, far past max_time = warmup(0) + 2*duration_s(60) = 120.
    # Without a ceiling on the simulation loop, SUMO still reports veh1 as "expected"
    # (getMinExpectedNumber() > 0) the entire time, so this would otherwise run until
    # sim_time=10000+ instead of stopping at the ceiling.
    start = time.monotonic()
    metrics = run_benchmark(load_scenario(path), "test_profile", seed=0, controller=None)
    elapsed = time.monotonic() - start
    assert elapsed < 15.0
    assert metrics.throughput_vehicles == 1
