import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np

from scenarios.config import DemandProfileConfig, ScenarioConfig
from training.env import TrafficSignalVecEnv

# Fractions of a demand profile's full vehicle rate used as curriculum stages, applied in
# increasing order. Shared by live training (dashboard/backend/training_stream.py, which
# advances stages on a time schedule so a demo has a predictable runtime) and offline
# training (training/train.py, which advances stages only once the policy's reward has
# plateaued at the current level -- see MasteryTracker).
CURRICULUM_DEMAND_FRACTIONS: tuple[float, ...] = (0.2, 0.4, 0.6, 0.8, 1.0)


def thin_route_file(source: Path, fraction: float, out_path: Path) -> None:
    """Keeps a deterministic, roughly-`fraction` share of a route file's <vehicle>
    elements, spread across the whole file via a rate accumulator rather than just a
    prefix, so the kept vehicles still span the full depart-time window.
    """
    root = ET.parse(source).getroot()
    kept = ET.Element(root.tag, root.attrib)
    carry = 0.0
    for child in root:
        if child.tag != "vehicle":
            kept.append(child)
            continue
        carry += fraction
        if carry >= 1.0:
            carry -= 1.0
            kept.append(child)
    ET.indent(kept)
    ET.ElementTree(kept).write(out_path, encoding="utf-8", xml_declaration=True)


def build_curriculum_stages(
    scenario: ScenarioConfig, profile_name: str, stage_dir: Path,
) -> list[tuple[float, str]]:
    """Registers one synthetic, thinned demand profile per fraction (below 1.0) directly
    into `scenario.demand_profiles` (in memory only -- never written back to
    scenario.yaml) and returns [(fraction, profile_name), ...] in increasing order. The
    1.0 stage reuses the original profile/route file exactly, rather than a redundant
    untouched copy.
    """
    base = scenario.demand_profiles[profile_name]
    stages: list[tuple[float, str]] = []
    for fraction in CURRICULUM_DEMAND_FRACTIONS:
        if fraction >= 1.0:
            stages.append((1.0, profile_name))
            continue
        stage_name = f"{profile_name}__curriculum_{int(fraction * 100)}"
        route_path = stage_dir / f"{stage_name}.rou.xml"
        thin_route_file(base.route_file, fraction, route_path)
        scenario.demand_profiles[stage_name] = DemandProfileConfig(
            stage_name, route_path, base.duration_s, base.warmup_s,
        )
        stages.append((fraction, stage_name))
    return stages


class MasteryTracker:
    """Decides when to advance to the next curriculum stage based on whether recent
    episode rewards AT THE CURRENT STAGE have stopped improving, rather than a fixed
    timestep schedule: hold demand constant until the policy has learned the current
    level, then add more. Comparing rewards is only meaningful within one stage (more
    traffic is inherently more negative reward, regardless of policy quality), so the
    tracking window resets on every advance.
    """

    def __init__(self, num_stages: int, min_episodes: int = 5, patience: int = 5) -> None:
        if num_stages < 1:
            raise ValueError("num_stages must be at least 1")
        if min_episodes < 1 or patience < 1:
            raise ValueError("min_episodes and patience must be at least 1")
        self.num_stages = num_stages
        self.min_episodes = min_episodes
        self.patience = patience
        self.stage_index = 0
        self.episodes_at_stage = 0
        self._best_reward = -math.inf
        self._episodes_since_best = 0

    @property
    def ready_to_advance(self) -> bool:
        return (
            self.stage_index < self.num_stages - 1
            and self.episodes_at_stage >= self.min_episodes
            and self._episodes_since_best >= self.patience
        )

    def record_episode(self, reward: float) -> bool:
        """Call once per completed episode with that episode's reward (mean across
        intersections if there are several, since they share one simulation). Returns
        True if this call advanced the stage, resetting the tracking window.
        """
        self.episodes_at_stage += 1
        if reward > self._best_reward:
            self._best_reward = reward
            self._episodes_since_best = 0
        else:
            self._episodes_since_best += 1
        if self.ready_to_advance:
            self.stage_index += 1
            self.episodes_at_stage = 0
            self._best_reward = -math.inf
            self._episodes_since_best = 0
            return True
        return False


class MasteryCurriculumVecEnv(TrafficSignalVecEnv):
    """Picks its demand stage from a MasteryTracker's current stage_index at every
    reset() -- including the one SB3 issues automatically at each episode boundary --
    rather than from training-progress fraction. Inherits action_masks() and accepts
    reward_mode through kwargs, including across stage resets.
    """

    def __init__(
        self, scenario: ScenarioConfig, stages: list[tuple[float, str]],
        tracker: MasteryTracker, **kwargs: Any,
    ) -> None:
        if len(stages) != tracker.num_stages:
            raise ValueError("stages and tracker must have the same number of stages")
        self._stages = stages
        self._tracker = tracker
        self.demand_fraction, initial_profile = stages[0]
        super().__init__(scenario, initial_profile, **kwargs)

    def reset(self) -> np.ndarray:
        self.demand_fraction, self.profile_name = self._stages[self._tracker.stage_index]
        self.profile = self.scenario.demand_profiles[self.profile_name]
        return super().reset()
