import gzip
import json
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import uvicorn
import yaml

from benchmark.recorder import record_run
from benchmark.report import METRIC_FIELDS
from dashboard.backend import main
from scenarios.config import load_scenario


ROOT = Path(__file__).resolve().parents[1]


class _LiveServer:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    def get(self, path: str) -> tuple[int, bytes, dict[str, str]]:
        try:
            with urlopen(Request(self.base_url + path)) as response:
                return response.status, response.read(), dict(response.headers)
        except HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers or {})

    def get_json(self, path: str) -> object:
        status, body, _ = self.get(path)
        assert status == 200, (status, body)
        return json.loads(body)


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_LiveServer]:
    recordings = tmp_path / "recordings"
    recordings.mkdir()
    monkeypatch.setattr(main, "RECORDINGS_DIR", recordings)
    config = uvicorn.Config(main.app, host="127.0.0.1", port=0, log_level="warning")
    uvicorn_server = uvicorn.Server(config)
    thread = threading.Thread(target=uvicorn_server.run, daemon=True)
    thread.start()
    while not uvicorn_server.started:
        pass
    port = uvicorn_server.servers[0].sockets[0].getsockname()[1]
    try:
        yield _LiveServer(f"http://127.0.0.1:{port}")
    finally:
        uvicorn_server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture
def recording(server: _LiveServer, tmp_path: Path) -> Path:
    fixtures = ROOT / "scenarios" / "_m0_smoketest"
    for filename in ("net.net.xml", "routes.rou.xml"):
        shutil.copyfile(fixtures / filename, tmp_path / filename)
    scenario_path = tmp_path / "scenario.yaml"
    scenario_path.write_text(yaml.safe_dump({
        "name": "test_scenario",
        "network": "net.net.xml",
        "step_length_s": 1.0,
        "demand_profiles": {
            "test_profile": {
                "route_file": "routes.rou.xml", "duration_s": 100, "warmup_s": 0,
            },
        },
    }), encoding="utf-8")
    return record_run(
        load_scenario(scenario_path), "test_profile", "native",
        main.RECORDINGS_DIR / "nested" / "native.jsonl.gz", seed=7,
    )


def test_scenarios(server: _LiveServer) -> None:
    scenarios = server.get_json("/api/scenarios")
    assert all(not item["name"].startswith("_") for item in scenarios)
    midtown = next(item for item in scenarios if item["name"] == "midtown_east")
    assert midtown["profiles"] == [
        {"name": "am_rush", "duration_s": 3600, "warmup_s": 900},
        {"name": "off_peak", "duration_s": 3600, "warmup_s": 900},
    ]


def test_network(server: _LiveServer) -> None:
    network = server.get_json("/api/scenarios/midtown_east/network")
    assert len(network["edges"]) == 124
    assert len(network["bounds"]) == 4
    for edge in network["edges"]:
        assert edge["id"]
        assert len(edge["lanes"]) >= 1
        for lane in edge["lanes"]:
            assert lane["id"]
            assert lane["width"] > 0
            assert len(lane["shape"]) >= 2
            for point in lane["shape"]:
                assert len(point) == 2
    named = {e["name"] for e in network["edges"] if e["name"]}
    assert "Park Avenue" in named
    assert len(network["tls"]) == 30
    xmin, ymin, xmax, ymax = network["bounds"]
    for tls in network["tls"]:
        assert tls["id"]
        assert xmin <= tls["x"] <= xmax
        assert ymin <= tls["y"] <= ymax


def test_network_missing_scenario(server: _LiveServer) -> None:
    status, _, _ = server.get("/api/scenarios/does_not_exist/network")
    assert status == 404


def test_recordings(server: _LiveServer, recording: Path) -> None:
    assert server.get_json("/api/recordings") == [{
        "path": "nested/native.jsonl.gz", "scenario_name": "test_scenario",
        "profile_name": "test_profile", "controller_name": "native", "seed": 7,
        "duration_s": 100.0, "warmup_s": 0.0,
    }]


def test_corrupt_recordings(server: _LiveServer, recording: Path) -> None:
    (main.RECORDINGS_DIR / "corrupt.jsonl.gz").write_bytes(b"not gzip")
    with gzip.open(main.RECORDINGS_DIR / "bad_header.jsonl.gz", "wt") as stream:
        json.dump({"seed": 1}, stream)
    items = server.get_json("/api/recordings")
    assert [item["path"] for item in items] == ["nested/native.jsonl.gz"]


def test_download(server: _LiveServer, recording: Path) -> None:
    status, body, headers = server.get("/api/recordings/nested/native.jsonl.gz")
    assert status == 200
    assert body.startswith(b"\x1f\x8b")
    assert body == recording.read_bytes()
    assert headers["content-type"] == "application/gzip"
    assert "content-encoding" not in headers


def test_missing_recording(server: _LiveServer) -> None:
    status, _, _ = server.get("/api/recordings/missing.jsonl.gz")
    assert status == 404


@pytest.mark.parametrize("path", [
    "..%2F..%2Fetc%2Fpasswd", "%2E%2E/%2E%2E/%2E%2E/etc/passwd",
])
def test_path_traversal(server: _LiveServer, path: str) -> None:
    status, _, _ = server.get(f"/api/recordings/{path}")
    assert status == 400


def test_symlink_escape(server: _LiveServer, tmp_path: Path) -> None:
    outside = tmp_path / "outside.jsonl.gz"
    outside.write_bytes(b"private")
    (main.RECORDINGS_DIR / "escape.jsonl.gz").symlink_to(outside)
    status, _, _ = server.get("/api/recordings/escape.jsonl.gz")
    assert status == 400
    assert server.get_json("/api/recordings") == []


def test_results(server: _LiveServer) -> None:
    results = server.get_json("/api/results")
    assert results
    expected = {f"{stat}_{metric}" for metric in METRIC_FIELDS for stat in ("mean", "std")}
    for result in results:
        assert result["summary"].strip()
        assert result["rows"]
        for row in result["rows"]:
            assert set(row) == expected | {"controller_name", "profile_name", "n_seeds"}
            assert isinstance(row["controller_name"], str)
            assert isinstance(row["profile_name"], str)
            assert isinstance(row["n_seeds"], int)
            assert all(isinstance(row[key], float) for key in expected)
