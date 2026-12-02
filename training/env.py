import math
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Any

import gymnasium as gym
import numpy as np
from dotenv import load_dotenv
from stable_baselines3.common.vec_env import VecEnv
from stable_baselines3.common.vec_env.base_vec_env import VecEnvIndices, VecEnvStepReturn

from controllers.base import SafetyGate
from scenarios.config import ScenarioConfig, write_sumocfg, sumo_executable_name


def _traci() -> ModuleType:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise RuntimeError(
            "SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path."
        )
    tools = str(Path(sumo_home) / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    import traci

    return traci


class TrafficSignalVecEnv(VecEnv):
    """Shared-policy intersection slots stepping one SUMO simulation in lockstep."""

    def __init__(
        self, scenario: ScenarioConfig, profile_name: str, seed: int = 0,
        decision_interval_s: float = 10.0, sumo_binary: Path | None = None,
        reward_mode: str = "waiting",
    ) -> None:
        if not math.isfinite(decision_interval_s) or decision_interval_s <= 0:
            raise ValueError("decision_interval_s must be finite and positive")
        if reward_mode not in {"waiting", "pressure"}:
            raise ValueError("reward_mode must be waiting or pressure")
        self.reward_mode = reward_mode
        self.scenario = scenario
        self.profile_name = profile_name
        self.profile = scenario.demand_profiles[profile_name]
        self._seed = seed
        self.interval_steps = max(1, round(decision_interval_s / scenario.step_length_s))
        self.traci = _traci()
        if sumo_binary is None:
            sumo_bin = os.environ.get("SUMO_BIN")
            if not sumo_bin:
                raise RuntimeError("SUMO_BIN not set. Set it in the environment or repo .env.")
            sumo_binary = Path(sumo_bin) / sumo_executable_name("sumo")
        self.sumo_binary = sumo_binary
        self.safety_gate = SafetyGate()
        self.render_mode = None
        self._active = False
        self._temporary: TemporaryDirectory[str] | None = None
        self._actions: np.ndarray | None = None
        try:
            self._start()
            self.MAX_GREEN_PHASES = max(map(len, self.green_phases))
            self.MAX_LINKS = max(map(len, self.lanes))
            high = np.concatenate((np.full(self.MAX_LINKS, np.inf),
                                   np.ones(self.MAX_GREEN_PHASES + 1)))
            super().__init__(len(self.tls_ids), gym.spaces.Box(
                low=np.zeros_like(high), high=high, dtype=np.float32,
            ), gym.spaces.Discrete(self.MAX_GREEN_PHASES))
        except Exception:
            self.close()
            raise

    def _start(self) -> None:
        self.close()
        self._temporary = TemporaryDirectory(prefix="gridflow-rl-")
        try:
            config = write_sumocfg(self.scenario, self.profile_name,
                                   Path(self._temporary.name) / "run.sumocfg")
            self.traci.start([str(self.sumo_binary), "-c", str(config), "--seed", str(self._seed)])
            self._active = True
            self.tls_ids = list(self.traci.trafficlight.getIDList())
            if not self.tls_ids:
                raise ValueError("Network has no signalized intersections")
            self.phases: list[tuple[str, ...]] = []
            self.green_phases: list[list[int]] = []
            self.lanes: list[tuple[str, ...]] = []
            self.outgoing_lanes: list[tuple[str, ...]] = []
            light = self.traci.trafficlight
            for tls in self.tls_ids:
                logic = next(logic for logic in light.getAllProgramLogics(tls)
                             if logic.programID == light.getProgram(tls))
                phases = tuple(phase.state for phase in logic.phases)
                greens = [i for i, state in enumerate(phases)
                          if any(color in "Gg" for color in state) and "y" not in state.lower()]
                if not greens:
                    raise ValueError(f"Signal {tls} has no green phases")
                self.phases.append(phases)
                self.green_phases.append(greens)
                self.lanes.append(tuple(light.getControlledLanes(tls)))
                self.outgoing_lanes.append(tuple(sorted({
                    link[1] for links in light.getControlledLinks(tls) for link in links
                })))
            self._states = [light.getRedYellowGreenState(tls) for tls in self.tls_ids]
            now = float(self.traci.simulation.getTime())
            self._since = [now - light.getSpentDuration(tls) for tls in self.tls_ids]
            # SafetyGate isn't reset() yet here deliberately: its step() is a no-op with
            # no registered signals, so warmup runs the network's native program timing
            # freely (consistent with how FixedTimeController/ActuatedController's warmup
            # periods behave — they never touch SafetyGate at all). Taking SafetyGate
            # ownership before warmup would freeze every signal's phase duration
            # (SafetyGate._observe sets it to 1e9 on a green phase) for the whole warmup
            # period, forcing rotation only via max-green timeouts instead of each
            # intersection's real cycle — a materially different, and unfair, starting
            # point for comparison against the other controllers.
            while self.traci.simulation.getTime() < self.profile.warmup_s and not self._ended():
                self._advance()
            self.safety_gate.reset(self.tls_ids)
            self._states = [light.getRedYellowGreenState(tls) for tls in self.tls_ids]
            now = float(self.traci.simulation.getTime())
            self._since = [now - light.getSpentDuration(tls) for tls in self.tls_ids]
        except Exception:
            self.close()
            raise

    def _advance(self) -> float:
        previous = float(self.traci.simulation.getTime())
        self.traci.simulationStep()
        now = float(self.traci.simulation.getTime())
        self.safety_gate.step(now)
        self._update_states(now)
        return now - previous

    def _update_states(self, now: float) -> None:
        for i, tls in enumerate(self.tls_ids):
            state = self.traci.trafficlight.getRedYellowGreenState(tls)
            if state != self._states[i]:
                self._states[i], self._since[i] = state, now

    def _ended(self) -> bool:
        return (self.traci.simulation.getMinExpectedNumber() <= 0 or
                self.traci.simulation.getTime() >= self.profile.warmup_s + self.profile.duration_s)

    def _observations(self) -> np.ndarray:
        obs = np.zeros((len(self.tls_ids), self.MAX_LINKS + self.MAX_GREEN_PHASES + 1),
                       dtype=np.float32)
        now = float(self.traci.simulation.getTime())
        for i, lanes in enumerate(self.lanes):
            obs[i, :len(lanes)] = [self.traci.lane.getLastStepHaltingNumber(lane) for lane in lanes]
            state = self._states[i]
            for local, phase in enumerate(self.green_phases[i]):
                if self.phases[i][phase] == state:
                    obs[i, self.MAX_LINKS + local] = 1
                    break
            obs[i, -1] = np.clip((now - self._since[i]) / self.safety_gate.limits.max_green_s, 0, 1)
        return obs

    def reset(self) -> np.ndarray:
        self._actions = None
        if self._seeds[0] is not None:
            self._seed = int(self._seeds[0])
        self._start()
        self._reset_seeds()
        self._reset_options()
        self.reset_infos = [{} for _ in self.tls_ids]
        return self._observations()

    def action_masks(self) -> np.ndarray:
        """Valid local green-phase indices for every intersection slot."""
        return np.arange(self.MAX_GREEN_PHASES)[None, :] < np.array(
            [len(phases) for phases in self.green_phases]
        )[:, None]

    def step_async(self, actions: np.ndarray) -> None:
        array = np.asarray(actions)
        if array.shape != (self.num_envs,):
            raise ValueError("Expected one action per intersection")
        self._actions = array.astype(np.int64, copy=True)

    def step_wait(self) -> VecEnvStepReturn:
        if self._actions is None:
            raise RuntimeError("Call step_async before step_wait")
        actions, self._actions = self._actions, None
        now = float(self.traci.simulation.getTime())
        for i, tls in enumerate(self.tls_ids):
            # Policy indices enumerate only greens; SafetyGate requires full-program indices.
            # Modulo-alias preserved as the unmasked default (matches every model trained
            # before action masking existed -- changing this would silently invalidate
            # their learned action->phase mapping). Only correctly masked policies (which
            # never emit an out-of-range index) should rely on the alternative; see
            # controllers/rl.py / action_masks() for the real fix to the aliasing problem.
            target = self.green_phases[i][int(actions[i]) % len(self.green_phases[i])]
            self.safety_gate.request_phase_change(tls, target, now)
        self._update_states(now)
        rewards = np.zeros(self.num_envs, dtype=np.float32)
        for _ in range(self.interval_steps):
            if self._ended():
                break
            dt = self._advance()
            # Poll vehicles on unique incoming lanes each step; cap their current waiting
            # duration by dt to count only this interval, even when an old queue disperses.
            if self.reward_mode != "waiting":
                continue
            for i, lanes in enumerate(self.lanes):
                rewards[i] -= sum(
                    min(dt, max(0.0, self.traci.vehicle.getWaitingTime(vehicle)))
                    for lane in set(lanes)
                    for vehicle in self.traci.lane.getLastStepVehicleIDs(lane)
                )
        if self.reward_mode == "pressure":
            for i, lanes in enumerate(self.lanes):
                incoming = sum(self.traci.lane.getLastStepVehicleNumber(lane)
                               for lane in set(lanes))
                outgoing = sum(self.traci.lane.getLastStepVehicleNumber(lane)
                               for lane in self.outgoing_lanes[i])
                # Negative absolute pressure rewards balanced queues in either direction.
                rewards[i] = -abs(incoming - outgoing)
        obs = self._observations()
        done = self._ended()
        dones = np.full(self.num_envs, done, dtype=bool)
        infos: list[dict[str, Any]] = [{} for _ in self.tls_ids]
        if done:
            truncated = self.traci.simulation.getMinExpectedNumber() > 0
            for i, info in enumerate(infos):
                info["terminal_observation"] = obs[i].copy()
                info["TimeLimit.truncated"] = truncated
            obs = self.reset()
        return obs, rewards, dones, infos

    def close(self) -> None:
        if self._active:
            try:
                self.traci.close()
            finally:
                self._active = False
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
        self._actions = None

    def get_attr(self, attr_name: str, indices: VecEnvIndices = None) -> list[Any]:
        return [getattr(self, attr_name) for _ in self._get_indices(indices)]

    def set_attr(self, attr_name: str, value: Any, indices: VecEnvIndices = None) -> None:
        if list(self._get_indices(indices)):
            setattr(self, attr_name, value)

    def env_method(self, method_name: str, *method_args: Any,
                   indices: VecEnvIndices = None, **method_kwargs: Any) -> list[Any]:
        selected = list(self._get_indices(indices))
        if not selected:
            return []
        if method_name == "action_masks":
            masks = self.action_masks()
            return [masks[i] for i in selected]
        result = getattr(self, method_name)(*method_args, **method_kwargs)
        return [result for _ in selected]

    def env_is_wrapped(self, wrapper_class: type[gym.Wrapper],
                       indices: VecEnvIndices = None) -> list[bool]:
        return [False for _ in self._get_indices(indices)]
