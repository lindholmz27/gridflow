import os
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
import xml.etree.ElementTree as ET

import pytest

from controllers.base import Controller, SafetyGate, SafetyLimits, _traci
from controllers.fixed_time import FixedTimeController
from scenarios.config import sumo_executable_name


ROOT = Path(__file__).resolve().parents[1]
NETWORK = ROOT / "scenarios" / "midtown_east" / "network" / "net.net.xml"
ACTUATED_PROGRAMS = ROOT / "scenarios" / "midtown_east" / "network" / "actuated_programs.xml"


@pytest.fixture
def simulation() -> Iterator[ModuleType]:
    traci = _traci()
    binary = Path(os.environ["SUMO_BIN"]) / sumo_executable_name("sumo")
    traci.start([str(binary), "-n", str(NETWORK), "--no-step-log", "true"])
    try:
        assert traci.trafficlight.getIDList()
        yield traci
    finally:
        traci.close()


def green_pair(traci: ModuleType) -> tuple[str, int, int, tuple[str, ...]]:
    for tls_id in traci.trafficlight.getIDList():
        program = traci.trafficlight.getProgram(tls_id)
        logic = next(logic for logic in traci.trafficlight.getAllProgramLogics(tls_id)
                     if logic.programID == program)
        states = tuple(phase.state for phase in logic.phases)
        greens = [index for index, state in enumerate(states)
                  if any(color in "Gg" for color in state) and "y" not in state.lower()]
        for first in greens:
            for second in greens:
                if states[first] != states[second]:
                    traci.trafficlight.setPhase(tls_id, first)
                    return tls_id, first, second, states
    pytest.fail("Test network must have at least two different green phases.")


def advance(traci: ModuleType, gate: SafetyGate, seconds: int) -> None:
    for _ in range(seconds):
        traci.simulationStep()
        gate.step(float(traci.simulation.getTime()))


def test_smoketest_has_no_traffic_lights() -> None:
    root = ET.parse(ROOT / "scenarios" / "_m0_smoketest" / "net.net.xml").getroot()
    assert not root.findall("tlLogic")


def test_fixed_time_preserves_native_program(simulation: ModuleType) -> None:
    traci = simulation
    light = traci.trafficlight
    tls_id = light.getIDList()[0]
    program = light.getProgram(tls_id)
    logic = next(logic for logic in light.getAllProgramLogics(tls_id)
                 if logic.programID == program)
    controller: Controller = FixedTimeController()
    ids = list(light.getIDList())
    before = [(light.getProgram(tls), light.getPhase(tls), light.getNextSwitch(tls))
              for tls in ids]
    controller.reset(ids)
    assert before == [(light.getProgram(tls), light.getPhase(tls), light.getNextSwitch(tls))
                      for tls in ids]
    seen = {light.getPhase(tls_id)}
    for _ in range(int(sum(phase.duration for phase in logic.phases)) + 2):
        traci.simulationStep()
        expected = (light.getPhase(tls_id), light.getRedYellowGreenState(tls_id),
                    light.getNextSwitch(tls_id))
        controller.step(float(traci.simulation.getTime()))
        assert expected == (light.getPhase(tls_id), light.getRedYellowGreenState(tls_id),
                            light.getNextSwitch(tls_id))
        assert light.getProgram(tls_id) == program
        seen.add(light.getPhase(tls_id))
    assert len(seen) > 1


def test_fixed_time_forces_static_program_over_other_loaded_programs() -> None:
    # Regression: loading an additional program (e.g. an "actuated" one, alongside the
    # base static "0") makes SUMO activate whichever was loaded LAST by default — not
    # necessarily "0" — for every traffic light, regardless of which controller a
    # benchmark run intends to use. Confirmed against the real Midtown East network:
    # with actuated_programs.xml loaded, every tls defaults to "actuated" before any
    # controller.reset() runs at all. FixedTimeController must force "0" explicitly.
    assert ACTUATED_PROGRAMS.is_file(), "run scenarios.build_actuated_programs first"
    traci = _traci()
    binary = Path(os.environ["SUMO_BIN"]) / sumo_executable_name("sumo")
    traci.start([
        str(binary), "-n", str(NETWORK), "-a", str(ACTUATED_PROGRAMS), "--no-step-log", "true",
    ])
    try:
        light = traci.trafficlight
        ids = list(light.getIDList())
        assert all(light.getProgram(tls) == "actuated" for tls in ids), (
            "test assumption broken: SUMO no longer defaults to the last-loaded program"
        )
        FixedTimeController().reset(ids)
        assert all(light.getProgram(tls) == "0" for tls in ids)
    finally:
        traci.close()


def test_minimum_green_and_full_clearance(simulation: ModuleType) -> None:
    traci = simulation
    tls_id, first, target, states = green_pair(traci)
    gate = SafetyGate()
    gate.reset([tls_id])
    assert not gate.request_phase_change(tls_id, target, 0.0)
    advance(traci, gate, 4)
    assert not gate.request_phase_change(tls_id, target, 4.0)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == states[first]
    advance(traci, gate, 1)
    assert gate.request_phase_change(tls_id, target, 5.0)
    yellow = "".join("y" if color in "Gg" else "r" for color in states[first])
    assert "y" in yellow
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == yellow
    assert not gate.request_phase_change(tls_id, target, 5.0)
    advance(traci, gate, 2)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == yellow
    advance(traci, gate, 1)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == "r" * len(yellow)
    assert not gate.request_phase_change(tls_id, target, 8.0)
    advance(traci, gate, 1)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == "r" * len(yellow)
    advance(traci, gate, 1)
    assert traci.trafficlight.getPhase(tls_id) == target
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == states[target]
    assert not gate.request_phase_change(tls_id, first, 10.0)
    advance(traci, gate, 5)
    assert gate.request_phase_change(tls_id, first, 15.0)


def test_maximum_green_forces_clearance(simulation: ModuleType) -> None:
    traci = simulation
    tls_id, first, _, states = green_pair(traci)
    gate = SafetyGate(SafetyLimits(max_green_s=7.0))
    gate.reset([tls_id])
    advance(traci, gate, 6)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == states[first]
    advance(traci, gate, 1)
    assert "y" in traci.trafficlight.getRedYellowGreenState(tls_id)
    advance(traci, gate, 3)
    assert set(traci.trafficlight.getRedYellowGreenState(tls_id)) == {"r"}
    advance(traci, gate, 2)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) != states[first]
    assert any(color in "Gg" for color in traci.trafficlight.getRedYellowGreenState(tls_id))


def test_first_request_uses_sumo_elapsed_time(simulation: ModuleType) -> None:
    traci = simulation
    tls_id, _, target, _ = green_pair(traci)
    for _ in range(5):
        traci.simulationStep()
    gate = SafetyGate()
    assert gate.request_phase_change(tls_id, target, 5.0)
    assert "y" in traci.trafficlight.getRedYellowGreenState(tls_id)


def test_invalid_requests(simulation: ModuleType) -> None:
    traci = simulation
    tls_id, first, target, states = green_pair(traci)
    gate = SafetyGate()
    gate.reset([tls_id])
    assert not gate.request_phase_change(tls_id, first, 0.0)
    with pytest.raises(ValueError, match="live SUMO"):
        gate.request_phase_change(tls_id, target, 5.0)
    for invalid in (-1, len(states)):
        with pytest.raises(ValueError, match="out of range"):
            gate.request_phase_change(tls_id, invalid, 0.0)
    transition = next(index for index, state in enumerate(states) if "y" in state)
    with pytest.raises(ValueError, match="green phase"):
        gate.request_phase_change(tls_id, transition, 0.0)


@pytest.mark.parametrize("kwargs", [
    {"min_green_s": 0.0}, {"max_green_s": 4.0}, {"yellow_s": -1.0},
    {"all_red_s": float("nan")}, {"max_green_s": float("inf")},
])
def test_invalid_limits(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        SafetyLimits(**kwargs)


def test_single_green_fails_closed_at_maximum(simulation: ModuleType) -> None:
    traci = simulation
    light = traci.trafficlight
    for tls_id in light.getIDList():
        logic = next(logic for logic in light.getAllProgramLogics(tls_id)
                     if logic.programID == light.getProgram(tls_id))
        greens = [index for index, phase in enumerate(logic.phases)
                  if any(color in "Gg" for color in phase.state)
                  and "y" not in phase.state.lower()]
        if len(greens) == 1:
            break
    else:
        pytest.fail("Midtown East must include a single-green signal for this test.")
    light.setPhase(tls_id, greens[0])
    gate = SafetyGate(SafetyLimits(max_green_s=5.0))
    gate.reset([tls_id])
    advance(traci, gate, 5)
    assert "y" in light.getRedYellowGreenState(tls_id)
    advance(traci, gate, 3)
    assert set(light.getRedYellowGreenState(tls_id)) == {"r"}
    advance(traci, gate, 10)
    assert set(light.getRedYellowGreenState(tls_id)) == {"r"}


def test_late_step_preserves_full_all_red_clearance(simulation: ModuleType) -> None:
    traci = simulation
    tls_id, _, target, states = green_pair(traci)
    gate = SafetyGate()
    gate.reset([tls_id])
    advance(traci, gate, 5)
    assert gate.request_phase_change(tls_id, target, 5.0)
    traci.simulationStep(15.0)
    gate.step(15.0)
    assert set(traci.trafficlight.getRedYellowGreenState(tls_id)) == {"r"}
    advance(traci, gate, 1)
    assert set(traci.trafficlight.getRedYellowGreenState(tls_id)) == {"r"}
    advance(traci, gate, 1)
    assert traci.trafficlight.getRedYellowGreenState(tls_id) == states[target]
