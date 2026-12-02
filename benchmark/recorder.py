"""Gzip JSON Lines replays with a metadata header and full per-step snapshots."""

import argparse
import gzip
import json
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Any

from dotenv import load_dotenv

from controllers.base import Controller
from scenarios.config import ScenarioConfig, load_scenario, write_sumocfg, sumo_executable_name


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


def _vehicle_state(speed: float, max_speed: float) -> str:
    if speed < 0.1:
        return "stopped"
    if speed < 0.5 * max_speed:
        return "slowing"
    return "moving"


def record_run(
    scenario: ScenarioConfig,
    profile_name: str,
    controller_name: str,
    out_path: Path,
    seed: int = 0,
    controller: Controller | None = None,
    sumo_binary: Path | None = None,
) -> Path:
    """Write a header and full snapshots at t >= warmup_s, after controller steps.

    Run until no vehicles remain expected or warmup_s + 2 * duration_s is
    reached, matching the benchmark ceiling. Runs ending before warmup produce
    only a header. Coordinates and angles use SUMO's native units/conventions.
    """
    if not out_path.name.endswith(".jsonl.gz"):
        raise ValueError("Replay output path must end in .jsonl.gz")
    traci = _traci()
    if sumo_binary is None:
        sumo_bin = os.environ.get("SUMO_BIN")
        if not sumo_bin:
            raise RuntimeError("SUMO_BIN not set. Set it in the environment or repo .env.")
        sumo_binary = Path(sumo_bin) / sumo_executable_name("sumo")

    with TemporaryDirectory(prefix="gridflow-recorder-") as temporary:
        config = write_sumocfg(scenario, profile_name, Path(temporary) / "run.sumocfg")
        profile = scenario.demand_profiles[profile_name]
        warmup = profile.warmup_s
        max_time = warmup + 2 * profile.duration_s
        header = {
            "scenario_name": scenario.name,
            "profile_name": profile_name,
            "controller_name": controller_name,
            "seed": seed,
            "step_length_s": float(scenario.step_length_s),
            "warmup_s": float(warmup),
            "duration_s": float(profile.duration_s),
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(out_path, "wt", encoding="utf-8") as stream:
            stream.write(json.dumps(header, separators=(",", ":")) + "\n")
            traci.start([str(sumo_binary), "-c", str(config), "--seed", str(seed)])
            try:
                if controller is not None:
                    controller.reset(list(traci.trafficlight.getIDList()))
                previous_time = float(traci.simulation.getTime())
                while traci.simulation.getMinExpectedNumber() > 0 and previous_time < max_time:
                    traci.simulationStep()
                    sim_time = float(traci.simulation.getTime())
                    if controller is not None:
                        controller.step(sim_time)
                    previous_time = sim_time
                    if sim_time < warmup:
                        continue
                    vehicles: list[list[str | float]] = []
                    for vehicle_id in traci.vehicle.getIDList():
                        x, y = traci.vehicle.getPosition(vehicle_id)
                        speed = float(traci.vehicle.getSpeed(vehicle_id))
                        max_speed = traci.vehicle.getAllowedSpeed(vehicle_id) or 1.0
                        vehicles.append([
                            vehicle_id, float(x), float(y),
                            float(traci.vehicle.getAngle(vehicle_id)), speed,
                            _vehicle_state(speed, max_speed),
                        ])
                    signals = [
                        [tls_id, traci.trafficlight.getRedYellowGreenState(tls_id)]
                        for tls_id in traci.trafficlight.getIDList()
                    ]
                    stream.write(json.dumps(
                        {"t": sim_time, "vehicles": vehicles, "signals": signals},
                        separators=(",", ":"),
                    ) + "\n")
            finally:
                traci.close()
    return out_path


def read_replay(path: Path) -> tuple[dict[str, Any], Iterator[dict[str, Any]]]:
    """Read the header eagerly and stream steps; close the iterator if stopping early."""
    def records() -> Iterator[dict[str, Any]]:
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                yield json.loads(line)

    iterator = records()
    return next(iterator), iterator


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a SUMO replay")
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--controller", choices=("none", "fixed_time", "actuated"), required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    factory: Callable[[], Controller | None]
    if args.controller == "fixed_time":
        from controllers.fixed_time import FixedTimeController

        factory = FixedTimeController
    elif args.controller == "actuated":
        from controllers.actuated import ActuatedController

        factory = ActuatedController
    else:
        factory = lambda: None
    path = record_run(
        load_scenario(args.scenario), args.profile, args.controller, args.out,
        seed=args.seed, controller=factory(),
    )
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
