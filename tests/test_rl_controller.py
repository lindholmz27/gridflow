from pathlib import Path

import pytest

from benchmark.harness import run_benchmark
from benchmark.metrics import RunMetrics
from controllers.rl import RLController
from scenarios.config import load_scenario


ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "training" / "models" / "ppo_off_peak.zip"


@pytest.mark.slow
@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="no trained model present")
def test_rl_controller_runs_real_benchmark() -> None:
    scenario = load_scenario(ROOT / "scenarios/midtown_east/scenario.yaml")
    metrics = run_benchmark(
        scenario, "off_peak", seed=0, controller=RLController(str(MODEL_PATH)),
    )
    assert isinstance(metrics, RunMetrics)
    assert metrics.throughput_vehicles > 0
    assert metrics.avg_travel_time_s > 0
