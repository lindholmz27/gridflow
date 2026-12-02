import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Protocol

from dotenv import load_dotenv

from benchmark.metrics import RunMetrics, _Accumulator, _VehicleMetrics
from scenarios.config import ScenarioConfig, write_sumocfg, sumo_executable_name


class Controller(Protocol):
    def reset(self, tls_ids: list[str]) -> None: ...

    def step(self, sim_time: float) -> None: ...


def _traci() -> ModuleType:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise RuntimeError(
            "SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path."
        )
    tools = str(Path(sumo_home) / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    import traci

    return traci


def run_benchmark(
    scenario: ScenarioConfig,
    profile_name: str,
    seed: int,
    controller: Controller | None = None,
    sumo_binary: Path | None = None,
) -> RunMetrics:
    traci = _traci()
    if sumo_binary is None:
        sumo_bin = os.environ.get("SUMO_BIN")
        if not sumo_bin:
            raise RuntimeError("SUMO_BIN not set. Set it in the environment or repo .env.")
        sumo_binary = Path(sumo_bin) / sumo_executable_name("sumo")

    metrics = _Accumulator()
    vehicles: dict[str, _VehicleMetrics] = {}
    with TemporaryDirectory(prefix="gridflow-benchmark-") as temporary:
        config = write_sumocfg(scenario, profile_name, Path(temporary) / "run.sumocfg")
        profile = scenario.demand_profiles[profile_name]
        warmup = profile.warmup_s
        # getMinExpectedNumber() > 0 alone has no ceiling: a handful of vehicles stuck in
        # a teleport-retry loop (jams, yields) can keep it above zero far past the
        # scenario's nominal end, as observed on the real Midtown East network (configured
        # end 4500s, one run didn't drain until ~13150s). Cap at 2x the nominal end to allow
        # genuine network drain-out while bounding worst-case runtime; a handful of extreme
        # stragglers simply won't be counted as "arrived" if the cap is hit, which doesn't
        # bias the metrics for vehicles that did complete, just caps the sample size.
        max_time = warmup + 2 * profile.duration_s
        traci.start([str(sumo_binary), "-c", str(config), "--seed", str(seed)])
        try:
            edges = list(traci.edge.getIDList())
            if controller is not None:
                controller.reset(list(traci.trafficlight.getIDList()))
            previous_time = float(traci.simulation.getTime())
            while traci.simulation.getMinExpectedNumber() > 0 and previous_time < max_time:
                traci.simulationStep()
                sim_time = float(traci.simulation.getTime())
                if controller is not None:
                    controller.step(sim_time)
                for vehicle_id in traci.simulation.getDepartedIDList():
                    # Departures occur inside the step, before its reported end time.
                    departure = float(traci.vehicle.getDeparture(vehicle_id))
                    if departure >= warmup:
                        vehicles[vehicle_id] = _VehicleMetrics(departure)
                excluded_queues: dict[str, int] = {}
                for vehicle_id in traci.vehicle.getIDList():
                    speed = float(traci.vehicle.getSpeed(vehicle_id))
                    vehicle = vehicles.get(vehicle_id)
                    if vehicle is None:
                        if speed < 0.1:
                            edge = traci.vehicle.getRoadID(vehicle_id)
                            excluded_queues[edge] = excluded_queues.get(edge, 0) + 1
                        continue
                    if (
                        vehicle.previous_speed is not None
                        and vehicle.previous_speed > 0.1
                        and speed <= 0.1
                    ):
                        vehicle.stops += 1
                    vehicle.previous_speed = speed
                    vehicle.waiting_time += min(
                        sim_time - max(previous_time, vehicle.depart_time),
                        float(traci.vehicle.getWaitingTime(vehicle_id)),
                    )
                for vehicle_id in traci.simulation.getArrivedIDList():
                    vehicle = vehicles.pop(vehicle_id, None)
                    if vehicle is not None and sim_time >= warmup:
                        metrics.arrive(vehicle, sim_time)
                if sim_time >= warmup:
                    queue = sum(
                        max(
                            0,
                            traci.edge.getLastStepHaltingNumber(edge)
                            - excluded_queues.get(edge, 0),
                        )
                        for edge in edges
                    )
                    metrics.queue_sum += queue / len(edges) if edges else 0.0
                    metrics.measurement_steps += 1
                previous_time = sim_time
        finally:
            traci.close()
    return metrics.result(seed)
