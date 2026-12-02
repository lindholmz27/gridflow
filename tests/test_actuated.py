import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from controllers.actuated import ActuatedController
from controllers.base import Controller, _traci
from scenarios.build_actuated_programs import build_actuated_programs
from scenarios.config import sumo_executable_name


ROOT = Path(__file__).resolve().parents[1]
NETWORK = ROOT / "scenarios" / "midtown_east" / "network" / "net.net.xml"
SMOKETEST = ROOT / "scenarios" / "_m0_smoketest" / "net.net.xml"


def test_no_traffic_lights(tmp_path: Path) -> None:
    assert not ET.parse(SMOKETEST).getroot().findall("tlLogic")
    output = tmp_path / "actuated.add.xml"
    assert build_actuated_programs(SMOKETEST, output) == []
    root = ET.parse(output).getroot()
    assert root.tag == "additional"
    assert len(root) == 0


def test_midtown_programs(tmp_path: Path) -> None:
    output = tmp_path / "actuated.add.xml"
    ids = build_actuated_programs(NETWORK, output)
    assert ids
    source = ET.parse(NETWORK).getroot().findall("tlLogic")
    generated = ET.parse(output).getroot().findall("tlLogic")
    assert ids == [logic.attrib["id"] for logic in source]
    assert len(generated) == len(source)
    for original, actuated in zip(source, generated, strict=True):
        assert actuated.attrib["id"] == original.attrib["id"]
        assert actuated.attrib["type"] == "actuated"
        assert actuated.attrib["programID"] == "actuated"
        old_phases = original.findall("phase")
        phases = actuated.findall("phase")
        assert len(phases) == len(old_phases)
        for old, phase in zip(old_phases, phases, strict=True):
            assert phase.attrib["state"] == old.attrib["state"]
            assert phase.attrib["duration"] == old.attrib["duration"]
            duration = float(old.attrib["duration"])
            min_dur, max_dur = float(phase.attrib["minDur"]), float(phase.attrib["maxDur"])
            assert min_dur <= max_dur, "minDur must never exceed maxDur"
            if any(color in "Gg" for color in old.attrib["state"]):
                assert min_dur == round(max(5, duration * 0.5))
                assert max_dur == max(min_dur, round(duration * 1.5))
            else:
                assert min_dur == duration
                assert max_dur == duration


@pytest.mark.parametrize("loaded", [True, False])
def test_actuated_controller(tmp_path: Path, loaded: bool) -> None:
    output = tmp_path / "actuated.add.xml"
    build_actuated_programs(NETWORK, output)
    traci = _traci()
    binary = Path(os.environ["SUMO_BIN"]) / sumo_executable_name("sumo")
    command = [str(binary), "-n", str(NETWORK), "--no-step-log", "true"]
    if loaded:
        command.extend(["--additional-files", str(output)])
    traci.start(command)
    try:
        ids = list(traci.trafficlight.getIDList())
        assert ids
        controller: Controller = ActuatedController()
        if not loaded:
            with pytest.raises(RuntimeError, match="no 'actuated' program.*additional"):
                controller.reset(ids)
            return
        for tls_id in ids:
            traci.trafficlight.setProgram(tls_id, "0")
        controller.reset(ids)
        assert all(traci.trafficlight.getProgram(tls_id) == "actuated" for tls_id in ids)
        for _ in range(20):
            traci.simulationStep()
            controller.step(float(traci.simulation.getTime()))
        assert all(traci.trafficlight.getProgram(tls_id) == "actuated" for tls_id in ids)
    finally:
        traci.close()


def test_cli(tmp_path: Path) -> None:
    output = tmp_path / "actuated.add.xml"
    result = subprocess.run(
        [sys.executable, "-m", "scenarios.build_actuated_programs",
         "--network", str(NETWORK), "--out", str(output)],
        capture_output=True, text=True, timeout=30, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert ET.parse(output).getroot().findall("tlLogic")
