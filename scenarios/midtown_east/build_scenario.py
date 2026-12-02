import argparse
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from scenarios.build_actuated_programs import build_actuated_programs
from scenarios.config import load_scenario, write_sumocfg
from scenarios.demand import DemandProfile, generate_routes
from scenarios.comprehensive_demand import generate_comprehensive_trips
from scenarios.midtown_east.classify_edges import AVENUE_NAMES, CROSS_STREET_NAMES


SCENARIO_DIR = Path(__file__).parent
NETWORK_PATH = SCENARIO_DIR / "network" / "net.net.xml"
EDGE_GROUPS_PATH = SCENARIO_DIR / "edge_groups.yaml"
DEMAND_DIR = SCENARIO_DIR / "demand"
SCENARIO_YAML_PATH = SCENARIO_DIR / "scenario.yaml"
ACTUATED_PROGRAMS_PATH = SCENARIO_DIR / "network" / "actuated_programs.xml"

CATEGORY_RATES_VEH_PER_HOUR = {
    # Raised from {250, 85}/{100, 35} after a real empirical stress test (actuated
    # controller, varying multipliers, watching for teleports/gridlock/non-draining
    # runs) found the true capacity knee for this corridor: am_rush drains cleanly up
    # to 3x its old rate (~117 peak concurrent vehicles) and fails to drain at 4x;
    # off_peak drains up to 7x (~72-107 peak concurrent depending on seed) and fails
    # at 8x. These are that tested ceiling, not a cushioned margin below it -- see
    # docs/NEEDS_YOUR_INPUT.md for the full investigation (including why the earlier,
    # much lower rates were NOT a map-data bug: Park Avenue is genuinely the only
    # two-way avenue among Madison/3rd/Lexington/Park in this corridor, a real NYC
    # one-way-grid constraint, not something to patch).
    "am_rush": {"avenue": 750.0, "cross_street": 255.0},
    "off_peak": {"avenue": 700.0, "cross_street": 245.0},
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
        with tempfile.TemporaryDirectory(prefix="gridflow-merged-demand-") as temporary:
            weighted = Path(temporary) / "weighted.rou.xml"
            comprehensive = Path(temporary) / "comprehensive.rou.xml"
            generate_routes(NETWORK_PATH, edge_groups, profile, weighted)
            generate_comprehensive_trips(
                NETWORK_PATH, edge_groups, profile.duration_s, profile.warmup_s,
                profile.seed, comprehensive,
            )
            root = ET.Element("routes")
            vehicles = [
                vehicle
                for path in (comprehensive, weighted)
                for vehicle in ET.parse(path).getroot().findall("vehicle")
            ]
            # Both sources reuse IDs; merge in SUMO departure order and assign unique IDs.
            vehicles.sort(key=lambda vehicle: float(vehicle.attrib["depart"]))
            for index, vehicle in enumerate(vehicles):
                vehicle.set("id", str(index))
                root.append(vehicle)
            ET.indent(root)
            ET.ElementTree(root).write(
                DEMAND_DIR / f"{profile.name}.rou.xml",
                encoding="utf-8", xml_declaration=True,
            )
            print(
                f"{profile.name}: comprehensive={len(ET.parse(comprehensive).getroot().findall('vehicle'))}, "
                f"weighted={len(ET.parse(weighted).getroot().findall('vehicle'))}"
            )
    build_actuated_programs(NETWORK_PATH, ACTUATED_PROGRAMS_PATH)

    scenario_data = {
        "name": "midtown_east",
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
