import argparse
import math
import platform
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def sumo_executable_name(name: str) -> str:
    return f"{name}.exe" if platform.system() == "Windows" else name


@dataclass
class DemandProfileConfig:
    name: str
    route_file: Path
    duration_s: int
    warmup_s: int


@dataclass
class ScenarioConfig:
    name: str
    network: Path
    demand_profiles: dict[str, DemandProfileConfig]
    step_length_s: float
    additional_files: list[Path] = field(default_factory=list)


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a mapping")
    return value


def _required(data: dict[str, Any], key: str, label: str) -> Any:
    if key not in data:
        raise ValueError(f"{label} is missing required field '{key}'")
    return data[key]


def _name(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _file(value: Any, directory: Path, label: str) -> Path:
    filename = _name(value, label)
    resolved = (directory / filename).resolve()
    if not resolved.is_file():
        raise ValueError(f"{label} must reference an existing file: {resolved}")
    return resolved


def _seconds(value: Any, label: str, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}")
    return value


def load_scenario(path: Path) -> ScenarioConfig:
    """Load a scenario, resolving file references relative to its YAML file."""
    try:
        data = _mapping(yaml.safe_load(path.read_text()), "Scenario")
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Cannot read scenario YAML {path}: {exc}") from exc

    name = _name(_required(data, "name", "Scenario"), "name")
    network = _file(_required(data, "network", "Scenario"), path.parent, "network")
    step = _required(data, "step_length_s", "Scenario")
    if type(step) not in (int, float) or not math.isfinite(step) or step <= 0:
        raise ValueError("step_length_s must be a finite number > 0")
    profiles = _mapping(_required(data, "demand_profiles", "Scenario"), "demand_profiles")
    if not profiles:
        raise ValueError("demand_profiles must be non-empty")

    demand_profiles: dict[str, DemandProfileConfig] = {}
    for profile_name, value in profiles.items():
        profile_name = _name(profile_name, "Demand profile name")
        label = f"Demand profile '{profile_name}'"
        profile = _mapping(value, label)
        route_file = _file(
            _required(profile, "route_file", label), path.parent, f"{label} route_file"
        )
        duration = _seconds(_required(profile, "duration_s", label), f"{label} duration_s", 1)
        warmup = _seconds(_required(profile, "warmup_s", label), f"{label} warmup_s", 0)
        demand_profiles[profile_name] = DemandProfileConfig(
            profile_name, route_file, duration, warmup
        )
    additional = data.get("additional_files", [])
    if not isinstance(additional, list):
        raise ValueError("additional_files must be a list")
    additional_files = [
        _file(value, path.parent, f"additional_files[{index}]")
        for index, value in enumerate(additional)
    ]
    return ScenarioConfig(name, network, demand_profiles, float(step), additional_files)


def write_sumocfg(scenario: ScenarioConfig, profile_name: str, out_path: Path) -> Path:
    """Write the SUMO configuration for a scenario's demand profile."""
    if profile_name not in scenario.demand_profiles:
        raise ValueError(f"Unknown demand profile '{profile_name}' in scenario '{scenario.name}'")
    profile = scenario.demand_profiles[profile_name]
    root = ET.Element("configuration")
    inputs = ET.SubElement(root, "input")
    ET.SubElement(inputs, "net-file", value=str(scenario.network))
    ET.SubElement(inputs, "route-files", value=str(profile.route_file))
    if scenario.additional_files:
        ET.SubElement(inputs, "additional-files", value=",".join(
            str(path) for path in scenario.additional_files
        ))
    timing = ET.SubElement(root, "time")
    ET.SubElement(timing, "begin", value="0")
    ET.SubElement(timing, "end", value=str(profile.warmup_s + profile.duration_s))
    ET.SubElement(timing, "step-length", value=str(scenario.step_length_s))
    ET.indent(root)
    ET.ElementTree(root).write(out_path, encoding="utf-8", xml_declaration=True)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a SUMO configuration from a scenario YAML")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build-sumocfg")
    build.add_argument("scenario", type=Path)
    build.add_argument("profile_name")
    build.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = write_sumocfg(load_scenario(args.scenario), args.profile_name, args.out)
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
