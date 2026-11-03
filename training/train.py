"""Trains the shared-policy PPO traffic-signal agent. See docs/rl_design.md for the design.

Run with: uv run python training/train.py [--profile off_peak] [--total-timesteps 20000]
"""

import argparse
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.vec_env import VecMonitor

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT))

from scenarios.config import load_scenario  # noqa: E402
from training.curriculum import MasteryCurriculumVecEnv, MasteryTracker, build_curriculum_stages  # noqa: E402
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


class _CurriculumCallback(BaseCallback):
    """Feeds each completed episode's reward into the MasteryTracker and logs stage
    advances. Episodes end for every sub-env on the same step (one shared simulation --
    see training/env.py), so this uses the mean reward across all of them as the
    system-wide signal for "has this demand level been learned," rather than any single
    intersection's reward.
    """

    def __init__(self, tracker: MasteryTracker, stages: list[tuple[float, str]]) -> None:
        super().__init__()
        self.tracker = tracker
        self.stages = stages
        self.episode_count = 0

    def _on_step(self) -> bool:
        episode_rewards = [info["episode"]["r"] for info in self.locals["infos"] if "episode" in info]
        if episode_rewards:
            self.episode_count += 1
            advanced = self.tracker.record_episode(float(np.mean(episode_rewards)))
            if advanced:
                fraction, name = self.stages[self.tracker.stage_index]
                print(
                    f"  curriculum: advancing to stage {self.tracker.stage_index + 1}/"
                    f"{self.tracker.num_stages} ({fraction:.0%} demand, '{name}') "
                    f"after {self.episode_count} episodes total", flush=True,
                )
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, default=ROOT / "scenarios/midtown_east/scenario.yaml")
    parser.add_argument("--profile", default="off_peak")
    parser.add_argument("--algo", choices=("ppo", "maskable_ppo"), default="ppo")
    parser.add_argument("--reward", choices=("waiting", "pressure"), default="waiting")
    parser.add_argument("--learning-rate", type=float, default=3e-4)
    parser.add_argument("--n-steps", type=int, default=2048)
    parser.add_argument("--net-arch", type=lambda value: [int(width) for width in value.split(",")],
                        default="64,64")
    parser.add_argument("--ent-coef", type=float, default=0.0)
    parser.add_argument("--gamma", type=float, default=0.99)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--total-timesteps", type=int, default=20000)
    parser.add_argument("--decision-interval-s", type=float, default=10.0)
    parser.add_argument("--out", type=Path, default=ROOT / "training/models/ppo_off_peak.zip")
    parser.add_argument(
        "--resume", type=Path, default=None,
        help="Load an existing model checkpoint and continue training it instead of "
             "starting fresh. --total-timesteps is additional steps on top of what the "
             "checkpoint already has, not a new total.",
    )
    parser.add_argument(
        "--curriculum", action=argparse.BooleanOptionalAction, default=True,
        help="Hold demand at a low level until reward plateaus, then raise it, instead of "
             "training at the profile's full demand from step one (default: on).",
    )
    parser.add_argument("--curriculum-min-episodes", type=int, default=5,
                         help="Minimum episodes at a stage before it can advance.")
    parser.add_argument("--curriculum-patience", type=int, default=5,
                         help="Episodes without a new best reward before a stage is considered learned.")
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    curriculum_dir: TemporaryDirectory[str] | None = None
    callbacks: list[BaseCallback] = [_ProgressCallback()]
    if args.curriculum:
        curriculum_dir = TemporaryDirectory(prefix="gridflow-curriculum-")
        stages = build_curriculum_stages(scenario, args.profile, Path(curriculum_dir.name))
        tracker = MasteryTracker(
            num_stages=len(stages), min_episodes=args.curriculum_min_episodes,
            patience=args.curriculum_patience,
        )
        env = MasteryCurriculumVecEnv(
            scenario, stages, tracker, seed=args.seed, decision_interval_s=args.decision_interval_s,
            reward_mode=args.reward,
        )
        callbacks.append(_CurriculumCallback(tracker, stages))
        print(f"Curriculum: {len(stages)} stages {[f for f, _ in stages]}, "
              f"min_episodes={args.curriculum_min_episodes}, patience={args.curriculum_patience}",
              flush=True)
    else:
        env = TrafficSignalVecEnv(
            scenario, args.profile, seed=args.seed, decision_interval_s=args.decision_interval_s,
            reward_mode=args.reward,
        )
    print(f"Env ready: {env.num_envs} intersections, obs shape {env.observation_space.shape}, "
          f"action space {env.action_space}", flush=True)
    # VecMonitor is what actually tags each info dict with "episode" when one ends --
    # without it _CurriculumCallback never sees a completed episode and the tracker
    # would silently sit at stage 0 forever.
    monitored = VecMonitor(env)

    algorithm = PPO
    if args.algo == "maskable_ppo":
        from sb3_contrib import MaskablePPO

        algorithm = MaskablePPO
    hyperparameters = dict(learning_rate=args.learning_rate, n_steps=args.n_steps,
                           policy_kwargs=dict(net_arch=args.net_arch),
                           ent_coef=args.ent_coef, gamma=args.gamma)
    print(f"Algorithm: {args.algo}, reward: {args.reward}, hyperparameters: {hyperparameters}",
          flush=True)
    if args.resume is not None:
        model = algorithm.load(str(args.resume), env=monitored, device="cpu")
        print(f"Resumed from {args.resume} at {model.num_timesteps} timesteps.", flush=True)
    else:
        model = algorithm("MlpPolicy", monitored, verbose=0, seed=args.seed, device="cpu",
                          **hyperparameters)
    model._gridflow_start = time.monotonic()  # type: ignore[attr-defined]
    start = time.monotonic()
    try:
        model.learn(
            total_timesteps=args.total_timesteps, callback=callbacks,
            reset_num_timesteps=args.resume is None,
        )
    finally:
        env.close()
        if curriculum_dir is not None:
            curriculum_dir.cleanup()
    elapsed = time.monotonic() - start

    args.out.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(args.out))
    print(f"Trained {model.num_timesteps} timesteps in {elapsed:.0f}s. Saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
