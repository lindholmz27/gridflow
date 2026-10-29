import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from benchmark.recorder import _vehicle_state, read_replay, record_run
from scenarios.config import load_scenario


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
    }), encoding="utf-8")
    return path


def test_record_run(scenario_path: Path, tmp_path: Path) -> None:
    path = tmp_path / "recordings" / "native.jsonl.gz"
    assert record_run(
        load_scenario(scenario_path), "test_profile", "native", path,
        seed=7, controller=None,
    ) == path
    assert path.is_file()
    assert path.stat().st_size > 100
    assert path.read_bytes()[:2] == b"\x1f\x8b"
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        assert json.loads(next(stream))["seed"] == 7
    header, steps = read_replay(path)
    assert header == {
        "scenario_name": "test_scenario", "profile_name": "test_profile",
        "controller_name": "native", "seed": 7, "step_length_s": 1.0,
        "warmup_s": 0.0, "duration_s": 100.0,
    }
    assert iter(steps) is steps
    frames = list(steps)
    assert frames
    assert any(frame["vehicles"] for frame in frames)
    assert [frame["t"] for frame in frames] == list(range(1, len(frames) + 1))
    for frame in frames:
        assert set(frame) == {"t", "vehicles", "signals"}
        for vehicle in frame["vehicles"]:
            assert len(vehicle) == 6
            assert vehicle[0] == "veh0"
            assert all(isinstance(value, (int, float)) for value in vehicle[1:5])
            assert vehicle[5] in {"moving", "slowing", "stopped"}
        for signal in frame["signals"]:
            assert len(signal) == 2
            assert all(isinstance(value, str) for value in signal)


def test_warmup_excludes_entire_run(scenario_path: Path, tmp_path: Path) -> None:
    scenario = load_scenario(scenario_path)
    scenario.demand_profiles["test_profile"].warmup_s = 100
    path = record_run(scenario, "test_profile", "none", tmp_path / "warmup.jsonl.gz")
    header, steps = read_replay(path)
    assert header["warmup_s"] == 100.0
    assert list(steps) == []
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        assert len(list(stream)) == 1


def test_cli(scenario_path: Path, tmp_path: Path) -> None:
    path = tmp_path / "cli.jsonl.gz"
    result = subprocess.run([
        sys.executable, "-m", "benchmark.recorder", "--scenario", str(scenario_path),
        "--profile", "test_profile", "--controller", "none", "--seed", "3",
        "--out", str(path),
    ], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert path.is_file()
    header, steps = read_replay(path)
    assert header["controller_name"] == "none"
    assert header["seed"] == 3
    assert list(steps)


@pytest.mark.parametrize(("speed", "maximum", "expected"), [
    (0.099, 10.0, "stopped"), (0.1, 10.0, "slowing"),
    (4.999, 10.0, "slowing"), (5.0, 10.0, "moving"),
])
def test_vehicle_state(speed: float, maximum: float, expected: str) -> None:
    assert _vehicle_state(speed, maximum) == expected
