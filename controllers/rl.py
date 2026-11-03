"""Wraps a trained PPO policy as a Controller for benchmark.harness.run_benchmark.

Mirrors training.env.TrafficSignalVecEnv's observation encoding and action mapping
exactly (padded halting-vehicle counts per link, one-hot current green phase, normalized
time-in-phase; green-phase-local action index mapped to the real phase index) -- training
and evaluation must see the same observation space or the policy's learned behavior
doesn't transfer. See docs/rl_design.md.
"""

import numpy as np
from stable_baselines3 import PPO

from controllers.base import SafetyGate, _traci


def _green(state: str) -> bool:
    return any(color in "Gg" for color in state) and "y" not in state.lower()


class RLController:
    def __init__(
        self, model_path: str, decision_interval_s: float = 10.0,
        safety_gate: SafetyGate | None = None, algo: str = "ppo",
    ) -> None:
        if algo not in {"ppo", "maskable_ppo"}:
            raise ValueError("algo must be ppo or maskable_ppo")
        self.algo = algo
        if algo == "maskable_ppo":
            from sb3_contrib import MaskablePPO

            self.model = MaskablePPO.load(model_path)
        else:
            self.model = PPO.load(model_path)
        self.decision_interval_s = decision_interval_s
        self.safety_gate = safety_gate or SafetyGate()

    def reset(self, tls_ids: list[str]) -> None:
        traci = _traci()
        light = traci.trafficlight
        self.tls_ids = tls_ids
        self.phases: list[tuple[str, ...]] = []
        self.green_phases: list[list[int]] = []
        self.lanes: list[tuple[str, ...]] = []
        for tls in tls_ids:
            logic = next(logic for logic in light.getAllProgramLogics(tls)
                         if logic.programID == light.getProgram(tls))
            phases = tuple(phase.state for phase in logic.phases)
            greens = [i for i, state in enumerate(phases) if _green(state)]
            if not greens:
                raise ValueError(f"Signal {tls} has no green phases")
            self.phases.append(phases)
            self.green_phases.append(greens)
            self.lanes.append(tuple(light.getControlledLanes(tls)))
        self.max_green_phases = max(map(len, self.green_phases))
        self.max_links = max(map(len, self.lanes))
        self.safety_gate.reset(tls_ids)
        self._states = [light.getRedYellowGreenState(tls) for tls in tls_ids]
        now = float(traci.simulation.getTime())
        self._since = [now - light.getSpentDuration(tls) for tls in tls_ids]
        self._last_decision = now

    def _update_states(self, now: float) -> None:
        light = _traci().trafficlight
        for i, tls in enumerate(self.tls_ids):
            state = light.getRedYellowGreenState(tls)
            if state != self._states[i]:
                self._states[i], self._since[i] = state, now

    def _observations(self, now: float) -> np.ndarray:
        traci = _traci()
        obs = np.zeros(
            (len(self.tls_ids), self.max_links + self.max_green_phases + 1), dtype=np.float32
        )
        for i, lanes in enumerate(self.lanes):
            obs[i, :len(lanes)] = [traci.lane.getLastStepHaltingNumber(lane) for lane in lanes]
            state = self._states[i]
            for local, phase in enumerate(self.green_phases[i]):
                if self.phases[i][phase] == state:
                    obs[i, self.max_links + local] = 1
                    break
            obs[i, -1] = np.clip(
                (now - self._since[i]) / self.safety_gate.limits.max_green_s, 0, 1
            )
        return obs

    def _action_masks(self) -> np.ndarray:
        return np.arange(self.max_green_phases)[None, :] < np.array(
            [len(phases) for phases in self.green_phases]
        )[:, None]

    def step(self, sim_time: float) -> None:
        self.safety_gate.step(sim_time)
        self._update_states(sim_time)
        if sim_time - self._last_decision < self.decision_interval_s:
            return
        self._last_decision = sim_time
        obs = self._observations(sim_time)
        if self.algo == "maskable_ppo":
            actions, _ = self.model.predict(
                obs, action_masks=self._action_masks(), deterministic=True
            )
        else:
            actions, _ = self.model.predict(obs, deterministic=True)
        for i, tls in enumerate(self.tls_ids):
            # Matches training/env.py's step_wait decode exactly: masked policies never
            # emit an out-of-range index, so this only ever aliases for the unmasked
            # "ppo" case, consistent with how every such model was actually trained.
            target = self.green_phases[i][int(actions[i]) % len(self.green_phases[i])]
            self.safety_gate.request_phase_change(tls, target, sim_time)
