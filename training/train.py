"""Trains the shared-policy PPO traffic-signal agent. See docs/rl_design.md for the design.

Run with: uv run python training/train.py [--profile off_peak] [--total-timesteps 20000]
"""

import argparse
import sys
import time
from pathlib import Path

from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT))

from scenarios.config import load_scenario  # noqa: E402
from training.env import TrafficSignalVecEnv  # noqa: E402


class _ProgressCallback(BaseCallback):
    def __init__(self, print_every: int = 1000) -> None:
        super().__init__()
        self.print_every = print_every
        self._last_printed = 0

    def _on_step(self) -> bool:
        if self.num_timesteps - self._last_printed >= self.print_every:
            self._last_printed = self.num_timesteps
            elapsed = time.monotonic() - self.model._gridflow_start  # type: ignore[attr-defined]
            print(f"  {self.num_timesteps} timesteps, {elapsed:.0f}s elapsed", flush=True)
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, default=ROOT / "scenarios/midtown_east/scenario.yaml")
    parser.add_argument("--profile", default="off_peak")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--total-timesteps", type=int, default=20000)
    parser.add_argument("--decision-interval-s", type=float, default=10.0)
    parser.add_argument("--out", type=Path, default=ROOT / "training/models/ppo_off_peak.zip")
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    env = TrafficSignalVecEnv(
        scenario, args.profile, seed=args.seed, decision_interval_s=args.decision_interval_s,
    )
    print(f"Env ready: {env.num_envs} intersections, obs shape {env.observation_space.shape}, "
          f"action space {env.action_space}", flush=True)

    model = PPO("MlpPolicy", env, verbose=0, seed=args.seed, device="cpu")
    model._gridflow_start = time.monotonic()  # type: ignore[attr-defined]
    start = time.monotonic()
    try:
        model.learn(total_timesteps=args.total_timesteps, callback=_ProgressCallback())
    finally:
        env.close()
    elapsed = time.monotonic() - start

    args.out.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(args.out))
    print(f"Trained {model.num_timesteps} timesteps in {elapsed:.0f}s. Saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
