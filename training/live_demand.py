import random
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable

from controllers.base import SafetyGate
from scenarios.config import DemandProfileConfig, ScenarioConfig
from training.env import TrafficSignalVecEnv


class DemandDial:
    """Shared demand fraction; manual overrides permanently disable the auto ramp."""

    def __init__(self, initial_fraction: float = 0.2) -> None:
        self.fraction = initial_fraction
        self.manual = False
        self.lock = threading.RLock()


def extract_route_pool(route_file: Path) -> list[list[str]]:
    return [route.attrib["edges"].split()
            for vehicle in ET.parse(route_file).getroot().iter("vehicle")
            for route in vehicle.iter("route") if route.get("edges", "").strip()]


def spawn_probability(fraction: float, base_rate_veh_per_hour: float, step_length_s: float) -> float:
    return fraction * base_rate_veh_per_hour * step_length_s / 3600


class LiveDemandVecEnv(TrafficSignalVecEnv):
    """Inject traffic into an empty simulation at a continuously adjustable rate."""

    def __init__(self, scenario: ScenarioConfig, profile_name: str, dial: DemandDial,
                 *, on_tick: Callable[[], None] | None = None,
                 **kwargs: Any) -> None:
        self.dial = dial
        self.on_tick = on_tick
        self._source_profile = scenario.demand_profiles[profile_name]
        self._live_name = f"{profile_name}__live_{id(self)}"
        self._demand_directory: TemporaryDirectory[str] | None = None
        super().__init__(scenario, profile_name, **kwargs)

    @property
    def demand_fraction(self) -> float:
        return self.dial.fraction

    def _start(self) -> None:
        self.close()
        self._demand_directory = TemporaryDirectory(prefix="gridflow-live-demand-")
        empty = Path(self._demand_directory.name) / "empty.rou.xml"
        # Baked departures must never be loaded in addition to live demand.
        empty.write_text("<routes/>\n", encoding="utf-8")
        source = self._source_profile
        pool = extract_route_pool(source.route_file)
        count = len(list(ET.parse(source.route_file).getroot().iter("vehicle")))
        # 100% always refers to this session's original profile's native rate.
        self.base_rate_veh_per_hour = count * 3600 / (source.warmup_s + source.duration_s)
        self._rng = random.Random(self._seed)
        self._vehicle_counter = 0
        self._route_ids: list[str] = []
        self.profile_name = self._live_name
        self.profile = DemandProfileConfig(self._live_name, empty, source.duration_s + source.warmup_s, 0)
        self.scenario.demand_profiles[self._live_name] = self.profile
        directory, self._demand_directory = self._demand_directory, None
        try:
            # Defer warmup until routes have been registered in the running SUMO instance.
            self.safety_gate = SafetyGate()
            super()._start()
            self._demand_directory = directory
            self.profile.warmup_s = source.warmup_s
            self.profile.duration_s = source.duration_s
            for index, edges in enumerate(pool):
                route_id = f"live_route_{index}"
                self.traci.route.add(route_id, edges)
                self._route_ids.append(route_id)
            self.safety_gate = SafetyGate()
            for tls in self.tls_ids:
                light = self.traci.trafficlight
                logic = next(logic for logic in light.getAllProgramLogics(tls)
                             if logic.programID == light.getProgram(tls))
                phase = light.getPhase(tls)
                light.setPhaseDuration(tls, max(0, logic.phases[phase].duration - light.getSpentDuration(tls)))
            while self.traci.simulation.getTime() < source.warmup_s:
                self._advance()
            self.safety_gate.reset(self.tls_ids)
            self._update_states(float(self.traci.simulation.getTime()))
        except Exception:
            directory.cleanup()
            self.close()
            raise

    def _advance(self) -> float:
        probability = spawn_probability(self.dial.fraction, self.base_rate_veh_per_hour,
                                        self.scenario.step_length_s)
        if self._route_ids and self._rng.random() < probability:
            vehicle_id = f"live_vehicle_{self._vehicle_counter}"
            self._vehicle_counter += 1
            route_id = self._rng.choice(self._route_ids)
            try:
                self.traci.vehicle.add(vehicle_id, route_id, departLane="best", departSpeed="max")
            except self.traci.exceptions.TraCIException:
                # SUMO can reject an individual departure; other errors must propagate.
                pass
        dt = super()._advance()
        if self.on_tick is not None:
            self.on_tick()
        return dt

    def _ended(self) -> bool:
        return self.traci.simulation.getTime() >= self.profile.warmup_s + self.profile.duration_s

    def close(self) -> None:
        try:
            super().close()
        finally:
            if self._demand_directory is not None:
                self._demand_directory.cleanup()
                self._demand_directory = None
