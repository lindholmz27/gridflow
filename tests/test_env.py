import time
from pathlib import Path

import numpy as np
import pytest
import yaml
from stable_baselines3 import PPO

from scenarios.config import ScenarioConfig, load_scenario
from training.env import TrafficSignalVecEnv, _traci


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario(tmp_path: Path) -> ScenarioConfig:
    original = load_scenario(ROOT / "scenarios/midtown_east/scenario.yaml")
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump({
        "name": "rl_test", "network": str(original.network), "step_length_s": 1.0,
        "additional_files": [str(file) for file in original.additional_files],
        "demand_profiles": {"short": {
            "route_file": str(original.demand_profiles["am_rush"].route_file),
            "duration_s": 60, "warmup_s": 0,
        }},
    }))
    return load_scenario(path)


@pytest.fixture
def env(scenario: ScenarioConfig):
    instance = TrafficSignalVecEnv(scenario, "short")
    try:
        yield instance
    finally:
        instance.close()


def test_reset(env: TrafficSignalVecEnv) -> None:
    obs = env.reset()
    traci = _traci()
    assert env.num_envs == len(traci.trafficlight.getIDList()) == 30
    assert env.MAX_GREEN_PHASES == 4
    assert env.MAX_LINKS == 33
    assert obs.shape == (env.num_envs, env.MAX_LINKS + env.MAX_GREEN_PHASES + 1)
    assert np.isfinite(obs).all()
    assert all(env.observation_space.contains(row) for row in obs)
    for i, lanes in enumerate(env.lanes):
        assert np.array_equal(obs[i, :len(lanes)], [
            traci.lane.getLastStepHaltingNumber(lane) for lane in lanes
        ])
        assert not obs[i, len(lanes):env.MAX_LINKS].any()


def test_step(env: TrafficSignalVecEnv) -> None:
    env.reset()
    before = _traci().simulation.getTime()
    actions = np.random.default_rng(0).integers(env.MAX_GREEN_PHASES, size=env.num_envs)
    env.step_async(actions)
    obs, rewards, dones, infos = env.step_wait()
    assert obs.shape == (env.num_envs, *env.observation_space.shape)
    assert rewards.shape == dones.shape == (env.num_envs,)
    assert len(infos) == env.num_envs
    assert np.isfinite(obs).all() and np.isfinite(rewards).all()
    assert (rewards <= 0).all()
    assert not dones.any()
    assert _traci().simulation.getTime() - before == pytest.approx(10.0)


def test_episode_terminates(env: TrafficSignalVecEnv) -> None:
    env.reset()
    start = time.monotonic()
    for _ in range(7):
        obs, rewards, dones, infos = env.step(np.zeros(env.num_envs, dtype=int))
        if dones.all():
            break
    else:
        pytest.fail("Episode did not end within its configured duration")
    assert time.monotonic() - start < 60
    assert all("terminal_observation" in info for info in infos)
    assert _traci().simulation.getTime() == 0
    assert np.isfinite(obs).all() and (rewards <= 0).all()


def test_close_before_reset_and_twice(scenario: ScenarioConfig) -> None:
    env = TrafficSignalVecEnv(scenario, "short")
    env.close()
    env.close()
    env.reset()
    env.close()
    env.close()


def test_ppo_smoke(env: TrafficSignalVecEnv) -> None:
    model = PPO("MlpPolicy", env, n_steps=8, batch_size=26, n_epochs=1,
                policy_kwargs={"net_arch": [16]}, device="cpu", seed=0)
    model.learn(total_timesteps=208)
    assert model.num_timesteps >= 208
