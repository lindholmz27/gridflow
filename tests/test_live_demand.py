from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from dashboard.backend.training_stream import LiveTrainingSession, _StreamCallback
from scenarios.config import load_scenario
from training.live_demand import DemandDial, LiveDemandVecEnv, extract_route_pool, spawn_probability

SCENARIO = Path(__file__).resolve().parents[1] / "scenarios/midtown_east/scenario.yaml"


def test_extract_route_pool(tmp_path: Path) -> None:
    route = tmp_path / "routes.xml"
    route.write_text('<routes><route edges="ignore"/><vehicle id="a"><route edges="a b"/></vehicle>'
                     '<vehicle id="b"><route edges="c d e"/></vehicle></routes>')
    assert extract_route_pool(route) == [["a", "b"], ["c", "d", "e"]]
    route.write_text("<routes/>")
    assert extract_route_pool(route) == []


def test_spawn_probability() -> None:
    assert spawn_probability(0.5, 360, 1) == pytest.approx(0.05)
    assert spawn_probability(1, 360, 1) == pytest.approx(0.1)
    assert spawn_probability(0.5, 360, 2) == pytest.approx(0.1)


def test_session_ramp_and_manual_override() -> None:
    session = LiveTrainingSession(Path("unused"), "off_peak", 100)
    session._status["running"] = True
    env: Any = SimpleNamespace(
        traci=SimpleNamespace(vehicle=SimpleNamespace(getIDList=lambda: []),
                              simulation=SimpleNamespace(getTime=lambda: 1.0)),
        tls_ids=[], demand_fraction=0.4,
    )
    callback = _StreamCallback(session, env, session._dial, 100, 1000)
    callback.model = SimpleNamespace(num_timesteps=1025, ep_info_buffer=[])
    callback.locals = {"infos": [], "rewards": np.array([0.0])}
    assert callback._on_step()
    assert session._dial.fraction == pytest.approx(0.4)
    session.set_demand(0.73)
    callback.model.num_timesteps = 1100
    callback._on_step()
    assert session.status["demand_fraction"] == 0.73
    assert session._dial.manual
    with pytest.raises(ValueError):
        session.set_demand(float("nan"))


@pytest.mark.slow
def test_live_spawning_and_mid_episode_change() -> None:
    scenario = load_scenario(SCENARIO)
    dial = DemandDial(0.0)
    env = LiveDemandVecEnv(scenario, "off_peak", dial, seed=7)
    try:
        assert not env.traci.vehicle.getIDList()
        assert extract_route_pool(env.profile.route_file) == []
        assert env.traci.simulation.getTime() == 900
        assert not env._ended()
        for _ in range(200):
            env._advance()
        assert not env.traci.vehicle.getIDList()
        dial.fraction = 2.0
        seen: set[str] = set()
        for _ in range(1000):
            env._advance()
            seen.update(env.traci.vehicle.getIDList())
        expected = spawn_probability(2.0, env.base_rate_veh_per_hour, scenario.step_length_s) * 1000
        assert expected * 0.4 < len(seen) < expected * 1.6
        dial.fraction = 0.0
        counter = env._vehicle_counter
        for _ in range(200):
            env._advance()
        assert env._vehicle_counter == counter
        assert env.traci.simulation.getTime() == 2300
        env.reset()
        assert env.traci.simulation.getTime() == 900
        assert not env.traci.vehicle.getIDList()
    finally:
        env.close()
