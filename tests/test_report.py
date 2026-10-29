import csv
import shutil
from dataclasses import fields
from pathlib import Path

import pytest
import yaml

from benchmark import harness
from benchmark.metrics import RunMetrics
from benchmark.report import (
    AggregatedMetrics,
    run_multi_seed,
    write_comparison_charts,
    write_results_table,
    write_summary,
)
from scenarios.config import ScenarioConfig, load_scenario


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
