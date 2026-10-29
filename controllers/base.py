import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Protocol

from dotenv import load_dotenv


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


@dataclass(frozen=True)
class SafetyLimits:
    min_green_s: float = 5.0
    max_green_s: float = 90.0
    yellow_s: float = 3.0
    all_red_s: float = 2.0

    def __post_init__(self) -> None:
        values = (self.min_green_s, self.max_green_s, self.yellow_s, self.all_red_s)
        if any(not math.isfinite(value) or value <= 0 for value in values):
            raise ValueError("Safety durations must be finite and positive.")
        if self.min_green_s > self.max_green_s:
            raise ValueError("Minimum green cannot exceed maximum green.")


class Controller(Protocol):
    """Reset before a run; step after each traci.simulationStep()."""

    def reset(self, tls_ids: list[str]) -> None: ...

    def step(self, sim_time: float) -> None: ...


@dataclass
class _Signal:
    program: str
    phases: tuple[str, ...]
    phase: int
    state: str
    since: float
    stage: str = "green"
    target: int | None = None


def _green(state: str) -> bool:
    return any(color in "Gg" for color in state) and "y" not in state.lower()


class SafetyGate:
    """Exclusive writer for registered signals; reset once, then step every sim step.

    step advances clearance stages and forces a different green at maximum green.
    If no different green exists, maximum green ends in a held all-red state.
    Native green switching is suspended while the gate owns a signal. Clearance
    durations round up to simulation steps; maximum green is checked each step.
    Calls must use live simulation time; reset before each new simulation.
    """

    def __init__(self, limits: SafetyLimits = SafetyLimits()) -> None:
        self.limits = limits
        self._signals: dict[str, _Signal] = {}

    def reset(self, tls_ids: list[str]) -> None:
        self._signals.clear()
        now = float(_traci().simulation.getTime())
        for tls_id in tls_ids:
            self._observe(tls_id, now)

    def _observe(self, tls_id: str, now: float) -> _Signal:
        light = _traci().trafficlight
        program = light.getProgram(tls_id)
        logic = next(
            logic for logic in light.getAllProgramLogics(tls_id)
            if logic.programID == program
        )
        state = light.getRedYellowGreenState(tls_id)
        signal = _Signal(program, tuple(phase.state for phase in logic.phases),
                         light.getPhase(tls_id), state,
                         now - light.getSpentDuration(tls_id))
        if _green(state):
            light.setPhaseDuration(tls_id, 1e9)
        else:
            signal.stage = "native"
        self._signals[tls_id] = signal
        return signal

    def _check_time(self, sim_time: float) -> None:
        if not math.isfinite(sim_time) or not math.isclose(
            sim_time, _traci().simulation.getTime(), abs_tol=1e-8, rel_tol=0
        ):
            raise ValueError("sim_time must equal the live SUMO simulation time.")

    def request_phase_change(self, tls_id: str, target_phase: int, sim_time: float) -> bool:
        """Accept a green target by starting clearance; step completes the change."""
        self._check_time(sim_time)
        signal = self._signals.get(tls_id) or self._observe(tls_id, sim_time)
        if not 0 <= target_phase < len(signal.phases):
            raise ValueError("Target phase index is out of range.")
        target = signal.phases[target_phase]
        if not _green(target):
            raise ValueError("Target must be a green phase without yellow signals.")
        if (signal.stage != "green" or target == signal.state
                or sim_time - signal.since < self.limits.min_green_s):
            return False
        self._begin_clearance(tls_id, signal, target_phase, sim_time)
        return True

    def _begin_clearance(
        self, tls_id: str, signal: _Signal, target: int | None, now: float
    ) -> None:
        # Conservatively clear every current G/g, including movements shared with
        # the target: G/g -> y, every other position -> r, then all positions -> r.
        # This avoids admitting any target movement before full clearance.
        yellow = "".join("y" if color in "Gg" else "r" for color in signal.state)
        _traci().trafficlight.setRedYellowGreenState(tls_id, yellow)
        signal.stage, signal.since, signal.target = "yellow", now, target

    def step(self, sim_time: float) -> None:
        self._check_time(sim_time)
        light = _traci().trafficlight
        for tls_id, signal in list(self._signals.items()):
            elapsed = sim_time - signal.since
            if signal.stage == "native":
                if _green(light.getRedYellowGreenState(tls_id)):
                    self._observe(tls_id, sim_time)
            elif signal.stage == "yellow" and elapsed >= self.limits.yellow_s:
                light.setRedYellowGreenState(tls_id, "r" * len(signal.state))
                signal.stage, signal.since = "red", sim_time
            elif signal.stage == "red" and elapsed >= self.limits.all_red_s:
                if signal.target is None:
                    signal.stage = "held_red"
                    continue
                light.setProgram(tls_id, signal.program)
                light.setPhase(tls_id, signal.target)
                light.setPhaseDuration(tls_id, 1e9)
                signal.phase = signal.target
                signal.state = signal.phases[signal.phase]
                signal.stage, signal.since, signal.target = "green", sim_time, None
            elif signal.stage == "green" and elapsed >= self.limits.max_green_s:
                indices = [(signal.phase + offset) % len(signal.phases)
                           for offset in range(1, len(signal.phases))]
                target = next(
                    (index for index in indices
                     if _green(signal.phases[index])
                     and signal.phases[index] != signal.state),
                    None,
                )
                self._begin_clearance(tls_id, signal, target, sim_time)
