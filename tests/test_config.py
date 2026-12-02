import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
import yaml
from dotenv import load_dotenv

from scenarios.config import load_scenario, write_sumocfg, sumo_executable_name


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario_path(tmp_path: Path) -> Path:
    fixtures = ROOT / "scenarios" / "_m0_smoketest"
    for filename in ("net.net.xml", "routes.rou.xml"):
        shutil.copyfile(fixtures / filename, tmp_path / filename)
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump({
        "name": "test_scenario",
        "network": "net.net.xml",
        "step_length_s": 1.0,
        "demand_profiles": {
            "test_profile": {
                "route_file": "routes.rou.xml", "duration_s": 100, "warmup_s": 0
            }
        },
    }))
    return path


def test_load_and_run_scenario(scenario_path: Path, tmp_path: Path) -> None:
    scenario = load_scenario(scenario_path)
    assert scenario.name == "test_scenario"
    assert scenario.network == (tmp_path / "net.net.xml").resolve()
    assert scenario.step_length_s == 1.0
    assert list(scenario.demand_profiles) == ["test_profile"]
    profile = scenario.demand_profiles["test_profile"]
    assert profile.name == "test_profile"
    assert profile.route_file == (tmp_path / "routes.rou.xml").resolve()
    assert profile.duration_s == 100
    assert profile.warmup_s == 0

    output = tmp_path / "generated.sumocfg"
    assert write_sumocfg(scenario, "test_profile", output) == output
    load_dotenv(ROOT / ".env")
    binary = Path(os.environ["SUMO_BIN"]) / sumo_executable_name("sumo")
    result = subprocess.run(
        [str(binary), "-c", str(output)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("field,value,match", [
    ("network", "missing.net.xml", "network.*existing file"),
    ("step_length_s", 0, "step_length_s"),
    ("step_length_s", True, "step_length_s"),
    ("step_length_s", float("nan"), "step_length_s"),
    ("demand_profiles", {}, "non-empty"),
    ("demand_profiles", [], "mapping"),
    ("name", None, "name"),
])
def test_invalid_scenario(
    scenario_path: Path, field: str, value: Any, match: str
) -> None:
    data = yaml.safe_load(scenario_path.read_text())
    data[field] = value
    scenario_path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match=match):
        load_scenario(scenario_path)


@pytest.mark.parametrize("field", ["name", "network", "step_length_s", "demand_profiles"])
def test_missing_field(scenario_path: Path, field: str) -> None:
    data = yaml.safe_load(scenario_path.read_text())
    del data[field]
    scenario_path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match=field):
        load_scenario(scenario_path)


@pytest.mark.parametrize("field,value", [
    ("route_file", "missing.rou.xml"), ("duration_s", 0),
    ("duration_s", 1.5), ("warmup_s", -1), ("warmup_s", False),
])
def test_invalid_profile(scenario_path: Path, field: str, value: Any) -> None:
    data = yaml.safe_load(scenario_path.read_text())
    data["demand_profiles"]["test_profile"][field] = value
    scenario_path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match=field):
        load_scenario(scenario_path)


def test_unknown_profile(scenario_path: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown demand profile 'missing'"):
        write_sumocfg(load_scenario(scenario_path), "missing", tmp_path / "out.sumocfg")


def test_warmup_and_step_length(scenario_path: Path, tmp_path: Path) -> None:
    scenario = load_scenario(scenario_path)
    scenario.step_length_s = 0.5
    scenario.demand_profiles["test_profile"].warmup_s = 20
    output = write_sumocfg(scenario, "test_profile", tmp_path / "out.sumocfg")
    timing = ET.parse(output).getroot().find("time")
    assert timing is not None
    assert {node.tag: node.attrib["value"] for node in timing} == {
        "begin": "0", "end": "120", "step-length": "0.5"
    }


def test_cli(scenario_path: Path, tmp_path: Path) -> None:
    output = tmp_path / "cli.sumocfg"
    command = [sys.executable, "-m", "scenarios.config", "build-sumocfg", str(scenario_path)]
    result = subprocess.run(
        [*command, "test_profile", "--out", str(output)],
        capture_output=True, text=True, timeout=30, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(output)
    assert output.is_file()
    result = subprocess.run(
        [*command, "missing", "--out", str(output)],
        capture_output=True, text=True, timeout=30, cwd=ROOT,
    )
    assert result.returncode == 1
    assert "Unknown demand profile 'missing'" in result.stderr


def test_additional_files(scenario_path: Path, tmp_path: Path) -> None:
    assert load_scenario(scenario_path).additional_files == []
    output = write_sumocfg(load_scenario(scenario_path), "test_profile", tmp_path / "out.sumocfg")
    assert ET.parse(output).find("input/additional-files") is None
    paths = [tmp_path / "first.add.xml", tmp_path / "second.add.xml"]
    for path in paths:
        path.write_text("<additional/>")
    data = yaml.safe_load(scenario_path.read_text())
    data["additional_files"] = [path.name for path in paths]
    scenario_path.write_text(yaml.safe_dump(data))
    scenario = load_scenario(scenario_path)
    assert scenario.additional_files == [path.resolve() for path in paths]
    output = write_sumocfg(scenario, "test_profile", output)
    additional = ET.parse(output).find("input/additional-files")
    assert additional is not None
    assert additional.attrib["value"] == ",".join(str(path.resolve()) for path in paths)


@pytest.mark.parametrize("value", ["file.add.xml", None, ["missing.add.xml"], [False]])
def test_invalid_additional_files(scenario_path: Path, value: Any) -> None:
    data = yaml.safe_load(scenario_path.read_text())
    data["additional_files"] = value
    scenario_path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="additional_files"):
        load_scenario(scenario_path)
