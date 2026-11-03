import csv
import shutil
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

import pytest
import yaml

from benchmark import harness
from benchmark.metrics import RunMetrics
from benchmark.report import (
    AggregatedMetrics,
    _parse_controller_spec,
    run_multi_seed,
    write_comparison_charts,
    write_results_table,
    write_summary,
)
from scenarios.config import ScenarioConfig, load_scenario


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario(tmp_path: Path) -> ScenarioConfig:
    fixtures = Path(__file__).resolve().parents[1] / "scenarios" / "_m0_smoketest"
    for filename in ("net.net.xml", "routes.rou.xml"):
        shutil.copyfile(fixtures / filename, tmp_path / filename)
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump({
        "name": "test_scenario",
        "network": "net.net.xml",
        "step_length_s": 1.0,
        "demand_profiles": {
            "test_profile": {
                "route_file": "routes.rou.xml", "duration_s": 100, "warmup_s": 0,
            },
        },
    }), encoding="utf-8")
    return load_scenario(path)


@pytest.mark.slow
def test_native_report(scenario: ScenarioConfig, tmp_path: Path) -> None:
    result = run_multi_seed(scenario, "test_profile", [0, 1, 2], lambda: None, "native")
    assert isinstance(result, AggregatedMetrics)
    assert result.controller_name == "native"
    assert result.profile_name == "test_profile"
    assert result.n_seeds == 3
    expected = {field.name for field in fields(RunMetrics)} - {"seed"}
    assert set(result.mean) == set(result.std) == expected
    assert result.mean["avg_travel_time_s"] > 0
    assert result.mean["throughput_vehicles"] == 1.0
    assert all(value >= 0 for value in result.std.values())

    table = tmp_path / "reports" / "results.csv"
    write_results_table([result], table)
    assert table.is_file()
    with table.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert len(rows) == 2
    row = dict(zip(rows[0], rows[1], strict=True))
    assert row["controller_name"] == "native"
    assert row["profile_name"] == "test_profile"
    assert int(row["n_seeds"]) == 3
    assert float(row["mean_avg_travel_time_s"]) == result.mean["avg_travel_time_s"]
    assert float(row["std_avg_travel_time_s"]) == result.std["avg_travel_time_s"]
    assert float(row["mean_throughput_vehicles"]) == 1.0

    charts = write_comparison_charts([result], tmp_path / "charts")
    assert len(charts) == 5
    assert {path.stem for path in charts} == expected
    for path in charts:
        assert path.is_file()
        assert path.stat().st_size > 1024
        assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    summary = tmp_path / "summaries" / "summary.txt"
    write_summary([result], summary)
    text = summary.read_text(encoding="utf-8")
    assert text.strip()
    assert "native" in text
    assert "test_profile" in text
    assert "best" not in text


def test_aggregation_and_fresh_controllers(
    scenario: ScenarioConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Controller:
        def reset(self, tls_ids: list[str]) -> None:
            pass

        def step(self, sim_time: float) -> None:
            pass

    calls: list[tuple[int, harness.Controller | None]] = []

    def fake_run(
        scenario: ScenarioConfig,
        profile_name: str,
        seed: int,
        controller: harness.Controller | None = None,
        sumo_binary: Path | None = None,
    ) -> RunMetrics:
        calls.append((seed, controller))
        return RunMetrics(float(seed), float(seed * 2), float(seed * 3), seed * 4, float(seed * 5), seed)

    monkeypatch.setattr(harness, "run_benchmark", fake_run)
    result = run_multi_seed(scenario, "test_profile", [1, 3], Controller, "test")
    assert [seed for seed, _ in calls] == [1, 3]
    assert calls[0][1] is not calls[1][1]
    assert list(result.mean.values()) == [2, 4, 6, 8, 10]
    assert list(result.std.values()) == [1, 2, 3, 4, 5]
    with pytest.raises(ValueError, match="At least one seed"):
        run_multi_seed(scenario, "test_profile", [], Controller, "test")


def test_run_failure_propagates(scenario: ScenarioConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    seeds: list[int] = []

    def failing_run(
        scenario: ScenarioConfig,
        profile_name: str,
        seed: int,
        controller: harness.Controller | None = None,
        sumo_binary: Path | None = None,
    ) -> RunMetrics:
        seeds.append(seed)
        raise RuntimeError("simulation failed")

    monkeypatch.setattr(harness, "run_benchmark", failing_run)
    with pytest.raises(RuntimeError, match="simulation failed"):
        run_multi_seed(scenario, "test_profile", [0, 1], lambda: None, "native")
    assert seeds == [0]


def test_comparison_summary(tmp_path: Path) -> None:
    names = [field.name for field in fields(RunMetrics) if field.name != "seed"]
    results = [
        AggregatedMetrics("baseline", "rush", 3, dict.fromkeys(names, 100.0), dict.fromkeys(names, 5.0)),
        AggregatedMetrics("adaptive", "rush", 3, dict.fromkeys(names, 98.0), dict.fromkeys(names, 5.0)),
        AggregatedMetrics("baseline", "off_peak", 3, dict.fromkeys(names, 0.0), dict.fromkeys(names, 0.0)),
        AggregatedMetrics("adaptive", "off_peak", 3, dict.fromkeys(names, 1.0), dict.fromkeys(names, 0.0)),
    ]
    path = tmp_path / "summary.txt"
    write_summary(results, path)
    text = path.read_text(encoding="utf-8")
    assert "adaptive had the best mean average travel time" in text
    assert "baseline had the best mean throughput" in text
    assert "2.0% lower than baseline" in text
    assert "difference might not be meaningful" in text
    assert "percentage undefined against zero" in text
    assert "Profile off_peak" in text
    charts = write_comparison_charts(results, tmp_path / "comparison")
    assert len(charts) == 5
    assert all(path.stat().st_size > 1024 for path in charts)


@pytest.mark.parametrize("name", ["none", "fixed_time", "actuated"])
def test_parse_baseline(name: str) -> None:
    from controllers.actuated import ActuatedController
    from controllers.fixed_time import FixedTimeController

    display_name, factory = _parse_controller_spec(name)
    assert display_name == name
    if name == "none":
        assert factory() is None
    else:
        expected = FixedTimeController if name == "fixed_time" else ActuatedController
        assert isinstance(factory(), expected)
        assert factory() is not factory()


@pytest.mark.parametrize(("spec", "expected", "expected_algo"), [
    ("rl:training/models/policy.zip", "policy", "ppo"),
    ("rl:training/models/policy.zip:rl_v1", "rl_v1", "ppo"),
    ("rl:training/models/policy.zip:rl_v1:maskable_ppo", "rl_v1", "maskable_ppo"),
])
def test_parse_rl(
    spec: str, expected: str, expected_algo: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import controllers.rl

    calls: list[tuple[str, str]] = []

    class Controller:
        def __init__(self, model_path: str, algo: str = "ppo") -> None:
            calls.append((model_path, algo))

    monkeypatch.setattr(controllers.rl, "RLController", Controller)
    name, factory = _parse_controller_spec(spec)
    assert name == expected
    assert calls == []
    assert factory() is not factory()
    assert calls == [("training/models/policy.zip", expected_algo)] * 2


@pytest.mark.parametrize(("spec", "message"), [
    ("unknown", "Unknown controller type: 'unknown'"),
    ("rl", "RL controller spec must be"),
    ("rl:", "RL controller spec must be"),
    ("rl:policy.zip:", "RL controller spec must be"),
    ("rl:policy.zip:name:extra", "RL controller algo must be"),
    ("rl:policy.zip:name:maskable_ppo:extra", "RL controller spec must be"),
])
def test_parse_invalid_controller(spec: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _parse_controller_spec(spec)


@pytest.mark.slow
def test_compare_cli(scenario: ScenarioConfig, tmp_path: Path) -> None:
    out_dir = tmp_path / "comparison"
    result = subprocess.run([
        sys.executable, "-m", "benchmark.report", "compare",
        "--scenario", str(tmp_path / "scenario.yaml"), "--profile", "test_profile",
        "--seeds", "0,1", "--controller", "none", "--controller", "fixed_time",
        "--out-dir", str(out_dir),
    ], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    with (out_dir / "results.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["controller_name"] for row in rows] == ["none", "fixed_time"]
    assert all(row["profile_name"] == "test_profile" and row["n_seeds"] == "2" for row in rows)
    assert len(list(out_dir.rglob("results.csv"))) == 1
    assert len(list(out_dir.glob("*.png"))) == 5
    summary = (out_dir / "summary.txt").read_text(encoding="utf-8")
    assert "none" in summary and "fixed_time" in summary


@pytest.mark.parametrize(("specs", "name"), [
    (["none", "none"], "none"),
    (["rl:first/policy.zip", "rl:second/policy.zip"], "policy"),
    (["fixed_time", "rl:policy.zip:fixed_time"], "fixed_time"),
])
def test_compare_duplicate_names(tmp_path: Path, specs: list[str], name: str) -> None:
    arguments = [argument for spec in specs for argument in ("--controller", spec)]
    result = subprocess.run([
        sys.executable, "-m", "benchmark.report", "compare",
        "--scenario", str(tmp_path / "missing.yaml"), "--profile", "test_profile",
        "--seeds", "0", "--out-dir", str(tmp_path / "report"), *arguments,
    ], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    assert f"error: Duplicate controller display name: {name!r}" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "report").exists()


@pytest.mark.parametrize(("arguments", "message"), [
    (["--controller", "rl"], "--model-path is required with --controller rl"),
    (["--controller", "none", "--model-path", "policy.zip"], "--model-path requires --controller rl"),
])
def test_run_model_path_arguments(tmp_path: Path, arguments: list[str], message: str) -> None:
    result = subprocess.run([
        sys.executable, "-m", "benchmark.report", "run",
        "--scenario", str(tmp_path / "missing.yaml"), "--profile", "test_profile",
        "--seeds", "0", "--out-dir", str(tmp_path / "report"), *arguments,
    ], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    assert f"error: {message}" in result.stderr
    assert "Traceback" not in result.stderr


def test_run_missing_model(scenario: ScenarioConfig, tmp_path: Path) -> None:
    model_path = tmp_path / "missing.zip"
    result = subprocess.run([
        sys.executable, "-m", "benchmark.report", "run",
        "--scenario", str(tmp_path / "scenario.yaml"), "--profile", "test_profile",
        "--seeds", "0", "--controller", "rl", "--model-path", str(model_path),
        "--out-dir", str(tmp_path / "report"),
    ], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert "FileNotFoundError" in result.stderr
    assert str(model_path) in result.stderr
    assert not (tmp_path / "report").exists()
