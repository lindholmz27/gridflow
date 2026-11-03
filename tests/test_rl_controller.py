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


@pytest.mark.slow
def test_rl_controller_maskable_ppo_runs_real_benchmark(tmp_path: Path) -> None:
    """A maskable-PPO checkpoint must drive the benchmark harness through RLController's
    real action-masking path (not just the plain-PPO path test_rl_controller_runs_real_
    benchmark already covers), proving get_action_masks's env_method integration and
    controllers/rl.py's algo="maskable_ppo" branch both work end-to-end, not just in
    isolation.
    """
    from sb3_contrib import MaskablePPO
    from stable_baselines3.common.vec_env import VecMonitor

    from training.env import TrafficSignalVecEnv

    scenario = load_scenario(ROOT / "scenarios/midtown_east/scenario.yaml")
    env = TrafficSignalVecEnv(scenario, "off_peak")
    try:
        model = MaskablePPO("MlpPolicy", VecMonitor(env), n_steps=8, batch_size=8,
                            policy_kwargs={"net_arch": [16]}, device="cpu", seed=0)
        model.learn(total_timesteps=208)
    finally:
        env.close()
    model_path = tmp_path / "maskable_smoke.zip"
    model.save(str(model_path))

    metrics = run_benchmark(
        scenario, "off_peak", seed=0,
        controller=RLController(str(model_path), algo="maskable_ppo"),
    )
    assert isinstance(metrics, RunMetrics)
    assert metrics.throughput_vehicles > 0
    assert metrics.avg_travel_time_s > 0


def test_rl_controller_rejects_unknown_algo() -> None:
    with pytest.raises(ValueError):
        RLController(str(MODEL_PATH), algo="dqn")
