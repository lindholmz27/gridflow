import csv
import logging
from collections.abc import Generator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from benchmark.recorder import read_replay
from scenarios.config import load_scenario


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"
RECORDINGS_DIR = ROOT / "recordings"
RESULTS_DIR = ROOT / "docs" / "results"
logger = logging.getLogger(__name__)
app = FastAPI(title="GridFlow replay API")


class ProfileInfo(BaseModel):
    name: str
    duration_s: int
    warmup_s: int


class ScenarioInfo(BaseModel):
    name: str
    profiles: list[ProfileInfo]


class RecordingInfo(BaseModel):
    path: str
    scenario_name: str
    profile_name: str
    controller_name: str
    seed: int
    duration_s: float
    warmup_s: float


class ResultInfo(BaseModel):
    name: str
    summary: str
    rows: list[dict[str, str | float | int]]


@app.get("/api/scenarios", response_model=list[ScenarioInfo])
def list_scenarios() -> list[ScenarioInfo]:
    scenarios: list[ScenarioInfo] = []
    for path in sorted(SCENARIOS_DIR.glob("*/scenario.yaml")):
        if path.parent.name.startswith("_"):
            continue
        scenario = load_scenario(path)
        scenarios.append(ScenarioInfo(
            name=scenario.name,
            profiles=[ProfileInfo(
                name=profile.name, duration_s=profile.duration_s, warmup_s=profile.warmup_s
            ) for profile in scenario.demand_profiles.values()],
        ))
    return scenarios


@app.get("/api/recordings", response_model=list[RecordingInfo])
def list_recordings() -> list[RecordingInfo]:
    recordings: list[RecordingInfo] = []
    root = RECORDINGS_DIR.resolve()
    for path in sorted(RECORDINGS_DIR.rglob("*.jsonl.gz")):
        if not path.resolve().is_relative_to(root) or not path.is_file():
            continue
        try:
            header, steps = read_replay(path)
            with closing(cast(Generator[dict[str, Any], None, None], steps)):
                recording = RecordingInfo.model_validate({
                    **header, "path": path.relative_to(RECORDINGS_DIR).as_posix(),
                })
            recordings.append(recording)
        except (OSError, ValueError, EOFError, StopIteration, TypeError) as exc:
            logger.warning("Skipping invalid replay %s: %s", path, exc)
    return recordings


@app.get("/api/recordings/{path:path}")
def get_recording(path: str) -> FileResponse:
    root = RECORDINGS_DIR.resolve()
    try:
        resolved = (root / path).resolve()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid recording path") from exc
    if not resolved.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Recording path escapes recordings directory")
    if not resolved.is_file() or not resolved.name.endswith(".jsonl.gz"):
        raise HTTPException(status_code=404, detail="Recording not found")
    return FileResponse(resolved, media_type="application/gzip")


def _csv_value(key: str, value: str) -> str | float | int:
    if key in {"controller_name", "profile_name"}:
        return value
    if key == "n_seeds":
        return int(value)
    try:
        return float(value)
    except ValueError:
        return value


@app.get("/api/results", response_model=list[ResultInfo])
def list_results() -> list[ResultInfo]:
    results: list[ResultInfo] = []
    for table in sorted(RESULTS_DIR.glob("*/results.csv")):
        summary = table.parent / "summary.txt"
        if not table.is_file() or not summary.is_file():
            continue
        with table.open(newline="", encoding="utf-8") as stream:
            rows = [
                {key: _csv_value(key, value) for key, value in row.items()}
                for row in csv.DictReader(stream)
            ]
        results.append(ResultInfo(
            name=table.parent.name, summary=summary.read_text(encoding="utf-8"), rows=rows,
        ))
    return results
