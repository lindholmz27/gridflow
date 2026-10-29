import csv
import logging
import os
import sys
from collections.abc import Generator
from contextlib import closing
from pathlib import Path
from types import ModuleType
from typing import Any, cast

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from benchmark.recorder import read_replay
from scenarios.config import load_scenario


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"
RECORDINGS_DIR = ROOT / "recordings"
RESULTS_DIR = ROOT / "docs" / "results"
FRONTEND_DIR = ROOT / "dashboard" / "frontend"
logger = logging.getLogger(__name__)
app = FastAPI(title="GridFlow replay API")


def _sumolib() -> ModuleType:
    load_dotenv(ROOT / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise RuntimeError(
            "SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path."
        )
    tools = str(Path(sumo_home) / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    import sumolib

    return sumolib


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


class LaneShape(BaseModel):
    id: str
    width: float
    shape: list[tuple[float, float]]


class EdgeShape(BaseModel):
    id: str
    name: str
    lanes: list[LaneShape]


class TlsPosition(BaseModel):
    id: str
    x: float
    y: float


class NetworkInfo(BaseModel):
    edges: list[EdgeShape]
    bounds: tuple[float, float, float, float]
    tls: list[TlsPosition]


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


@app.get("/api/scenarios/{name}/network", response_model=NetworkInfo)
def get_network(name: str) -> NetworkInfo:
    path = SCENARIOS_DIR / name / "scenario.yaml"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Scenario not found")
    scenario = load_scenario(path)
    net = _sumolib().net.readNet(str(scenario.network))
    edges = [
        EdgeShape(
            id=edge.getID(), name=edge.getName(),
            lanes=[
                LaneShape(
                    id=lane.getID(), width=float(lane.getWidth()),
                    shape=[(float(x), float(y)) for x, y in lane.getShape()],
                )
                for lane in edge.getLanes()
            ],
        )
        for edge in net.getEdges()
    ]
    tls: list[TlsPosition] = []
    for light in net.getTrafficLights():
        tls_id = light.getID()
        try:
            x, y = net.getNode(tls_id).getCoord()
        except KeyError:
            points = [
                point
                for connection in light.getConnections()
                for point in (connection[0].getShape()[-1], connection[1].getShape()[0])
            ]
            if not points:
                continue
            x = sum(point[0] for point in points) / len(points)
            y = sum(point[1] for point in points) / len(points)
        tls.append(TlsPosition(id=tls_id, x=float(x), y=float(y)))
    return NetworkInfo(edges=edges, bounds=net.getBoundary(), tls=tls)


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


if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
