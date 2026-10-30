import argparse
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from scenarios.build_actuated_programs import build_actuated_programs
from scenarios.config import load_scenario, write_sumocfg
from scenarios.demand import DemandProfile, generate_routes
from scenarios.midtown_east.classify_edges import AVENUE_NAMES, CROSS_STREET_NAMES


SCENARIO_DIR = Path(__file__).parent
NETWORK_PATH = SCENARIO_DIR / "network" / "net.net.xml"
EDGE_GROUPS_PATH = SCENARIO_DIR / "edge_groups.yaml"
DEMAND_DIR = SCENARIO_DIR / "demand"
SCENARIO_YAML_PATH = SCENARIO_DIR / "scenario.yaml"
ACTUATED_PROGRAMS_PATH = SCENARIO_DIR / "network" / "actuated_programs.xml"

# Total vehicles/hour for the whole avenue category and whole cross-street category.
# Split evenly across whichever distinct streets are actually present in
# edge_groups.yaml (built() does this), NOT per edge: OSM fragments streets into
# very uneven edge counts (e.g. Park Avenue has far more edges here than Madison),
# so per-edge weighting would silently overload whichever street is most fragmented.
#
# These rates were originally much higher (am_rush 800/280, off_peak 325/115) but
# caused permanent gridlock: Park Avenue structurally carries most north-south
# traffic in this network (verified: an extreme duarouter routing-cost penalty on
# Park Ave edges could redirect only a small fraction of trips, proving there's no
# complete alternative route to redistribute onto, not just a cost preference --
# Madison/Lexington/3rd Ave are only partially connected within this OSM extract).
# Benchmarked a range of levels directly (avg travel time / stops per vehicle);
# there's a clear "knee" in the curve around avenue=300/cross=100 where travel
# time jumps from ~220s to ~570s+ -- picked levels with margin below that:
#   250/85 avenue/cross -> travel ~222s, ~3.9 stops/vehicle, throughput 150
#   100/35 avenue/cross -> travel ~112s, ~2.1 stops/vehicle, throughput 65
# (vs ~900s travel / ~9 stops at the original 800/280 and 325/115 rates)
CATEGORY_RATES_VEH_PER_HOUR = {
    "am_rush": {"avenue": 250.0, "cross_street": 85.0},
    "off_peak": {"avenue": 100.0, "cross_street": 35.0},
}


def _per_street_rates(edge_groups: dict[str, str], category_rates: dict[str, float]) -> dict[str, float]:
    streets_by_category = {
        "avenue": {name for name in edge_groups.values() if name in AVENUE_NAMES},
        "cross_street": {name for name in edge_groups.values() if name in CROSS_STREET_NAMES},
    }
    rates: dict[str, float] = {}
    for category, streets in streets_by_category.items():
        if not streets:
            continue
        per_street = category_rates[category] / len(streets)
        for street in streets:
            rates[street] = per_street
    return rates


def build(seed_am_rush: int = 0, seed_off_peak: int = 1) -> None:
    if not EDGE_GROUPS_PATH.is_file():
        raise FileNotFoundError(
            f"Missing {EDGE_GROUPS_PATH}. Run classify_edges first to create edge_groups.yaml."
        )
    edge_groups = yaml.safe_load(EDGE_GROUPS_PATH.read_text())
    target_names = AVENUE_NAMES | CROSS_STREET_NAMES
    if not isinstance(edge_groups, dict) or not edge_groups or any(
        not isinstance(edge, str) or group not in target_names
        for edge, group in edge_groups.items()
    ):
        raise ValueError(
            f"{EDGE_GROUPS_PATH} must be a non-empty flat mapping of edge IDs "
            "to an avenue or cross-street name."
        )

    profiles = (
        DemandProfile(
            name="am_rush", duration_s=3600, warmup_s=900,
            group_rates_veh_per_hour=_per_street_rates(edge_groups, CATEGORY_RATES_VEH_PER_HOUR["am_rush"]),
            seed=seed_am_rush,
        ),
        DemandProfile(
            name="off_peak", duration_s=3600, warmup_s=900,
            group_rates_veh_per_hour=_per_street_rates(edge_groups, CATEGORY_RATES_VEH_PER_HOUR["off_peak"]),
            seed=seed_off_peak,
        ),
    )
    DEMAND_DIR.mkdir(parents=True, exist_ok=True)
    for profile in profiles:
        generate_routes(
            NETWORK_PATH, edge_groups, profile, DEMAND_DIR / f"{profile.name}.rou.xml"
        )
    build_actuated_programs(NETWORK_PATH, ACTUATED_PROGRAMS_PATH)

    scenario_data = {
        "name": "midtown_east_legacy",
        "network": NETWORK_PATH.relative_to(SCENARIO_YAML_PATH.parent).as_posix(),
        "step_length_s": 1.0,
        "additional_files": [
            ACTUATED_PROGRAMS_PATH.relative_to(SCENARIO_YAML_PATH.parent).as_posix()
        ],
        "demand_profiles": {
            profile.name: {
                "route_file": (DEMAND_DIR / f"{profile.name}.rou.xml")
                .relative_to(SCENARIO_YAML_PATH.parent).as_posix(),
                "duration_s": profile.duration_s,
                "warmup_s": profile.warmup_s,
            }
            for profile in profiles
        },
    }
    SCENARIO_YAML_PATH.write_text(yaml.safe_dump(scenario_data, sort_keys=False))
    validation_step = "loading scenario YAML"
    try:
        scenario = load_scenario(SCENARIO_YAML_PATH)
        with tempfile.TemporaryDirectory(prefix="gridflow-scenario-") as temporary:
            for profile in profiles:
                validation_step = f"writing SUMO config for '{profile.name}'"
                write_sumocfg(
                    scenario, profile.name, Path(temporary) / f"{profile.name}.sumocfg"
                )
    except Exception as exc:
        raise RuntimeError(
            f"Self-validation failed for {SCENARIO_YAML_PATH} while {validation_step}: {exc}"
        ) from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Midtown East scenario.")
    parser.add_argument("--seed-am-rush", type=int, default=0)
    parser.add_argument("--seed-off-peak", type=int, default=1)
    args = parser.parse_args()
    try:
        build(args.seed_am_rush, args.seed_off_peak)
        for name in ("am_rush", "off_peak"):
            route_path = DEMAND_DIR / f"{name}.rou.xml"
            count = 0
            for _, element in ET.iterparse(route_path, events=("end",)):
                count += element.tag == "vehicle"
                element.clear()
            print(f"{name}: {route_path} ({count} vehicles)")
        print(f"Scenario: {SCENARIO_YAML_PATH}")
    except (OSError, ValueError, RuntimeError, yaml.YAMLError, ET.ParseError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
