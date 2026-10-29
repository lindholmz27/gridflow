import queue
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.vec_env import VecMonitor

from benchmark.recorder import _vehicle_state
from scenarios.config import DemandProfileConfig, ScenarioConfig, load_scenario
from training.env import TrafficSignalVecEnv

# Live training ramps demand up over the course of a run -- a short demo should visibly
# start light and get busier, not throw full rush-hour volume at an undertrained policy
# from step one. Fractions of the base profile's full vehicle count, reached in equal
# slices of training progress (see _select_stage).
CURRICULUM_DEMAND_FRACTIONS: tuple[float, ...] = (0.2, 0.4, 0.6, 0.8, 1.0)


def _thin_route_file(source: Path, fraction: float, out_path: Path) -> None:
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


def _build_curriculum_stages(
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
        _thin_route_file(base.route_file, fraction, route_path)
        scenario.demand_profiles[stage_name] = DemandProfileConfig(
            stage_name, route_path, base.duration_s, base.warmup_s,
        )
        stages.append((fraction, stage_name))
    return stages


def _select_stage(progress_fraction: float, stages: list[tuple[float, str]]) -> tuple[float, str]:
    index = min(len(stages) - 1, int(progress_fraction * len(stages)))
    return stages[index]


def _latest_model_path(models_dir: Path, profile_name: str) -> Path:
    """The one stable, overwritten-in-place checkpoint each profile's live sessions
    continue from -- distinct from the timestamped history saved on every run's
    completion, which is never overwritten.
    """
    return models_dir / f"live_latest_{profile_name}.zip"


class _Progress:
    def __init__(self) -> None:
        self.fraction = 0.0


class _CurriculumVecEnv(TrafficSignalVecEnv):
    """Picks a (possibly new, higher-demand) stage at every reset(), including the one
    SB3 issues automatically when an episode ends mid-training -- so a long enough run
    visibly ramps up traffic as it goes, using training progress measured at that exact
    moment (updated by _StreamCallback just before each step, so it's at most one
    decision interval stale relative to the model's own timestep counter).
    """

    def __init__(
        self, scenario: ScenarioConfig, stages: list[tuple[float, str]],
        progress: _Progress, **kwargs: Any,
    ) -> None:
        self._stages = stages
        self._progress = progress
        self.demand_fraction, initial_profile = stages[0]
        super().__init__(scenario, initial_profile, **kwargs)

    def reset(self) -> np.ndarray:
        self.demand_fraction, self.profile_name = _select_stage(self._progress.fraction, self._stages)
        self.profile = self.scenario.demand_profiles[self.profile_name]
        return super().reset()


class _StreamCallback(BaseCallback):
    def __init__(
        self, session: "LiveTrainingSession", env: _CurriculumVecEnv,
        progress: _Progress, total_timesteps: int, start_timesteps: int,
    ) -> None:
        super().__init__()
        self.session = session
        self.env = env
        self.progress = progress
        self.total_timesteps = total_timesteps
        self.start_timesteps = start_timesteps
        self.episode_count = 0

    def _on_step(self) -> bool:
        # num_timesteps is the model's lifetime count once a resumed checkpoint is
        # loaded (reset_num_timesteps=False in _run() keeps it), but the curriculum
        # ramp and progress bar are about THIS session's own budget -- subtract off
        # where this session started before dividing.
        session_timesteps = self.model.num_timesteps - self.start_timesteps
        self.progress.fraction = min(1.0, session_timesteps / self.total_timesteps)
        traci = self.env.traci
        vehicle_ids = traci.vehicle.getIDList()
        vehicles: list[list[str | float]] = []
        waiting_total = 0.0
        for vehicle_id in vehicle_ids:
            x, y = traci.vehicle.getPosition(vehicle_id)
            speed = float(traci.vehicle.getSpeed(vehicle_id))
            waiting_total += float(traci.vehicle.getWaitingTime(vehicle_id))
            vehicles.append([
                vehicle_id, float(x), float(y), float(traci.vehicle.getAngle(vehicle_id)),
                speed, _vehicle_state(speed, traci.vehicle.getAllowedSpeed(vehicle_id) or 1.0),
            ])
        # All sub-envs share one simulation and finish together (training/env.py's
        # step_wait() sets the same `done` for every one), so VecMonitor tags every
        # info dict with "episode" on the same step -- count that as ONE episode, not
        # one per intersection, or this would overcount by num_envs each time.
        if any("episode" in info for info in self.locals["infos"]):
            self.episode_count += 1
        episodes = self.model.ep_info_buffer
        # Step rewards remain responsive between completed episodes; episode rewards use SB3's window.
        episode_mean = float(np.mean([info["r"] for info in episodes])) if episodes else None
        vehicle_count = len(vehicle_ids)
        message = {
            "type": "frame", "t": float(traci.simulation.getTime()),
            "vehicles": vehicles,
            "signals": [[tls, traci.trafficlight.getRedYellowGreenState(tls)]
                        for tls in self.env.tls_ids],
            "timesteps": int(self.model.num_timesteps),
            "step_reward_mean": float(np.mean(self.locals["rewards"])),
            "episode_reward_mean": episode_mean, "episode_count": self.episode_count,
            "vehicle_count": vehicle_count,
            # The efficiency tracker: total time vehicles spend waiting at red lights
            # right now, relative to how many are on the road -- a plain, client-facing
            # number (lower is better) distinct from the signed, summed-per-decision RL
            # reward above.
            "waiting_time_per_vehicle": waiting_total / vehicle_count if vehicle_count else 0.0,
            "demand_fraction": self.env.demand_fraction,
            "resumed_from_timesteps": self.start_timesteps,
        }
        self.session._frame(message)
        return not self.session._stop.is_set()


class LiveTrainingSession:
    def __init__(
        self, scenario_path: Path, profile_name: str, total_timesteps: int,
        decision_interval_s: float = 10.0, seed: int = 0, resume: bool = True,
        models_dir: Path | None = None,
    ) -> None:
        self.scenario_path = scenario_path
        self.profile_name = profile_name
        self.total_timesteps = total_timesteps
        self.decision_interval_s = decision_interval_s
        self.seed = seed
        self.resume = resume
        self.models_dir = models_dir or Path(__file__).resolve().parents[2] / "training" / "models"
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()
        self._status: dict[str, Any] = {
            "running": False, "timesteps": 0, "episode_reward_mean": None, "episode_count": 0,
            "vehicle_count": 0, "waiting_time_per_vehicle": 0.0,
            "demand_fraction": CURRICULUM_DEMAND_FRACTIONS[0], "resumed_from_timesteps": 0,
        }

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                raise RuntimeError("Session has already started")
            self._status["running"] = True
            self._thread = threading.Thread(target=self._run, name="gridflow-training", daemon=True)
            try:
                self._thread.start()
            except Exception:
                self._status["running"] = False
                raise

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        with self._lock:
            q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=128)
            self._subscribers.add(q)
            return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    @property
    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._status.copy()

    def _broadcast(self, message: dict[str, Any]) -> None:
        # One lock serializes joins and broadcasts; drop oldest on overflow, retaining terminal messages.
        with self._lock:
            for q in self._subscribers:
                try:
                    q.put_nowait(message.copy())
                except queue.Full:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                    q.put_nowait(message.copy())

    def _frame(self, message: dict[str, Any]) -> None:
        with self._lock:
            self._status.update({key: message[key] for key in (
                "timesteps", "episode_reward_mean", "episode_count",
                "vehicle_count", "waiting_time_per_vehicle", "demand_fraction",
                "resumed_from_timesteps",
            )})
            self._broadcast(message)

    def _run(self) -> None:
        env: _CurriculumVecEnv | None = None
        curriculum_dir: TemporaryDirectory[str] | None = None
        terminal: dict[str, Any]
        try:
            scenario = load_scenario(self.scenario_path)
            curriculum_dir = TemporaryDirectory(prefix="gridflow-curriculum-")
            stages = _build_curriculum_stages(scenario, self.profile_name, Path(curriculum_dir.name))
            progress = _Progress()
            env = _CurriculumVecEnv(
                scenario, stages, progress, seed=self.seed,
                decision_interval_s=self.decision_interval_s,
            )
            monitored = VecMonitor(env)
            latest_path = _latest_model_path(self.models_dir, self.profile_name)
            model = None
            if self.resume and latest_path.is_file():
                try:
                    model = PPO.load(latest_path, env=monitored, device="cpu")
                except Exception:
                    # A stale or incompatible checkpoint (e.g. from a changed network)
                    # shouldn't sink a live demo -- fall back to a fresh policy.
                    model = None
            if model is None:
                model = PPO("MlpPolicy", monitored, n_steps=8, batch_size=26,
                            seed=self.seed, device="cpu")
            start_timesteps = model.num_timesteps
            model.learn(
                total_timesteps=self.total_timesteps, reset_num_timesteps=False,
                callback=_StreamCallback(self, env, progress, self.total_timesteps, start_timesteps),
            )
            self.models_dir.mkdir(parents=True, exist_ok=True)
            path = self.models_dir / f"live_{time.time_ns()}.zip"
            model.save(path)
            model.save(latest_path)
            terminal = {"type": "done", "model_path": str(path)}
        except Exception as exc:
            terminal = {"type": "error", "message": str(exc)}
        finally:
            if env is not None:
                try:
                    env.close()
                except Exception as exc:
                    terminal = {"type": "error", "message": str(exc)}
            if curriculum_dir is not None:
                curriculum_dir.cleanup()
            with self._lock:
                self._status["running"] = False
                self._broadcast(terminal)
