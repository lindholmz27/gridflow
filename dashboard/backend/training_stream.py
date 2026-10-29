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
from training.env import TrafficSignalVecEnv


class _StreamCallback(BaseCallback):
    def __init__(self, session: "LiveTrainingSession", env: TrafficSignalVecEnv) -> None:
        super().__init__()
        self.session = session
        self.env = env
        self.episode_count = 0

    def _on_step(self) -> bool:
        traci = self.env.traci
        vehicles: list[list[str | float]] = []
        for vehicle_id in traci.vehicle.getIDList():
            x, y = traci.vehicle.getPosition(vehicle_id)
            speed = float(traci.vehicle.getSpeed(vehicle_id))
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
        message = {
            "type": "frame", "t": float(traci.simulation.getTime()),
            "vehicles": vehicles,
            "signals": [[tls, traci.trafficlight.getRedYellowGreenState(tls)]
                        for tls in self.env.tls_ids],
            "timesteps": int(self.model.num_timesteps),
            "step_reward_mean": float(np.mean(self.locals["rewards"])),
            "episode_reward_mean": episode_mean, "episode_count": self.episode_count,
        }
        self.session._frame(message)
        return not self.session._stop.is_set()


class LiveTrainingSession:
    def __init__(
        self, scenario_path: Path, profile_name: str, total_timesteps: int,
        decision_interval_s: float = 10.0, seed: int = 0,
    ) -> None:
        self.scenario_path = scenario_path
        self.profile_name = profile_name
        self.total_timesteps = total_timesteps
        self.decision_interval_s = decision_interval_s
        self.seed = seed
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()
        self._status: dict[str, Any] = {
            "running": False, "timesteps": 0, "episode_reward_mean": None, "episode_count": 0,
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
            )})
            self._broadcast(message)

    def _run(self) -> None:
        env: TrafficSignalVecEnv | None = None
        terminal: dict[str, Any]
        try:
            env = TrafficSignalVecEnv(
                load_scenario(self.scenario_path), self.profile_name, seed=self.seed,
                decision_interval_s=self.decision_interval_s,
            )
            monitored = VecMonitor(env)
            model = PPO("MlpPolicy", monitored, n_steps=8, batch_size=26,
                        seed=self.seed, device="cpu")
            model.learn(total_timesteps=self.total_timesteps, callback=_StreamCallback(self, env))
            path = Path(__file__).resolve().parents[2] / "training" / "models" / f"live_{time.time_ns()}.zip"
            path.parent.mkdir(parents=True, exist_ok=True)
            model.save(path)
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
