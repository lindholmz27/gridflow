import math
import queue
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.vec_env import VecMonitor

from benchmark.recorder import _vehicle_state
from scenarios.config import load_scenario
from training.live_demand import DemandDial, LiveDemandVecEnv


def _collect_vehicles(traci) -> list[list]:
    vehicles = []
    for vehicle_id in traci.vehicle.getIDList():
        x, y = traci.vehicle.getPosition(vehicle_id)
        speed = float(traci.vehicle.getSpeed(vehicle_id))
        vehicles.append([
            vehicle_id, float(x), float(y), float(traci.vehicle.getAngle(vehicle_id)),
            speed, _vehicle_state(speed, traci.vehicle.getAllowedSpeed(vehicle_id) or 1.0),
        ])
    return vehicles


def _latest_model_path(models_dir: Path, profile_name: str) -> Path:
    """The one stable, overwritten-in-place checkpoint each profile's live sessions
    continue from -- distinct from the timestamped history saved on every run's
    completion, which is never overwritten.
    """
    return models_dir / f"live_latest_{profile_name}.zip"


class _StreamCallback(BaseCallback):
    def __init__(
        self, session: "LiveTrainingSession", env: LiveDemandVecEnv,
        dial: DemandDial, total_timesteps: int, start_timesteps: int,
    ) -> None:
        super().__init__()
        self.session = session
        self.env = env
        self.dial = dial
        self.total_timesteps = total_timesteps
        self.start_timesteps = start_timesteps
        self.episode_count = 0

    def _on_step(self) -> bool:
        # num_timesteps is the model's lifetime count once a resumed checkpoint is
        # loaded (reset_num_timesteps=False in _run() keeps it), but the curriculum
        # ramp and progress bar are about THIS session's own budget -- subtract off
        # where this session started before dividing.
        session_timesteps = self.model.num_timesteps - self.start_timesteps
        with self.dial.lock:
            if not self.dial.manual:
                self.dial.fraction = 0.2 + 0.8 * min(1.0, session_timesteps / self.total_timesteps)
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
        self._dial = DemandDial()
        self._stop = threading.Event()
        self._last_visual_tick: float | None = None
        self._thread: threading.Thread | None = None
        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()
        self._status: dict[str, Any] = {
            "running": False, "timesteps": 0, "episode_reward_mean": None, "episode_count": 0,
            "vehicle_count": 0, "waiting_time_per_vehicle": 0.0,
            "demand_fraction": self._dial.fraction, "resumed_from_timesteps": 0,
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

    def set_demand(self, fraction: float) -> None:
        """Reject nonfinite fractions or values outside the inclusive range 0–2."""
        if not math.isfinite(fraction) or not 0.0 <= fraction <= 2.0:
            raise ValueError("fraction must be finite and between 0 and 2")
        with self._lock, self._dial.lock:
            if not self._status["running"]:
                raise RuntimeError("Training session is not running")
            self._dial.fraction = fraction
            self._dial.manual = True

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
            return {**self._status, "demand_fraction": self._dial.fraction}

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

    def _emit_tick(self, env) -> None:
        # PPO resets the environment before learning and at episode boundaries.
        # Warmup must run at full speed, not at the viewer's presentation pace.
        if env.traci.simulation.getTime() < env.profile.warmup_s:
            self._last_visual_tick = None
            return
        # Pace live training at 2 simulated seconds per wall-clock second.
        # Use a monotonic clock and never catch up in bursts after PPO updates.
        interval = env.scenario.step_length_s / 2.0
        now = time.monotonic()
        if self._last_visual_tick is not None:
            remaining = interval - (now - self._last_visual_tick)
            if remaining > 0:
                self._stop.wait(remaining)
        self._last_visual_tick = time.monotonic()
        message = {
            "type": "tick", "t": float(env.traci.simulation.getTime()),
            "vehicles": _collect_vehicles(env.traci),
            "signals": [[tls, env.traci.trafficlight.getRedYellowGreenState(tls)]
                        for tls in env.tls_ids],
        }
        self._broadcast(message)

    def _run(self) -> None:
        env: LiveDemandVecEnv | None = None
        terminal: dict[str, Any]
        try:
            scenario = load_scenario(self.scenario_path)
            # Smaller physical steps give the viewer 20 position updates/second
            # at 2x speed; decision intervals remain in simulation seconds.
            scenario.step_length_s = min(scenario.step_length_s, 0.1)
            env = LiveDemandVecEnv(
                scenario, self.profile_name, self._dial, seed=self.seed,
                decision_interval_s=self.decision_interval_s,
            )
            env.on_tick = lambda: self._emit_tick(env)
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
                callback=_StreamCallback(self, env, self._dial, self.total_timesteps, start_timesteps),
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
            with self._lock:
                self._status["running"] = False
                self._broadcast(terminal)
