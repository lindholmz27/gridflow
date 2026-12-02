import base64
import hashlib
import json
import os
import socket
import struct
import threading
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import uvicorn

from dashboard.backend import main
from dashboard.backend.training_stream import LiveTrainingSession, _latest_model_path


class WebSocketClient(AbstractContextManager["WebSocketClient"]):
    def __init__(self, port: int) -> None:
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=120)
        self.stream = self.socket.makefile("rb")
        key = base64.b64encode(os.urandom(16)).decode()
        self.socket.sendall((
            f"GET /api/training/stream HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode())
        assert b"101" in self.stream.readline()
        headers: dict[bytes, bytes] = {}
        while (line := self.stream.readline()) != b"\r\n":
            name, value = line.split(b":", 1)
            headers[name.lower()] = value.strip()
        expected = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
        ).digest())
        assert headers[b"sec-websocket-accept"] == expected

    def receive_json(self) -> dict[str, Any]:
        while True:
            header = self.stream.read(2)
            assert len(header) == 2, "WebSocket closed before terminal message"
            opcode, size = header[0] & 15, header[1] & 127
            if size == 126:
                size = struct.unpack("!H", self.stream.read(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self.stream.read(8))[0]
            payload = self.stream.read(size)
            if opcode == 9:
                mask = os.urandom(4)
                self.socket.sendall(bytes([0x8A, 0x80 | size]) + mask + bytes(
                    value ^ mask[i % 4] for i, value in enumerate(payload)
                ))
                continue
            assert opcode == 1, (opcode, payload)
            return json.loads(payload)

    def __exit__(self, *args: Any) -> None:
        self.socket.shutdown(socket.SHUT_RDWR)
        self.stream.close()
        self.socket.close()


class Server:
    def __init__(self, port: int) -> None:
        self.port = port

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        request = Request(
            f"http://127.0.0.1:{self.port}/api/training/{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=120) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            return exc.code, json.load(exc)

    def start(self, total_timesteps: int = 312, resume: bool = True) -> None:
        assert self.request("POST", "start", {
            "scenario": "midtown_east", "profile": "off_peak",
            "total_timesteps": total_timesteps, "resume": resume,
        }) == (202, {"status": "started"})
        assert self.request("GET", "status")[1]["running"]

    def websocket(self) -> WebSocketClient:
        return WebSocketClient(self.port)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    pytest.importorskip("websockets", reason="uvicorn requires a WebSocket protocol backend")
    monkeypatch.setattr(main, "_training_session", None)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    instance = uvicorn.Server(uvicorn.Config(main.app, log_level="warning", ws="websockets"))
    thread = threading.Thread(target=instance.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not instance.started:
        assert thread.is_alive() and time.monotonic() < deadline, "Server failed to start"
        time.sleep(0.01)
    models_dir = main.ROOT / "training/models"
    # Byte-snapshot rather than just diff -- live_latest_<profile>.zip is a stable
    # filename that real usage overwrites in place, so a plain "delete anything new"
    # diff would silently leave a test-trained checkpoint sitting in place of a real
    # one if the file already existed before this test.
    before = {path: path.read_bytes() for path in models_dir.glob("live_*.zip")}
    try:
        yield Server(port)
    finally:
        if main._training_session is not None:
            main._training_session.stop()
        instance.should_exit = True
        thread.join(timeout=10)
        listener.close()
        for path in models_dir.glob("live_*.zip"):
            if path in before:
                if path.read_bytes() != before[path]:
                    path.write_bytes(before[path])
            else:
                path.unlink()
        assert not thread.is_alive()


def frames_until_done(ws: WebSocketClient) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    # "tick" messages are lightweight, between-decision visual updates (one per internal
    # SUMO substep, for dashboard smoothness) -- validated for shape but not counted as a
    # "frame", since callers care about decision-level progress, not visual tick count.
    frames: list[dict[str, Any]] = []
    while True:
        message = ws.receive_json()
        assert message["type"] != "error", message
        if message["type"] == "done":
            assert set(message) == {"type", "model_path"}
            assert Path(message["model_path"]).is_file()
            return frames, message
        if message["type"] == "tick":
            assert set(message) == {"type", "t", "vehicles", "signals"}
            assert isinstance(message["vehicles"], list)
            assert isinstance(message["signals"], list) and message["signals"]
            assert isinstance(message["t"], float)
            for vehicle in message["vehicles"]:
                assert len(vehicle) == 6 and vehicle[-1] in {"moving", "slowing", "stopped"}
            continue
        assert message["type"] == "frame"
        assert set(message) == {
            "type", "t", "vehicles", "signals", "timesteps", "step_reward_mean",
            "episode_reward_mean", "episode_count", "vehicle_count",
            "waiting_time_per_vehicle", "demand_fraction", "resumed_from_timesteps",
        }
        assert isinstance(message["vehicles"], list)
        assert isinstance(message["signals"], list) and message["signals"]
        assert isinstance(message["t"], float)
        assert isinstance(message["timesteps"], int)
        assert isinstance(message["step_reward_mean"], float)
        assert message["episode_reward_mean"] is None or isinstance(message["episode_reward_mean"], float)
        assert isinstance(message["episode_count"], int)
        assert message["vehicle_count"] == len(message["vehicles"])
        assert isinstance(message["waiting_time_per_vehicle"], float)
        assert 0.0 <= message["demand_fraction"] <= 2.0
        assert isinstance(message["resumed_from_timesteps"], int)
        assert message["timesteps"] > message["resumed_from_timesteps"]
        for vehicle in message["vehicles"]:
            assert len(vehicle) == 6 and vehicle[-1] in {"moving", "slowing", "stopped"}
        if frames:
            assert message["timesteps"] > frames[-1]["timesteps"]
        frames.append(message)


def test_training_natural_completion(server: Server) -> None:
    server.start()
    with server.websocket() as ws:
        frames, _ = frames_until_done(ws)
    assert len(frames) >= 3
    assert server.request("GET", "status")[1]["running"] is False


def test_conflicting_start(server: Server) -> None:
    server.start(1_000_000)
    assert server.request("POST", "start", {
        "scenario": "midtown_east", "profile": "off_peak", "total_timesteps": 312,
    })[0] == 409


def test_stop_finishes_thread(server: Server) -> None:
    server.start(1_000_000)
    with server.websocket() as ws:
        # Skip any leading "tick" messages (between-decision visual updates) to reach
        # the first real "frame".
        message = ws.receive_json()
        while message["type"] == "tick":
            message = ws.receive_json()
        assert message["type"] == "frame"
        assert server.request("POST", "stop")[0] == 200
        frames_until_done(ws)
    status = server.request("GET", "status")[1]
    assert not status["running"]
    # timesteps is a lifetime count once continual learning resumes a prior checkpoint
    # (real past usage may have left one on disk) -- check THIS session's own budget.
    assert 0 < status["timesteps"] - status["resumed_from_timesteps"] < 10_000
    assert main._training_session is not None
    assert main._training_session._thread is not None
    assert not main._training_session._thread.is_alive()


def test_two_subscribers(server: Server) -> None:
    server.start()
    with server.websocket() as first, server.websocket() as second:
        frames_a, done_a = frames_until_done(first)
        frames_b, done_b = frames_until_done(second)
    assert len(frames_a) >= 3 and len(frames_b) >= 3
    assert done_a == done_b
    assert {f["timesteps"] for f in frames_a} & {f["timesteps"] for f in frames_b}


def test_subscriber_overflow_and_join() -> None:
    session = LiveTrainingSession(Path("unused.yaml"), "off_peak", 312)
    first = session.subscribe()
    session._broadcast({"type": "frame", "timesteps": 0})
    second = session.subscribe()
    assert second.empty()
    for i in range(200):
        session._broadcast({"type": "frame", "timesteps": i + 1})
    session._broadcast({"type": "done", "model_path": "example.zip"})
    for subscriber in (first, second):
        assert subscriber.qsize() == 128
        messages = [subscriber.get_nowait() for _ in range(128)]
        assert messages[-1]["type"] == "done"
        assert messages[0]["timesteps"] == 74
        session.unsubscribe(subscriber)
    assert not session._subscribers


def test_training_error_is_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    from dashboard.backend import training_stream

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("startup failed")

    monkeypatch.setattr(training_stream, "LiveDemandVecEnv", fail)
    session = LiveTrainingSession(
        main.SCENARIOS_DIR / "midtown_east/scenario.yaml", "off_peak", 312,
    )
    subscriber = session.subscribe()
    session.start()
    assert subscriber.get(timeout=10) == {"type": "error", "message": "startup failed"}
    session.stop()
    assert not session.status["running"]


def test_demand_endpoint(server: Server) -> None:
    assert server.request("POST", "demand", {"fraction": 0.7})[0] == 404
    assert server.request("POST", "demand", {"fraction": 2.1})[0] == 422
    server.start(1_000_000)
    assert server.request("POST", "demand", {"fraction": 0.73}) == (200, {"status": "ok", "fraction": 0.73})
    time.sleep(0.2)
    assert server.request("GET", "status")[1]["demand_fraction"] == 0.73
    server.request("POST", "stop")
    assert server.request("POST", "demand", {"fraction": 0.7})[0] == 409


def test_continual_learning_resumes_from_latest_model(server: Server) -> None:
    # Real past usage may have left a genuine checkpoint on disk for this profile; the
    # byte-snapshot fixture restores it afterward, but this test needs a known-clean
    # starting point to assert the FIRST run here began from zero.
    _latest_model_path(main.ROOT / "training/models", "off_peak").unlink(missing_ok=True)

    server.start(total_timesteps=312)
    with server.websocket() as ws:
        frames_one, _ = frames_until_done(ws)
    assert frames_one[0]["resumed_from_timesteps"] == 0
    first_run_final_timesteps = frames_one[-1]["timesteps"]

    server.start(total_timesteps=312)
    with server.websocket() as ws:
        frames_two, _ = frames_until_done(ws)
    assert frames_two[0]["resumed_from_timesteps"] == first_run_final_timesteps
    assert frames_two[-1]["timesteps"] > first_run_final_timesteps


def test_resume_false_ignores_existing_checkpoint(server: Server) -> None:
    server.start(total_timesteps=312)
    with server.websocket() as ws:
        frames_until_done(ws)

    server.start(total_timesteps=312, resume=False)
    with server.websocket() as ws:
        frames, _ = frames_until_done(ws)
    assert frames[0]["resumed_from_timesteps"] == 0


def test_corrupted_latest_checkpoint_falls_back_to_fresh(server: Server) -> None:
    latest_path = _latest_model_path(main.ROOT / "training/models", "off_peak")
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_bytes(b"not a real checkpoint")

    server.start(total_timesteps=312)
    with server.websocket() as ws:
        frames, done = frames_until_done(ws)
    assert done["type"] == "done"
    assert frames[0]["resumed_from_timesteps"] == 0


def test_visual_ticks_are_paced_without_catchup(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    from dashboard.backend import training_stream

    session = LiveTrainingSession(Path('unused'), 'off_peak', 1)
    clock = [10.0]
    waits = []

    def wait(delay: float) -> None:
        waits.append(delay)
        clock[0] += delay

    monkeypatch.setattr(training_stream.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(session._stop, 'wait', wait)
    monkeypatch.setattr(training_stream, '_collect_vehicles', lambda _: [])
    env = SimpleNamespace(
        scenario=SimpleNamespace(step_length_s=0.1),
        profile=SimpleNamespace(warmup_s=0), tls_ids=[],
        traci=SimpleNamespace(simulation=SimpleNamespace(getTime=lambda: 1.0)),
    )
    messages = session.subscribe()
    session._emit_tick(env)
    session._emit_tick(env)
    assert waits == pytest.approx([0.05])
    # A slow policy update starts a fresh cadence instead of a catch-up burst.
    clock[0] += 2.0
    session._emit_tick(env)
    assert len(waits) == 1
    session._emit_tick(env)
    assert waits == pytest.approx([0.05, 0.05])
    assert messages.qsize() == 4


def test_visual_ticks_skip_warmup(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    session = LiveTrainingSession(Path('unused'), 'off_peak', 1)
    session._last_visual_tick = 10.0
    monkeypatch.setattr(session._stop, 'wait', lambda _: pytest.fail('Warmup was paced'))
    env = SimpleNamespace(
        profile=SimpleNamespace(warmup_s=900),
        traci=SimpleNamespace(simulation=SimpleNamespace(getTime=lambda: 100.0)),
    )
    messages = session.subscribe()
    session._emit_tick(env)
    assert messages.empty()
    assert session._last_visual_tick is None
